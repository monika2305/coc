"""The public demo lets anyone in, but only to a demo.

    python tests/test_public_demo.py
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.pop("GLASSBOX_PREAUTH_ACCESS", None)
os.environ.pop("GLASSBOX_PUBLIC_DEMO", None)
os.environ.pop("RENDER_EXTERNAL_HOSTNAME", None)

import access  # noqa: E402
import api  # noqa: E402
import demo_mode  # noqa: E402
import limits  # noqa: E402
import manage_users  # noqa: E402
import passwords  # noqa: E402
import repositories  # noqa: E402
import sign_in  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

checks = failures = 0


def check(label, ok, detail=""):
    global checks, failures
    checks += 1
    failures += not ok
    print(("%s  %s%s" % ("PASS" if ok else "FAIL", label, "" if ok else "  -> %r" % (detail,)))
          .encode("ascii", "backslashreplace").decode())


api.DB_PATH = Path(tempfile.mkdtemp()) / "public_demo.db"
api.init_db()
CTX = repositories.default_org_context()


def visitor():
    """Someone on the internet, never the operator's own machine."""
    return TestClient(api.app, client=("203.0.113.9", 40001))


def start():
    return demo_mode.start(api.get_conn, CTX, api.load_sample_data)


def enter(c, role="recruiter", **kwargs):
    return c.post("/auth/demo", json={"role": role}, **kwargs)


def count(table):
    conn = api.get_conn()
    try:
        return conn.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]
    finally:
        conn.close()


print("== A. off unless asked for")
check("A1 starting up changes nothing", start() is None and count("users") == 0 and count("job_openings") == 0)
check("A2 nobody can walk in", enter(visitor()).status_code == 404)
check("A3 the page is told so", visitor().get("/auth/me").json()["demo"] is False)

os.environ["RENDER_EXTERNAL_HOSTNAME"] = "someone-else.onrender.com"
check("A4 another server on Render is not a demo", not demo_mode.configured())
os.environ["RENDER_EXTERNAL_HOSTNAME"] = "glassbox-xgpl.onrender.com"
check("A5 our own demo server is", demo_mode.configured())
os.environ["GLASSBOX_PUBLIC_DEMO"] = "off"
check("A6 unless its owner turns it off", not demo_mode.configured())
del os.environ["GLASSBOX_PUBLIC_DEMO"], os.environ["RENDER_EXTERNAL_HOSTNAME"]
check("A7 a visitor cannot switch it on by naming that server", enter(
    visitor(), headers={"Host": "glassbox-xgpl.onrender.com"}).status_code == 404)

print("== B. on")
os.environ["GLASSBOX_PUBLIC_DEMO"] = "on"
start()
check("B1 one account per role", count("users") == len(access.ROLES), count("users"))
check("B2 the sample data loads itself", count("candidate_core") == 20 and count("job_openings") == 2)
me = visitor().get("/auth/me").json()
check("B3 the page offers the roles", me["demo"] and me["sign_in_required"] and not me["signed_in"], me)
check("B4 without choosing one, the workspace stays shut", visitor().get("/rank").status_code == 401)
people = {role: visitor() for role in access.ROLES}
for role, c in people.items():
    r = enter(c, role)
    check("B5 %s gets exactly that role" % role, r.status_code == 200
          and c.get("/auth/me").json()["permissions"] == sorted(access.ROLES[role]), r.text)
check("B6 an invented role is refused", enter(visitor(), "owner").status_code == 422)
people["recruiter"].post("/candidate/C03/reveal")
start()
check("B7 restarting keeps the accounts and what visitors did", count("users") == len(access.ROLES)
      and "Identity Revealed" in people["recruiter"].get("/candidate/C03/timeline").text)

print("== C. roles hold")
check("C1 the recruiter can reveal from anywhere",
      people["recruiter"].post("/candidate/C04/reveal").status_code == 200)
check("C2 compliance cannot see who a candidate is",
      people["compliance"].get("/candidate/C04/identity").status_code == 403)
check("C3 only the admin reloads the data", people["recruiter"].post("/seed-sample").status_code == 403
      and people["admin"].post("/seed-sample").status_code == 200)
check("C4 reloading signs nobody out", people["recruiter"].get("/rank").status_code == 200)
before = people["admin"].get("/evaluation-criteria").json()
r = people["admin"].post("/evaluation-criteria", json={
    "weight_resume": 0.5, "weight_assessment": 0.3, "weight_experience": 0.2, "is_locked": False})
check("C5 no visitor can unlock the formula", r.status_code == 403
      and people["admin"].get("/evaluation-criteria").json() == before, r.text)
check("C6 the audit trail says it was a demo account", "Demo recruiter (recruiter@demo.invalid)"
      in people["admin"].get("/audit-ledger?limit=500").text)
check("C7 the ledger is intact", people["admin"].get("/audit-ledger/verify").json()["intact"])

print("== F. when the data outlives a restart")
check("F1 on a temporary disk the admin may clear it", people["admin"].get("/auth/me").json()["can_clear"])
real_keeps, demo_mode.keeps_data = demo_mode.keeps_data, lambda: True
check("F2 the page is told to hide the buttons", not people["admin"].get("/auth/me").json()["can_clear"])
rows = count("candidate_core")
for label, call in (
        ("reset", lambda: people["admin"].post("/reset")),
        ("reload", lambda: people["admin"].post("/seed-sample")),
        ("clear overrides", lambda: people["admin"].delete("/overrides")),
        ("replace everyone", lambda: people["admin"].post("/candidates/bulk", data={
            "clear_existing": "true", "candidates_json": "[]"}))):
    r = call()
    check("F3 a visitor cannot " + label, r.status_code == 403 and "share" in r.text, (r.status_code, r.text))
check("F4 and nothing was lost", count("candidate_core") == rows)
demo_mode.keeps_data = real_keeps


def aged(number, days):
    conn = api.get_conn()
    repositories.candidates.create_candidate(
        conn, CTX, number, skills="[]", years_experience=1, evidence_snippets="[]",
        assessment_score=0, assessment_skill_evidence="{}", job_id="job_001")
    conn.execute("INSERT INTO candidate_timeline (organization_id, candidate_id, step_name, created_at) "
                 "VALUES (?, ?, 'Applied', datetime('now', ?))", (CTX.organization_id, number, "-%d days" % days))
    conn.commit()
    conn.close()


aged("C97", 6)
aged("C98", 8)
conn = api.get_conn()
conn.execute("UPDATE candidate_timeline SET created_at = datetime('now', ?) WHERE candidate_id = 'C01'", ("-30 days",))
conn.commit()
conn.close()
erased = demo_mode.erase_old_visitors(api.get_conn, CTX, api.sample_candidate_ids())
check("F5 only a visitor's application over a week old is erased", erased == ["C98"], erased)
check("F6 it is really gone, and a newer one is not", count("candidate_core") == rows + 1
      and people["recruiter"].get("/candidate/C97/evidence").status_code == 200)

print("== D. the cookie")
plain = enter(visitor()).headers["set-cookie"].lower()
proxied = enter(visitor(), headers={"X-Forwarded-Proto": "https"}).headers["set-cookie"].lower()
check("D1 hidden from scripts and other sites", "httponly" in proxied and "samesite=strict" in proxied)
check("D2 https only when the visitor used https", "secure" in proxied and "secure" not in plain)
c = visitor()
enter(c, "admin")
old = c.cookies[sign_in.COOKIE]
enter(c, "reviewer")
thief = visitor()
thief.cookies.set(sign_in.COOKIE, old)
check("D3 switching role ends the previous session", not thief.get("/auth/me").json()["signed_in"])

print("== E. a demo never shares a workspace with real people")
del os.environ["GLASSBOX_PUBLIC_DEMO"]
check("E1 turning it off ends open sessions", not people["admin"].get("/auth/me").json()["signed_in"])
check("E2 and leaves the workspace shut, not open", visitor().get("/rank").status_code == 401
      and people["admin"].post("/reset").status_code == 401)
os.environ["GLASSBOX_PUBLIC_DEMO"] = "on"
check("E3 back on, it works again", people["admin"].get("/auth/me").json()["signed_in"])
secret = passwords.new_token()
manage_users.getpass.getpass = lambda prompt: secret
manage_users.main(["add", "asha@example.com", "Asha", "--role", "admin"])
check("E4 a real account ends the demo at once", not people["admin"].get("/auth/me").json()["signed_in"]
      and enter(visitor()).status_code == 404)
check("E5 and the server says why", "ignored" in start())
real = visitor()
check("E6 the real account signs in normally", real.post(
    "/auth/sign-in", json={"email": "asha@example.com", "password": secret}).status_code == 200)
check("E7 demo accounts have no usable password", visitor().post(
    "/auth/sign-in", json={"email": "admin@demo.invalid", "password": "admin@demo.invalid"}).status_code == 401)
limits.reset()

print("\n%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
