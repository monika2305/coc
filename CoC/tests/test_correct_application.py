"""An applicant is told how they are judged, and can correct a resume without applying twice.

    python tests/test_correct_application.py
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
for name in ("GLASSBOX_PREAUTH_ACCESS", "RENDER_EXTERNAL_HOSTNAME"):
    os.environ.pop(name, None)
os.environ["GLASSBOX_PUBLIC_DEMO"] = "on"

import api  # noqa: E402
import demo_mode  # noqa: E402
import repositories  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

checks = failures = 0


def check(label, ok, detail=""):
    global checks, failures
    checks += 1
    failures += not ok
    print(("%s  %s%s" % ("PASS" if ok else "FAIL", label, "" if ok else "  -> %r" % (detail,)))
          .encode("ascii", "backslashreplace").decode())


api.DB_PATH = Path(tempfile.mkdtemp()) / "correct.db"
api.init_db()
demo_mode.start(api.get_conn, repositories.default_org_context(), api.load_full_demo)
applicant = TestClient(api.app, client=("203.0.113.5", 40001))
recruiter = TestClient(api.app, client=("203.0.113.6", 40002))
recruiter.post("/auth/demo", json={"role": "recruiter"})

FIRST = "Kim Lee\n2 years of experience\n- Built small Python tools for a library"
BETTER = "Kim Lee\n4 years of experience\n- Built small Python tools for a library\n- Wrote SQL reports over a large orders database"


def apply(text, token=None, job="job_001", name="Kim Lee"):
    return applicant.post("/candidate/apply", data={"name": name, "email": "kim@example.com", "job_id": job, "resume_text": text},
                          headers={"X-Application-Token": token} if token else {})


def ranking(job="job_001"):
    return {r["candidate_id"]: r for r in recruiter.get("/rank", params={"job_id": job}).json()["results"]}


print("== A. told beforehand")
told = applicant.get("/job/GH-2026-001").json()["score_weights"]
check("A1 anyone can see the weights before applying", told == {"skills": .5, "assessment": .3, "experience": .2}, told)

print("== B. correcting")
one = apply(FIRST).json()
cid, token = one["candidate_id"], one["application_token"]
before = len(ranking())
two = apply(BETTER, token, name="Kim R. Lee").json()
check("B1 it stays one application with the same link", two["candidate_id"] == cid and two["application_token"] == token
      and len(ranking()) == before, (two["candidate_id"], len(ranking()), before))
row = ranking()[cid]
check("B2 the new resume is what counts", set(row["skills"]) == {"Python", "SQL"} and row["years_experience"] == 4, (row["skills"], row["years_experience"]))
lines = recruiter.get(f"/candidate/{cid}/evidence-sources").json()["lines"]
check("B3 its evidence sources are replaced too", any("SQL reports" in line for line in lines) and set(lines.values()) == {"rules"}, lines)
steps = [e["step_name"] for e in recruiter.get(f"/candidate/{cid}/timeline").json()["timeline"]]
check("B4 the history shows both, and stays honest", steps.count("Resume Submitted") == 1 and steps.count("Resume Corrected") == 1, steps)
check("B5 it still opens with the same link", applicant.get("/application", headers={"X-Application-Token": token}).json()["candidate_id"] == cid)
check("B6 the applicant stays hidden", not row["identity_revealed"] and "Kim" not in str(row))

print("== C. limits")
other = apply(BETTER, token, job="job_002").json()
check("C1 another job is another application", other["candidate_id"] != cid and other["application_token"] != token)
fresh = apply(FIRST, "not-a-real-link").json()
check("C2 a wrong link changes nobody else's application", fresh["candidate_id"] not in (cid, other["candidate_id"])
      and set(ranking()[cid]["skills"]) == {"Python", "SQL"})
applicant.post("/candidate/assessment/submit", json={"candidate_id": cid, "answers": {}}, headers={"X-Application-Token": token})
late = apply(FIRST, token)
check("C3 after answering the questions the resume is fixed", late.status_code == 409 and ranking()[cid]["years_experience"] == 4, late.text)
recruiter.post("/override", json={"candidate_id": fresh["candidate_id"], "recruiter_decision": True, "reason": "Strong library work"})
r = recruiter.post("/candidate/selection/toggle", json={"candidate_id": fresh["candidate_id"], "job_id": "job_001"})
late = apply(BETTER, fresh["application_token"])
check("C4 nor after a recruiter has selected them", r.status_code == 200 and late.status_code == 409, (r.text[:120], late.status_code))
turned = apply(FIRST).json()
r = recruiter.post("/override", json={"candidate_id": turned["candidate_id"], "recruiter_decision": False, "reason": "No SQL"})
late = apply(BETTER, turned["application_token"])
check("C4 nor after one has rejected them", r.status_code == 200 and late.status_code == 409, (r.text[:120], late.status_code))
check("C5 the log is intact", recruiter.get("/audit-ledger/verify").json()["intact"])

print("\n%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
