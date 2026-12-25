"""
Pre-auth authorization: the Phase 3A P0 holes stay closed.

Every check here drives a real FastAPI route through the HTTP layer, with a real
client address, because that is the thing that was vulnerable. Testing the helper
in security.py would prove only that the helper works, not that the endpoint uses
it -- so each P0 endpoint is called the way an attacker would call it, and a route
that answered 404 would fail the test rather than silently pass.

Two client identities are used throughout:

    local  -- 127.0.0.1, the operator's own machine, which must keep working
    remote -- 203.0.113.9 (a documentation-only address), which must be refused

The suite deliberately does NOT set GLASSBOX_PREAUTH_ACCESS for most checks: it
exercises the shipped default, so a future change of default is caught here.

    python tests/test_preauth_authorization.py
"""
import io
import json
import os
import pathlib
import sys
import tempfile

# Exercise the shipped default, whatever the developer's environment says.
os.environ.pop("GLASSBOX_PREAUTH_ACCESS", None)

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import api  # noqa: E402
import repositories  # noqa: E402
import security  # noqa: E402
import protected_attributes as firewall  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

api.DB_PATH = pathlib.Path(tempfile.mkdtemp()) / "preauth.db"
api.init_db()

LOCAL = TestClient(api.app, client=("127.0.0.1", 40001))
REMOTE = TestClient(api.app, client=("203.0.113.9", 40002))

fails = []
total = [0]


def check(label, cond, detail=""):
    total[0] += 1
    line = ("PASS  " if cond else "FAIL  ") + label + (("  -> " + str(detail)) if detail else "")
    print(line.encode("ascii", "backslashreplace").decode("ascii"))
    if not cond:
        fails.append(label)


def canonical(payload):
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


check("P0 the shipped default mode is 'local'", security.preauth_mode() == "local",
      security.preauth_mode())

# Preconditions: the demo workflow the operator relies on still works locally.
check("S1 local operator can reset", LOCAL.post("/reset").status_code == 200)
check("S2 local operator can load the demo", LOCAL.post("/seed-sample").status_code == 200)
check("S3 the demo loaded its 20 candidates",
      len(LOCAL.get("/rank?job_id=job_001").json()["results"]) == 20)


# =========================================================================
# 1-5. IDENTITY
# =========================================================================
# A freshly seeded candidate is blind. The route must not yield PII.
r = LOCAL.get("/candidate/C02/identity")
check("I1 identity endpoint refuses an unrevealed candidate", r.status_code == 403,
      r.status_code)
body = r.text.lower()
for field in ("@example.com", "state university", "san francisco"):
    check("I1 the refusal leaks no %s" % field, field not in body)
conn = api.get_conn()
vault = repositories.candidates.get_candidate_identity(
    conn, repositories.default_org_context(), "C02")
conn.close()
check("I1 the candidate's real name is NOT in the refusal body",
      (vault["name"] or "").lower() not in body, vault["name"])
check("I1 the route exists (a 404 here would make this test meaningless)",
      r.status_code != 404)

# The legitimate workflow: reveal, then read.
rev = LOCAL.post("/candidate/C02/reveal")
check("I2 local operator can perform the audited reveal", rev.status_code == 200,
      rev.status_code)
after = LOCAL.get("/candidate/C02/identity")
check("I2 identity is readable after a legitimate reveal", after.status_code == 200,
      after.status_code)
check("I2 the revealed payload carries the real identity",
      after.json().get("name") == vault["name"], after.json().get("name"))
check("I2 the revealed payload reports identity_revealed",
      after.json().get("identity_revealed") is True)
check("I2 the reveal was recorded in the audit timeline",
      any(e["step_name"] == "Identity Revealed"
          for e in LOCAL.get("/candidate/C02/timeline").json()["timeline"]))

# 3. an anonymous remote caller cannot reveal, nor read.
check("I3 remote caller cannot reveal a candidate",
      REMOTE.post("/candidate/C03/reveal").status_code == 403)
conn = api.get_conn()
still_blind = repositories.candidates.get_candidate_identity(
    conn, repositories.default_org_context(), "C03")
conn.close()
check("I3 the refused reveal did not flip the flag",
      not bool(still_blind["identity_revealed"]))
check("I3 remote caller cannot read an unrevealed identity",
      REMOTE.get("/candidate/C03/identity").status_code == 403)
check("I3 remote caller cannot read an ALREADY revealed identity either",
      REMOTE.get("/candidate/C02/identity").status_code == 403)
remote_body = REMOTE.get("/candidate/C02/identity").text.lower()
check("I3 the remote refusal leaks no PII",
      (vault["name"] or "").lower() not in remote_body)

# 4/5. ranking sanitisation is unchanged in both directions.
ranked = {x["candidate_id"]: x for x in LOCAL.get("/rank?job_id=job_001").json()["results"]}
check("I4 rank withholds the name of an unrevealed candidate",
      ranked["C03"].get("revealed_name") in (None, "") and
      ranked["C03"].get("display_id", "").startswith("Candidate #"),
      (ranked["C03"].get("revealed_name"), ranked["C03"].get("display_id")))
check("I4 rank reports the unrevealed candidate as not revealed",
      ranked["C03"].get("is_revealed") in (False, None), ranked["C03"].get("is_revealed"))
check("I5 rank surfaces the name only after a legitimate reveal",
      ranked["C02"].get("revealed_name") == vault["name"], ranked["C02"].get("revealed_name"))
check("I5 rank still returns the full pool", len(ranked) == 20, len(ranked))
rank_remote = canonical(REMOTE.get("/rank?job_id=job_001").json())
check("I5 ranking is unchanged for a remote caller (not a privileged operation)",
      rank_remote == canonical(LOCAL.get("/rank?job_id=job_001").json()))


# =========================================================================
# 6-8. PROTECTED ATTRIBUTES
# =========================================================================
# Candidate self-declaration is public intake and must keep working: this is how
# the application form submits a declaration.
link = {"X-Application-Token": LOCAL.post("/candidate/C04/private-link").json()["application_token"]}
check("A7 a stranger without the candidate's link cannot declare for them",
      REMOTE.post("/candidate/C04/protected-attributes", json={"consent_given": False}).status_code == 401)
decl = REMOTE.post("/candidate/C04/protected-attributes", headers=link,
                   json={"community_category": "BC", "consent_given": True})
check("A7 a candidate can still submit their own declaration", decl.status_code == 200,
      decl.status_code)

got = REMOTE.get("/candidate/C04/protected-attributes")
check("A6 remote caller cannot read protected attributes", got.status_code == 403,
      got.status_code)
check("A6 the route exists (not a 404 false pass)", got.status_code != 404)
low = got.text.lower()
for leak in ("\"bc\"", "community_category\": \"", "disability"):
    check("A6 the refusal does not echo %s" % leak, leak not in low)
check("A7 the local compliance workflow can still read it",
      LOCAL.get("/candidate/C04/protected-attributes").status_code == 200)
check("A7 the stored declaration is intact",
      LOCAL.get("/candidate/C04/protected-attributes").json()["attributes"]["community_category"] == "BC")

# 8. the firewall is untouched: declared values never reach scoring or ranking.
rank_text = canonical(LOCAL.get("/rank?job_id=job_001").json())
leaked = sorted(f for f in firewall.PROTECTED_FIELDS if f in rank_text)
check("A8 no protected field name appears in the ranking response", leaked == [], leaked)
check("A8 no declared value appears in the ranking response",
      "community_category" not in rank_text and "disability_status" not in rank_text)
before_decl = canonical(LOCAL.get("/candidate/C04/evidence").json())
LOCAL.post("/candidate/C04/protected-attributes",
           json={"community_category": "ST", "disability_status": "Yes", "consent_given": True})
check("A8 changing a declaration does not change the candidate's evidence",
      canonical(LOCAL.get("/candidate/C04/evidence").json()) == before_decl)
check("A8 changing a declaration does not change the ranking",
      canonical(LOCAL.get("/rank?job_id=job_001").json()) == rank_text)
conn = api.get_conn()
core = dict(repositories.candidates.get_candidate(
    conn, repositories.default_org_context(), "C04"))
conn.close()
payload = firewall.build_ai_candidate_payload(core, resume_text=core.get("raw_resume_text") or "")
check("A8 the merit payload still excludes every protected field",
      not (set(payload) & set(firewall.PROTECTED_FIELDS)), sorted(payload))


# =========================================================================
# 9-14. DESTRUCTIVE OPERATIONS
# =========================================================================
ORG_B = "org_preauth_b"
B = repositories.OrgContext(ORG_B)
conn = api.get_conn()
repositories.organizations.create_organization(conn, ORG_B, "Pre-auth Tenant B", is_demo=False)
conn.execute(
    """INSERT INTO job_openings (organization_id, id, job_code, title, description,
                                 required_skills, preferred_skills, min_experience, status)
       VALUES (?, 'job_001', 'GH-2026-001', 'B role', 'd', '[]', '[]', 2.0, 'Open')""", (ORG_B,))
repositories.candidates.create_candidate(
    conn, B, "C01", job_id="job_001", skills='["Python"]', years_experience=4.0,
    evidence_snippets="[]", assessment_score=0.6, assessment_skill_evidence="{}")
repositories.candidates.create_identity(
    conn, B, "C01", job_id="job_001", name="B Person", email="b@b.test", phone="", location="",
    college="C", college_tier="tier2", employment_gap_months=0, zip_code="zip_00000")
repositories.selections.upsert_decision(conn, B, "job_001", "C01", "SELECTED", "Selected")
repositories.overrides.insert_event(
    conn, B, candidate_id="C01", ai_rank=1, ai_recommended=True, recruiter_decision=False,
    proxy_group="g", reason="B override", revealed_at_decision=False)
conn.commit()
conn.close()


def org_b_state():
    conn = api.get_conn()
    s = {
        "candidates": repositories.candidates.count_candidates(conn, B),
        "jobs": repositories.jobs.count_jobs(conn, B),
        "selection": (repositories.selections.get_selection(conn, B, "job_001", "C01") or {})
                     and repositories.selections.get_selection(conn, B, "job_001", "C01")["status"],
        "overrides": len(repositories.overrides.list_events(conn, B)),
        "identity": repositories.candidates.get_candidate_identity(conn, B, "C01")["name"],
    }
    conn.close()
    return s


BASE_B = org_b_state()
check("D0 organization B is populated", all(BASE_B.values()), BASE_B)

# 13/14. the intended demo operations still work locally...
check("D13 the intended demo reset still works", LOCAL.post("/reset").status_code == 200)
check("D14 the intended demo seed still works", LOCAL.post("/seed-sample").status_code == 200)
check("D13 the reseeded demo is the usual dataset",
      len(LOCAL.get("/rank?job_id=job_001").json()["results"]) == 20)

# 9-12. ...and they cannot reach a non-demo organization, by either route.
check("D9 reset does not destroy the non-demo organization",
      org_b_state() == BASE_B,
      {k: (BASE_B[k], org_b_state()[k]) for k in BASE_B if BASE_B[k] != org_b_state()[k]})
check("D10 seed does not modify the non-demo organization", org_b_state() == BASE_B)
check("D12 clearing overrides locally does not touch the non-demo organization",
      LOCAL.delete("/overrides").status_code == 200 and org_b_state() == BASE_B)
bulk = LOCAL.post("/candidates/bulk",
                  data={"clear_existing": "true", "candidates_json": json.dumps([])})
check("D11 a local bulk clear is accepted", bulk.status_code == 200, bulk.status_code)
check("D11 bulk clear did not destroy the non-demo organization's data",
      org_b_state() == BASE_B,
      {k: (BASE_B[k], org_b_state()[k]) for k in BASE_B if BASE_B[k] != org_b_state()[k]})

# The repository guard is still the backstop for a non-demo organization.
conn = api.get_conn()
try:
    repositories.demo.clear_organization_data(conn, B)
    check("D9 the repository refuses to clear a non-demo organization", False, "allowed")
except repositories.demo.DemoResetRefused:
    check("D9 the repository refuses to clear a non-demo organization", True)
conn.close()

# Remote callers are refused every destructive route.
LOCAL.post("/reset"); LOCAL.post("/seed-sample")
before_demo = len(LOCAL.get("/rank?job_id=job_001").json()["results"])
for label, fn in (
    ("POST /reset", lambda: REMOTE.post("/reset")),
    ("POST /seed-sample", lambda: REMOTE.post("/seed-sample")),
    ("DELETE /overrides", lambda: REMOTE.delete("/overrides")),
    ("POST /candidates/bulk (clear_existing)",
     lambda: REMOTE.post("/candidates/bulk",
                         data={"clear_existing": "true", "candidates_json": json.dumps([])})),
):
    resp = fn()
    check("D remote caller is refused %s" % label, resp.status_code == 403, resp.status_code)
check("D the refused destructive calls left the demo intact",
      len(LOCAL.get("/rank?job_id=job_001").json()["results"]) == before_demo)
check("D the refused destructive calls left organization B intact", org_b_state() == BASE_B)


# =========================================================================
# MODE BEHAVIOUR: the policy itself fails closed
# =========================================================================
def with_mode(value, fn):
    prev = os.environ.get(security.ENV_VAR)
    if value is None:
        os.environ.pop(security.ENV_VAR, None)
    else:
        os.environ[security.ENV_VAR] = value
    try:
        return fn()
    finally:
        if prev is None:
            os.environ.pop(security.ENV_VAR, None)
        else:
            os.environ[security.ENV_VAR] = prev


check("M1 'closed' refuses even the local operator",
      with_mode("closed", lambda: LOCAL.post("/reset").status_code) == 403)
check("M2 'open' allows a remote caller (explicit operator choice)",
      with_mode("open", lambda: REMOTE.post("/reset").status_code) == 200)
check("M3 an unrecognised mode fails closed, it does not fall back to permissive",
      with_mode("yes-please", lambda: LOCAL.post("/reset").status_code) == 403)
check("M4 an empty value means the default, not 'open'",
      with_mode("", lambda: REMOTE.post("/reset").status_code) == 403)
check("M5 the policy never consults a client-controlled header",
      with_mode(None, lambda: REMOTE.post(
          "/reset", headers={"X-Forwarded-For": "127.0.0.1",
                             "X-Real-IP": "127.0.0.1",
                             "Host": "localhost"}).status_code) == 403)
check("M6 a spoofed forwarding header cannot read an identity either",
      with_mode(None, lambda: REMOTE.get(
          "/candidate/C02/identity",
          headers={"X-Forwarded-For": "127.0.0.1"}).status_code) == 403)

# Non-privileged routes are untouched by the policy in every mode.
for mode in (None, "local", "closed", "open"):
    code = with_mode(mode, lambda: REMOTE.get("/rank?job_id=job_001").status_code)
    check("M7 ranking stays available with mode=%s" % mode, code == 200, code)
    code = with_mode(mode, lambda: REMOTE.get("/health").status_code)
    check("M7 health stays available with mode=%s" % mode, code == 200, code)

LOCAL.post("/reset"); LOCAL.post("/seed-sample")

# Static guarantee: no privileged endpoint lost its guard.
api_src = io.open(ROOT / "api.py", encoding="utf-8").read()
for op in ("OP_READ_IDENTITY", "OP_REVEAL_IDENTITY", "OP_READ_PROTECTED", "OP_RESET_DEMO",
           "OP_SEED_DEMO", "OP_CLEAR_OVERRIDES", "OP_BULK_REPLACE"):
    check("G every privileged operation is guarded in api.py (%s)" % op,
          "security.%s" % op in api_src)
check("G no hardcoded password, key or token was introduced",
      not any(w in io.open(ROOT / "security.py", encoding="utf-8").read().lower()
              for w in ("password", "api_key", "secret =", "token =")))
check("G the interim mechanism documents that it is temporary",
      "TEMPORARY" in io.open(ROOT / "security.py", encoding="utf-8").read().upper())


print("")
print("%d checks, %d failed" % (total[0], len(fails)))
if fails:
    print("FAILED: " + ", ".join(fails))
    sys.exit(1)
print("pre-auth authorization: OK")
