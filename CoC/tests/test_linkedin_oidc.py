"""
Tests for "Sign In with LinkedIn using OpenID Connect" (GlassBox verification layer).

Covers the consent gate, the unconfigured-environment fallback, CSRF state
handling (forged / expired / replayed), the happy path with LinkedIn stubbed
out, LinkedIn error handling, the /verification/by-request/{id} lookup behind
the SPA's /verification/:id route, and the guarantee that no access token or
client secret is ever persisted.

Runs against a throwaway SQLite DB; never touches clearhire.db. No pytest
required -- exits non-zero if any check fails.

    python tests/test_linkedin_oidc.py
"""
import os, sys, tempfile, pathlib

tmp = pathlib.Path(tempfile.mkdtemp()) / "test_oidc.db"
os.environ["DATABASE_URL"] = "sqlite:///" + str(tmp).replace("\\", "/")
os.environ["FRONTEND_URL"] = "http://localhost:5173"
os.environ.pop("LINKEDIN_CLIENT_ID", None)
os.environ.pop("LINKEDIN_CLIENT_SECRET", None)

# tests/ lives one level below the app root, where api.py is.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import api
from fastapi.testclient import TestClient

# api.py calls load_dotenv(override=True), which clobbers DATABASE_URL from the
# developer's real .env. Re-point at the throwaway DB and rebuild the schema so
# this test never touches clearhire.db.
api.DB_PATH = tmp
api.init_db()

c = TestClient(api.app, follow_redirects=False)

conn = api.get_conn()
cur = conn.cursor()
cur.execute(
    "INSERT INTO verification_requests (candidate_id, job_id, status, requested_at, consent_status) "
    "VALUES ('C01','job_001','Awaiting Consent', CURRENT_TIMESTAMP, 'Not Requested')"
)
pending = cur.lastrowid
cur.execute(
    "INSERT INTO verification_requests (candidate_id, job_id, status, requested_at, consent_status, consent_timestamp) "
    "VALUES ('C02','job_001','Consent Received', CURRENT_TIMESTAMP, 'Granted', CURRENT_TIMESTAMP)"
)
granted = cur.lastrowid
conn.commit()
conn.close()

fails = []


def check(label, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + label + (("  -> " + str(detail)) if detail else ""))
    if not cond:
        fails.append(label)


# 1. sub / picture / auth_method columns exist
conn = api.get_conn()
cols = {r["name"] for r in conn.execute("PRAGMA table_info(linkedin_verifications)")}
conn.close()
check("linkedin_sub column added", "linkedin_sub" in cols, sorted(cols))
check("picture_url column added", "picture_url" in cols)
check("identity_status column untouched", "identity_status" in cols)

# 2. consent gate still enforced
r = c.get("/auth/linkedin/login?req_id=%d" % pending)
check("login blocked without consent -> 400", r.status_code == 400, r.status_code)

# 3. unknown request -> 404
r = c.get("/auth/linkedin/login?req_id=999999")
check("login on missing request -> 404", r.status_code == 404, r.status_code)

# 4. graceful fallback when unconfigured
# Force the unconfigured state regardless of what the developer's .env holds.
api.LINKEDIN_CLIENT_ID = ""
api.LINKEDIN_CLIENT_SECRET = ""
check("linkedin_is_configured() false when creds blank", api.linkedin_is_configured() is False)
r = c.get("/auth/linkedin/login?req_id=%d" % granted)
check("unconfigured -> 200 JSON", r.status_code == 200, r.status_code)
check("unconfigured -> configured:false", r.json().get("configured") is False, r.json())
check("fallback message mentions manual", "manual document verification" in r.json().get("message", ""))

# 5. bad state on callback -> redirect, not 500
r = c.get("/auth/linkedin/callback?code=abc&state=forged")
check("forged state -> 302", r.status_code == 302, r.status_code)
check("forged state -> error redirect", "linkedin=error" in r.headers.get("location", ""), r.headers.get("location"))
check("forged state -> invalid_state", "invalid_state" in r.headers.get("location", ""))

r = c.get("/auth/linkedin/callback")
check("no state -> 302 error", r.status_code == 302 and "missing_state" in r.headers.get("location", ""),
      r.headers.get("location"))

# 6. configured: real redirect to LinkedIn with correct params
api.LINKEDIN_CLIENT_ID = "test-client-id"
api.LINKEDIN_CLIENT_SECRET = "test-secret"
r = c.get("/auth/linkedin/login?req_id=%d" % granted)
loc = r.headers.get("location", "")
check("configured -> 302 to LinkedIn", r.status_code == 302 and loc.startswith(
    "https://www.linkedin.com/oauth/v2/authorization"), loc[:80])
for frag in ["response_type=code", "client_id=test-client-id", "scope=openid+profile+email", "state="]:
    check("auth URL contains " + frag, frag in loc)
check("client secret NOT in auth URL", "test-secret" not in loc)

from urllib.parse import urlparse, parse_qs
state = parse_qs(urlparse(loc).query)["state"][0]

# 7. state is single-use / expiry enforced
conn = api.get_conn()
row = conn.execute("SELECT * FROM linkedin_oauth_states WHERE state = ?", (state,)).fetchone()
check("state persisted", row is not None)
check("state maps to req_id", row and row["verification_request_id"] == granted)
ttl = row["expires_at"] - row["created_at"]
check("state TTL ~600s", 595 <= ttl <= 605, ttl)
conn.close()

# 8. full success path with LinkedIn stubbed out
import types


class FakeResp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


CLAIMS = {
    "sub": "urn:li:person:XYZ123",
    "name": "Marcus Vance",
    "email": "marcus.vance@example.com",
    "picture": "https://media.licdn.com/pic.jpg",
}
calls = {}


def fake_post(url, data=None, headers=None, timeout=None):
    calls["token"] = data
    return FakeResp(200, {"access_token": "SECRET_TOKEN_DO_NOT_LOG", "expires_in": 5184000})


def fake_get(url, headers=None, timeout=None):
    calls["userinfo_auth"] = headers.get("Authorization")
    return FakeResp(200, CLAIMS)


api.requests = types.SimpleNamespace(
    post=fake_post, get=fake_get, RequestException=Exception
)

r = c.get("/auth/linkedin/callback?code=real-code&state=" + state)
loc = r.headers.get("location", "")
check("success -> 302", r.status_code == 302, r.status_code)
check("success -> linkedin=success", "linkedin=success" in loc, loc)
check("success -> redirects to FRONTEND_URL/verification/<id>",
      loc.startswith("http://localhost:5173/hr/verification/%d?" % granted), loc)
check("token exchange used authorization_code", calls["token"]["grant_type"] == "authorization_code")
check("token exchange sent client_secret", calls["token"]["client_secret"] == "test-secret")
check("userinfo used bearer token", calls["userinfo_auth"] == "Bearer SECRET_TOKEN_DO_NOT_LOG")

# 9. real claims persisted, DB values unchanged
conn = api.get_conn()
lv = conn.execute("SELECT * FROM linkedin_verifications WHERE verification_request_id = ?", (granted,)).fetchone()
check("row created", lv is not None)
check("real name stored", lv["name"] == "Marcus Vance", lv["name"])
check("real email stored", lv["email"] == "marcus.vance@example.com")
check("picture stored", lv["picture_url"] == CLAIMS["picture"])
check("sub stored", lv["linkedin_sub"] == CLAIMS["sub"])
check("auth_method=oidc", lv["auth_method"] == "oidc")
check("identity_status value UNCHANGED ('Verified')", lv["identity_status"] == "Verified", lv["identity_status"])
check("provider unchanged ('LinkedIn')", lv["provider"] == "LinkedIn")

vr = conn.execute("SELECT * FROM verification_requests WHERE id = ?", (granted,)).fetchone()
check("verification_requests.status = 'LinkedIn Connected'", vr["status"] == "LinkedIn Connected", vr["status"])

ev = conn.execute(
    "SELECT * FROM verification_audit_events WHERE verification_request_id = ? ORDER BY id DESC", (granted,)
).fetchone()
check("audit event_type unchanged", ev["event_type"] == "LinkedIn Connected", ev["event_type"])
check("audit metadata says Sign-In Confirmed", "LinkedIn Sign-In Confirmed" in ev["metadata"])
check("access token NOT in audit metadata", "SECRET_TOKEN_DO_NOT_LOG" not in ev["metadata"])
check("client secret NOT in audit metadata", "test-secret" not in ev["metadata"])

tl = conn.execute(
    "SELECT * FROM candidate_timeline WHERE candidate_id='C02' ORDER BY id DESC"
).fetchone()
check("timeline step says Sign-In Confirmed", tl["step_name"] == "LinkedIn Sign-In Confirmed", tl["step_name"])
check("timeline description avoids 'Verified'", "Verified" not in tl["description"], tl["description"])
check("timeline says not identity verification", "not an identity verification" in tl["description"])

used = conn.execute("SELECT COUNT(*) c FROM linkedin_oauth_states WHERE state = ?", (state,)).fetchone()["c"]
check("state consumed after use", used == 0, used)
conn.close()

# 10. state replay rejected
r = c.get("/auth/linkedin/callback?code=real-code&state=" + state)
check("state replay rejected", "invalid_state" in r.headers.get("location", ""), r.headers.get("location"))

# 11. invalid_grant surfaces as a redirect, never a 500
r = c.get("/auth/linkedin/login?req_id=%d" % granted)
state2 = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
api.requests = types.SimpleNamespace(
    post=lambda *a, **k: FakeResp(400, {"error": "invalid_grant", "error_description": "bad code"}),
    get=fake_get, RequestException=Exception,
)
r = c.get("/auth/linkedin/callback?code=stale&state=" + state2)
check("invalid_grant -> 302 not 500", r.status_code == 302, r.status_code)
check("invalid_grant surfaced in redirect", "invalid_grant" in r.headers.get("location", ""), r.headers.get("location"))

# 12. network failure -> redirect, not 500
r = c.get("/auth/linkedin/login?req_id=%d" % granted)
state3 = parse_qs(urlparse(r.headers["location"]).query)["state"][0]


def boom(*a, **k):
    raise ConnectionError("network down")


api.requests = types.SimpleNamespace(post=boom, get=boom, RequestException=Exception)
r = c.get("/auth/linkedin/callback?code=x&state=" + state3)
check("network failure -> 302 not 500", r.status_code == 302, r.status_code)
check("network failure -> token_request_failed", "token_request_failed" in r.headers.get("location", ""))

# 13. user declined on LinkedIn consent screen
r = c.get("/auth/linkedin/login?req_id=%d" % granted)
state4 = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
r = c.get("/auth/linkedin/callback?error=user_cancelled_authorize&state=" + state4)
check("declined -> 302 error redirect", r.status_code == 302 and "user_cancelled_authorize" in r.headers.get("location", ""),
      r.headers.get("location"))

# 14. expired state rejected
r = c.get("/auth/linkedin/login?req_id=%d" % granted)
state5 = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
conn = api.get_conn()
conn.execute("UPDATE linkedin_oauth_states SET expires_at = ? WHERE state = ?", (0, state5))
conn.commit()
conn.close()
r = c.get("/auth/linkedin/callback?code=x&state=" + state5)
check("expired state rejected", "invalid_state" in r.headers.get("location", ""), r.headers.get("location"))

# 15. legacy manual endpoint still works
r = c.post("/verification/%d/linkedin/connect?name=Ada&email=ada@example.com" % granted)
check("legacy connect endpoint still 200", r.status_code == 200, r.status_code)
conn = api.get_conn()
lv = conn.execute("SELECT * FROM linkedin_verifications WHERE verification_request_id = ?", (granted,)).fetchone()
check("legacy updates same row", lv["name"] == "Ada", lv["name"])
check("legacy still sets identity_status='Verified'", lv["identity_status"] == "Verified")
r2 = c.post("/verification/%d/linkedin/connect?name=X&email=y@z.com" % pending)
check("legacy consent gate intact -> 400", r2.status_code == 400, r2.status_code)
conn.close()

# 16. /verification/by-request/{id} - backs the SPA's /verification/:id route
r = c.get("/verification/by-request/%d" % granted)
check("by-request -> 200", r.status_code == 200, r.status_code)
body = r.json()
check("by-request returns the request id", body.get("id") == granted, body.get("id"))
check("by-request resolves candidate_id", body.get("candidate_id") == "C02", body.get("candidate_id"))
check("by-request includes linkedin row", isinstance(body.get("linkedin"), dict))
check("by-request linkedin status readable", body["linkedin"]["identity_status"] == "Verified")
check("by-request leaks no token", "SECRET_TOKEN_DO_NOT_LOG" not in str(body))

r = c.get("/verification/by-request/999999")
check("by-request unknown id -> 404", r.status_code == 404, r.status_code)

r = c.get("/verification/by-request/%d" % pending)
check("by-request works pre-consent", r.status_code == 200, r.status_code)
check("by-request pre-consent has no linkedin row", r.json().get("linkedin") is None)

# Route collision guard: /verification/{req_id}/timeline must still resolve.
r = c.get("/verification/%d/timeline" % granted)
check("timeline route not shadowed by by-request", r.status_code == 200, r.status_code)
check("timeline returns events", isinstance(r.json(), list) and len(r.json()) > 0)

TOTAL = 60
print("\n%d checks, %d failed" % (TOTAL, len(fails)))
if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL CHECKS PASSED")
