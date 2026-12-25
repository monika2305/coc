"""Each role can do its own job and nothing else, on every endpoint.

    python tests/test_roles.py
"""
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.pop("GLASSBOX_PREAUTH_ACCESS", None)

import access  # noqa: E402
import api  # noqa: E402
import manage_users  # noqa: E402
import passwords  # noqa: E402
import repositories  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

checks = failures = 0


def check(label, ok, detail=""):
    global checks, failures
    checks += 1
    failures += not ok
    print(("%s  %s%s" % ("PASS" if ok else "FAIL", label, "" if ok else "  -> %r" % (detail,)))
          .encode("ascii", "backslashreplace").decode())


api.DB_PATH = Path(tempfile.mkdtemp()) / "roles.db"
api.init_db()
SECRET = passwords.new_token()  # generated per run
manage_users.getpass.getpass = lambda prompt: SECRET


def client(host="127.0.0.1"):
    return TestClient(api.app, client=(host, 40001), raise_server_exceptions=False)


print("== A. the table")
served = {(method.upper(), path) for path, methods in api.app.openapi()["paths"].items() for method in methods}
check("A1 every endpoint has a rule", served <= set(access.POLICY), served - set(access.POLICY))
check("A2 and every rule has an endpoint", set(access.POLICY) <= served, set(access.POLICY) - served)
check("A3 nobody who decides on candidates reads individual declarations",
      not any(access.HIRE in p and access.PROTECTED in p for p in access.ROLES.values()))
check("A4 a recruiter cannot close a complaint about a recruiter's decision",
      access.REVIEW not in access.ROLES["recruiter"])

print("== B. before any account exists")
anyone = client()
check("B1 the local demo needs no sign-in", anyone.post("/seed-sample").status_code == 200
      and anyone.get("/rank?job_id=job_001").status_code == 200)
check("B2 the page is told so", anyone.get("/auth/me").json()["sign_in_required"] is False)
check("B3 sensitive actions are still local only", client("203.0.113.9").post("/reset").status_code == 403)
anyone.post("/candidate/C02/reveal")
anyone.post("/candidate/selection/toggle", json={"job_id": "job_001", "candidate_id": "C02"})
name = anyone.get("/candidate/C02/identity").json()["name"]

print("== C. every endpoint, as every role")
people = {}
for role in access.ROLES:
    manage_users.main(["add", role + "@example.com", role.title(), "--role", role])
    people[role] = client("203.0.113.9")
    r = people[role].post("/auth/sign-in", json={"email": role + "@example.com", "password": SECRET})
    check("C0 %s signs in, from anywhere" % role, r.status_code == 200, r.text)


def call(c, method, path):
    """Hit the real route with ids that match nothing, so allowed calls change nothing."""
    return c.request(method, re.sub(r"\{[^}]*\}", "999999", path))


# Only the refusals are fired at the live app for the endpoints that would act.
ACTS = {("POST", "/reset"), ("POST", "/seed-sample"), ("DELETE", "/overrides"),
        ("POST", "/ai/learning-analysis"), ("POST", "/ai/evaluate-system"), ("POST", "/candidates/bulk")}
REFUSED = "does not allow this"
for (method, path), permission in sorted(access.POLICY.items(), key=str):
    if permission is access.PUBLIC:
        continue
    if permission == access.CANDIDATE:
        # Needs the candidate's own link, which no role stands in for.
        # A 422 is a body refused before the handler could check the link.
        codes = {call(c, method, path).status_code for c in [client(), *people.values()]}
        check("C3 no role acts as a candidate: %s %s" % (method, path), codes <= {401, 422}, codes)
        continue
    r = call(client(), method, path)
    check("C1 signed out: %s %s" % (method, path), r.status_code == 401, r.status_code)
    wrong = []
    for role, c in people.items():
        may = permission in access.ROLES[role]
        if may and (method, path) in ACTS:
            continue
        r = call(c, method, path)
        if (r.status_code == 403 and REFUSED in r.text) == may or r.status_code == 401:
            wrong.append((role, r.status_code))
    check("C2 roles: %s %s" % (method, path), not wrong, wrong)

print("== D. what they can see")
for role, c in people.items():
    sees = name in c.get("/rank?job_id=job_001").text, name in c.get("/job/job_001/selections").text
    expected = access.IDENTITY in access.ROLES[role]
    check("D1 %s %s a revealed name in the ranking and selections" % (role, "sees" if expected else "never sees"),
          sees == (expected, expected), sees)
for role in ("reviewer", "compliance"):
    leaks = [p for m, p in access.POLICY if m == "GET" and access.POLICY[(m, p)] in access.ROLES[role]
             and name in people[role].get(re.sub(r"\{job_id\}", "job_001", re.sub(r"\{candidate_id\}", "C02", p))
                                          + ("?candidate_a=C02&candidate_b=C03" if "compare" in p else "")).text]
    check("D2 no page gives %s the name" % role, not leaks, leaks)
base = people["admin"].get("/rank?job_id=job_001").json()["results"]
other = people["compliance"].get("/rank?job_id=job_001").json()["results"]
check("D3 everyone sees the same order and scores",
      [(x["candidate_id"], x["final_score"]) for x in base] == [(x["candidate_id"], x["final_score"]) for x in other])
people["compliance"].get("/candidate/C04/protected-attributes")
check("D4 compliance reads a declaration, admin cannot",
      people["compliance"].get("/candidate/C04/protected-attributes").status_code == 200
      and people["admin"].get("/candidate/C04/protected-attributes").status_code == 403)

print("== E. ways around it")
r = people["recruiter"].post("/candidates/bulk", data={"clear_existing": "true", "candidates_json": "[]"})
check("E1 a recruiter cannot wipe the pool through an upload", r.status_code == 403, r.status_code)
check("E2 nothing was wiped", len(people["admin"].get("/rank?job_id=job_001").json()["results"]) == 20)
check("E3 but can upload", people["recruiter"].post("/candidates/bulk", data={"candidates_json": "[]"}).status_code != 403)
os.environ["GLASSBOX_PREAUTH_ACCESS"] = "open"
check("E4 the old open setting no longer opens anything",
      client().get("/rank").status_code == 401 and people["recruiter"].post("/reset").status_code == 403)
os.environ.pop("GLASSBOX_PREAUTH_ACCESS")
check("E5 a typed name is not a sign-in", client().get("/rank", headers={"X-GlassBox-Actor": "Admin"}).status_code == 401)
check("E6 candidates still need no account", client("203.0.113.9").get("/job/job_001").status_code == 200
      and client("203.0.113.9").post("/candidate/apply", data={
          "name": "New Person", "email": "n@example.com", "resume_text": "Python"}).status_code == 200)

print("== F. changing roles")
manage_users.main(["role", "recruiter@example.com", "reviewer"])
check("F1 a new role applies at once, without signing in again",
      people["recruiter"].post("/candidate/C03/reveal").status_code == 403
      and people["recruiter"].get("/auth/me").json()["user"]["role"] == "reviewer")
ledger = people["admin"].get("/audit-ledger?limit=500").json()["entries"]
check("F2 the change is in the ledger", any(e["event_type"] == "ROLE_CHANGED" and e["detail"].get("role") == "reviewer" for e in ledger))
for role in access.ROLES:
    manage_users.main(["suspend", role + "@example.com"])
check("F3 suspending everyone locks the workspace, it does not reopen it",
      client().get("/rank").status_code == 401 and people["admin"].get("/rank").status_code == 401)

print("\n%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
