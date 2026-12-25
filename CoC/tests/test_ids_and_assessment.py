"""
Regression tests for the remaining audit fixes.

1. Candidate IDs never collide (they were "C" + row count + 1).
2. Bulk upload with clear_existing clears all candidate history.
3. Assessments are scored against the candidate's OWN role's questions
   (they were scored against the global job description's questions).
4. /rank never invents a job code for a job that doesn't exist.

Runs against a throwaway SQLite DB; never touches clearhire.db.

    python tests/test_ids_and_assessment.py
"""

# Pre-auth authorization (Phase 3A.1): privileged operations -- identity reveal,
# protected-attribute reads and destructive demo operations -- are restricted to
# loopback callers by default, and Starlette's in-process test transport is not a
# loopback peer. This suite opts in explicitly rather than the product carrying a
# test bypass. tests/test_preauth_authorization.py covers the refusal behaviour.
import os as _os
_os.environ["GLASSBOX_PREAUTH_ACCESS"] = "open"
import sys, json, tempfile, pathlib

tmp = pathlib.Path(tempfile.mkdtemp()) / "ids.db"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import api
from fastapi.testclient import TestClient

api.DB_PATH = tmp
api.init_db()
c = TestClient(api.app, raise_server_exceptions=False)

fails = []


def check(label, cond, detail=""):
    line = ("PASS  " if cond else "FAIL  ") + label + (("  -> " + str(detail)) if detail else "")
    print(line.encode("ascii", "backslashreplace").decode("ascii"))
    if not cond:
        fails.append(label)


def ids():
    conn = api.get_conn()
    rows = [r["id"] for r in conn.execute("SELECT id FROM candidate_core").fetchall()]
    conn.close()
    return rows


def row(cid):
    conn = api.get_conn()
    r = conn.execute("SELECT * FROM candidate_core WHERE id = ?", (cid,)).fetchone()
    conn.close()
    return r


RESUME = ("Senior engineer with 6 years of experience building Python FastAPI services, "
          "PostgreSQL data models and React dashboards deployed on AWS.")

c.post("/seed-sample")  # C01..C20

# --- 1. ID collisions -----------------------------------------------------
# An explicitly numbered import leaves a gap: count is 21 but C25 exists.
r = c.post("/candidates/bulk", data={"candidates_json": json.dumps([
    {"id": "C25", "name": "Explicit Import", "skills": ["Python"], "years_experience": 3}
])})
check("explicit-ID import accepted", r.status_code == 200, r.status_code)
check("row count is 21 while highest ID is C25", len(ids()) == 21 and "C25" in ids(), len(ids()))

# Old logic would generate C22..C25; the 4th apply would hit C25.
created = []
for i in range(5):
    r = c.post("/candidate/apply", data={"name": f"Applicant {i}", "email": f"a{i}@x.com",
                                         "job_id": "job_001", "resume_text": RESUME})
    check(f"apply #{i + 1} succeeds (no primary-key crash)", r.status_code == 200, r.status_code)
    if r.status_code == 200:
        created.append(r.json()["candidate_id"])
check("generated IDs are unique", len(created) == len(set(created)), created)
check("no generated ID reuses the explicit C25", "C25" not in created, created)
check("explicit C25 candidate is untouched", json.loads(row("C25")["skills"]) == ["Python"])

# Bulk FILE upload must never overwrite an existing candidate.
before = row("C25")["skills"]
r = c.post("/candidates/bulk", files=[("files", ("resume.txt", RESUME.encode(), "text/plain"))])
check("bulk file upload succeeds", r.status_code == 200, r.status_code)
check("bulk file upload did not overwrite C25", row("C25")["skills"] == before)
check("all IDs still unique", len(ids()) == len(set(ids())))

# JSON items without an id also get fresh, non-colliding IDs.
n_before = len(ids())
r = c.post("/candidates/bulk", data={"candidates_json": json.dumps([
    {"name": "No Id One", "skills": ["SQL"], "years_experience": 2},
    {"name": "No Id Two", "skills": ["React"], "years_experience": 2},
])})
check("bulk JSON without ids succeeds", r.status_code == 200, r.status_code)
check("bulk JSON without ids adds two new candidates", len(ids()) == n_before + 2, (n_before, len(ids())))

# --- 2. bulk clear_existing clears candidate history ------------------------
rid = c.post("/verification/request", json={"candidate_id": "C01", "job_id": "job_001"}).json().get("verification_id")
c.post(f"/verification/{rid}/consent", json={"consent": True})
c.post("/candidate/selection/toggle", json={"candidate_id": "C01", "job_id": "job_001"})
r = c.post("/candidates/bulk", data={"clear_existing": "true"},
           files=[("files", ("fresh.txt", RESUME.encode(), "text/plain"))])
check("bulk clear_existing succeeds", r.status_code == 200, r.status_code)
conn = api.get_conn()
leftover = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("verification_requests", "verification_audit_events", "candidate_selection")}
conn.close()
check("clear_existing removes verification + selection history", all(v == 0 for v in leftover.values()), leftover)
check("fresh candidate restarts at C01", ids() == ["C01"], ids())
v = c.get("/verification/C01?job_id=job_001").json()
check("new C01 has no inherited verification", v.get("status") == "Not Requested", v.get("status"))

# --- 3. assessment scored against the candidate's own role ------------------
c.post("/seed-sample")
backend = c.get("/job/job_001").json()
ml = c.get("/job/job_002").json()
check("precondition: roles have different skills", backend["required_skills"] != ml["required_skills"])

r = c.post("/candidate/apply", data={"name": "ML Applicant", "email": "ml@x.com",
                                     "job_id": "job_002", "resume_text": RESUME})
ml_cid = r.json()["candidate_id"]
# The key used to be read from this public response, which was itself the bug:
# candidates received the answers. The key now comes from the server's own bank.
shown = c.get("/job/job_002/assessment").json()["questions"]
check("candidates are not sent the answers",
      all(set(q) == {"question_id", "skill", "title", "question", "options"} for q in shown), shown[0].keys())
ml_questions = api.generate_assessment_for_jd(ml["required_skills"])
check("the options shown are the options scored",
      [q["options"] for q in shown] == [q["options"] for q in ml_questions])
perfect = {q["question_id"]: q["correct_index"] for q in ml_questions}
r = c.post("/candidate/assessment/submit", json={"candidate_id": ml_cid, "answers": perfect})
check("ML applicant submission accepted", r.status_code == 200, r.status_code)
score = row(ml_cid)["assessment_score"]
check("all-correct answers to the ML questions score 100%", abs(score - 1.0) < 1e-9, score)

wrong = {q["question_id"]: (q["correct_index"] + 1) % len(q["options"]) for q in ml_questions}
r = c.post("/candidate/assessment/submit", json={"candidate_id": ml_cid, "answers": wrong})
check("a second attempt is refused and changes nothing",
      r.status_code == 409 and row(ml_cid)["assessment_score"] == 1.0, r.status_code)
# One attempt each, so the all-wrong case needs its own applicant.
other = c.post("/candidate/apply", data={"name": "Second Applicant", "email": "m2@x.com",
                                         "job_id": "job_002", "resume_text": RESUME}).json()["candidate_id"]
c.post("/candidate/assessment/submit", json={"candidate_id": other, "answers": wrong})
check("all-wrong answers to the ML questions score 0%", row(other)["assessment_score"] == 0.0,
      row(other)["assessment_score"])
every = api.generate_assessment_for_jd(["Python", "React", "SQL", "FastAPI", "Machine Learning",
                                        "System Design", "Cloud/AWS", "Communication"])
always_first = sum(q["correct_index"] == 0 for q in every) / len(every)
check("always picking the first option no longer scores well", always_first <= 0.5, always_first)

served = c.get(f"/candidate/assessment?candidate_id={ml_cid}").json()
check("candidate assessment endpoint serves the ML role's questions",
      [q["question_id"] for q in served["questions"]] == [q["question_id"] for q in ml_questions])
check("candidate assessment endpoint names the ML role", served["role_title"] == ml["title"], served["role_title"])
check("candidate status shows the ML role", c.get(f"/candidate/status/{ml_cid}").json()["role_title"] == ml["title"])

# Backend applicants are still scored against backend questions.
be_questions = api.generate_assessment_for_jd(backend["required_skills"])
c.post("/candidate/assessment/submit", json={"candidate_id": "C01",
                                             "answers": {q["question_id"]: q["correct_index"] for q in be_questions}})
check("backend applicant scored against backend questions", abs(row("C01")["assessment_score"] - 1.0) < 1e-9,
      row("C01")["assessment_score"])

# --- 4. no invented job codes ------------------------------------------------
check("known job reports its real code", c.get("/rank?job_id=job_002").json()["job_code"] == "GH-2026-002")
check("unknown job reports no code", c.get("/rank?job_id=does-not-exist").json()["job_code"] is None,
      c.get("/rank?job_id=does-not-exist").json()["job_code"])

TOTAL = 31
print("\n%d checks, %d failed" % (TOTAL, len(fails)))
if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL CHECKS PASSED")
