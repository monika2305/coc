"""An application belongs to whoever holds its private link, and to nobody else.

    python tests/test_private_links.py
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.pop("GLASSBOX_PREAUTH_ACCESS", None)

import access  # noqa: E402
import api  # noqa: E402
import manage_users  # noqa: E402
import passwords  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

checks = failures = 0


def check(label, ok, detail=""):
    global checks, failures
    checks += 1
    failures += not ok
    print(("%s  %s%s" % ("PASS" if ok else "FAIL", label, "" if ok else "  -> %r" % (detail,)))
          .encode("ascii", "backslashreplace").decode())


api.DB_PATH = Path(tempfile.mkdtemp()) / "links.db"
api.init_db()
local = TestClient(api.app, client=("127.0.0.1", 40001))
far = TestClient(api.app, client=("203.0.113.9", 40002))


def key(token):
    return {access.APPLICATION_HEADER: token}


def apply(name):
    return far.post("/candidate/apply", data={
        "name": name, "email": "a@example.com", "job_id": "job_001",
        "resume_text": "Built FastAPI and Python services with SQL. Jan 2020 - Mar 2023."}).json()


def attempts(cid, headers):
    """Everything a candidate can do, tried on one application."""
    return {
        "status": far.get("/candidate/status/" + cid, headers=headers).status_code,
        "explanation": far.get("/candidate/%s/explanation" % cid, headers=headers).status_code,
        "questions": far.get("/candidate/assessment?candidate_id=" + cid, headers=headers).status_code,
        "declaration": far.post("/candidate/%s/protected-attributes" % cid, headers=headers,
                                json={"community_category": "BC", "consent_given": True}).status_code,
        "assessment": far.post("/candidate/assessment/submit", headers=headers,
                               json={"candidate_id": cid, "answers": {}}).status_code,
        "review": far.post("/candidate/%s/review-request" % cid, headers=headers,
                           json={"reason": "Please look at this again."}).status_code,
    }


print("== A. before any account exists")
local.post("/seed-sample")
check("A1 a stranger can do nothing by guessing C05", set(attempts("C05", {}).values()) == {401}, attempts("C05", {}))
check("A1b nor issue themselves a link", far.post("/candidate/C05/private-link").status_code == 403)
check("A2 the local demo still works without a link", local.get("/candidate/C05/explanation").status_code == 200)
mine, other = apply("First Person"), apply("Second Person")
A, B = mine["candidate_id"], other["candidate_id"]
check("A3 applying gives a link", len(mine["application_token"]) >= 40 and mine["application_token"] != other["application_token"])

print("== B. links")
SECRET = passwords.new_token()
manage_users.getpass.getpass = lambda prompt: SECRET
for role in ("recruiter", "reviewer"):
    manage_users.main(["add", role + "@example.com", role.title(), "--role", role])
check("B1 my link opens my application by itself",
      far.get("/application", headers=key(mine["application_token"])).json().get("candidate_id") == A)
check("B2 it says what is left to do",
      far.get("/application", headers=key(mine["application_token"])).json()["stages"]["assessment_completed"] is False)
got = attempts(B, key(mine["application_token"]))
check("B3 my link does nothing on someone else's", set(got.values()) == {401}, got)
got = attempts(B, key("x" * 43))
check("B4 nor does a made-up one", set(got.values()) == {401}, got)
check("B5 a real and an invented candidate look the same to a stranger",
      far.get("/candidate/status/" + B).json() == far.get("/candidate/status/C9999").json())
got = attempts(A, key(mine["application_token"]))
check("B6 my link does everything on mine", set(got.values()) == {200}, got)
check("B7 once accounts exist, being local is not enough", local.get("/candidate/C05/explanation").status_code == 401)
conn = api.get_conn()
stored = [tuple(r) for r in conn.execute("SELECT * FROM candidate_links")]
logged = str([tuple(r) for r in conn.execute("SELECT * FROM audit_ledger")]) + str(
    [tuple(r) for r in conn.execute("SELECT * FROM candidate_timeline")])
conn.close()
check("B8 the database never holds a working link", mine["application_token"] not in str(stored) + logged)

print("== C. replacing a link")
people = {}
for role in ("recruiter", "reviewer"):
    people[role] = TestClient(api.app, client=("203.0.113.9", 40003))
    people[role].post("/auth/sign-in", json={"email": role + "@example.com", "password": SECRET})
check("C1 signing in does not let a recruiter act as a candidate",
      people["recruiter"].post("/candidate/%s/review-request" % B, json={"reason": "Pretending to be them."}).status_code == 401)
check("C2 a reviewer cannot issue links", people["reviewer"].post("/candidate/%s/private-link" % B).status_code == 403)
new = people["recruiter"].post("/candidate/%s/private-link" % B).json()["application_token"]
check("C3 a recruiter can replace a lost link", far.get("/application", headers=key(new)).json()["candidate_id"] == B)
check("C4 the old one stops working", far.get("/application", headers=key(other["application_token"])).status_code == 401)
last = people["recruiter"].get("/candidate/%s/timeline" % B).json()["timeline"][-1]
check("C5 and the trail says who did it",
      last["step_name"] == "Private Link Issued" and last["actor"] == "Recruiter (recruiter@example.com)", last)
check("C6 demo candidates can be given one",
      far.get("/application", headers=key(people["recruiter"].post("/candidate/C05/private-link").json()["application_token"]))
      .json()["candidate_id"] == "C05")

print("== D. resetting")
manage_users.main(["role", "recruiter@example.com", "admin"])
check("D1 a reset clears applications and their links", people["recruiter"].post("/reset").status_code == 200
      and far.get("/application", headers=key(new)).status_code == 401)
check("D2 a reused number does not inherit an old link", people["recruiter"].post("/seed-sample").status_code == 200
      and far.get("/application", headers=key(mine["application_token"])).status_code == 401)

print("\n%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
