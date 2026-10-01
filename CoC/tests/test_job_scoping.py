"""
Regression tests for job scoping (found in the project audit).

Previously every role ranked EVERY candidate in the database, and candidate
evidence views scored against one global job description regardless of the
role. A Backend Engineer applicant therefore appeared in the Machine Learning
Engineer ranking, scored against ML requirements.

Runs against a throwaway SQLite DB; never touches clearhire.db.

    python tests/test_job_scoping.py
"""

# Pre-auth authorization (Phase 3A.1): privileged operations -- identity reveal,
# protected-attribute reads and destructive demo operations -- are restricted to
# loopback callers by default, and Starlette's in-process test transport is not a
# loopback peer. This suite opts in explicitly rather than the product carrying a
# test bypass. tests/test_preauth_authorization.py covers the refusal behaviour.
import os as _os
_os.environ["GLASSBOX_PREAUTH_ACCESS"] = "open"
import sys, tempfile, pathlib

tmp = pathlib.Path(tempfile.mkdtemp()) / "scoping.db"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import api
from fastapi.testclient import TestClient

api.DB_PATH = tmp
api.init_db()
c = TestClient(api.app)

fails = []


def check(label, cond, detail=""):
    line = ("PASS  " if cond else "FAIL  ") + label + (("  -> " + str(detail)) if detail else "")
    print(line.encode("ascii", "backslashreplace").decode("ascii"))
    if not cond:
        fails.append(label)


c.post("/seed-sample")
backend = c.get("/job/job_001").json()
ml = c.get("/job/job_002").json()
check("precondition: two roles with different requirements",
      backend["required_skills"] != ml["required_skills"])

# --- ranking only includes the role's own applicants ----------------------
r1 = [x["candidate_id"] for x in c.get("/rank?job_id=job_001").json()["results"]]
r2 = [x["candidate_id"] for x in c.get("/rank?job_id=job_002").json()["results"]]
check("backend role ranks its 20 applicants", len(r1) == 20, len(r1))
check("ML role (no applicants) ranks nobody", r2 == [], r2)
check("job_code resolves the same as id", c.get("/rank/GH-2026-002").json()["results"] == [])
check("unscoped /rank still returns everyone", len(c.get("/rank").json()["results"]) == 20)

# Move one applicant to the ML role.
conn = api.get_conn()
conn.execute("UPDATE candidate_core SET job_id = 'job_002' WHERE id = 'C05'")
conn.commit()
conn.close()
r1 = [x["candidate_id"] for x in c.get("/rank?job_id=job_001").json()["results"]]
r2 = [x["candidate_id"] for x in c.get("/rank?job_id=job_002").json()["results"]]
check("moved applicant appears in their new role", r2 == ["C05"], r2)
check("moved applicant no longer appears in the old role", "C05" not in r1, len(r1))
# Some older rows store the job_code rather than the id; they must still match.
conn = api.get_conn()
conn.execute("UPDATE candidate_core SET job_id = 'GH-2026-002' WHERE id = 'C06'")
conn.commit()
conn.close()
r2 = sorted(x["candidate_id"] for x in c.get("/rank?job_id=job_002").json()["results"])
check("candidate stored with job_code is still matched", r2 == ["C05", "C06"], r2)

# --- evidence views use the candidate's own role requirements -------------
ev_backend = c.get("/candidate/C01/evidence").json()
ev_ml = c.get("/candidate/C05/evidence").json()
check("backend applicant's evidence uses backend requirements",
      [m["requirement"] for m in ev_backend["ai_evidence"]["semantic_matches"]] == backend["required_skills"])
check("ML applicant's evidence uses ML requirements",
      [m["requirement"] for m in ev_ml["ai_evidence"]["semantic_matches"]] == ml["required_skills"])

check("x-ray works for an applicant in the smaller role", c.get("/xray/C05").status_code == 200)
check("x-ray works for an applicant in the larger role", c.get("/xray/C01").status_code == 200)

# --- downstream views inherit the scoping ---------------------------------
hm = c.get("/job/job_002/semantic-heatmap").json()
check("heatmap for ML role shows only ML applicants",
      sorted(x["candidate_id"] for x in hm["candidates"]) == ["C05", "C06"],
      [x["candidate_id"] for x in hm["candidates"]])
check("heatmap columns are the ML requirements", hm["required_skills"] == ml["required_skills"])

c.post("/candidate/selection/toggle", json={"candidate_id": "C01", "job_id": "job_001"})
sel2 = c.get("/job/job_002/selections").json().get("selections", [])
check("selecting in one role doesn't leak into another", sel2 == [], sel2)

report = c.get("/job/job_002/audit-report/preview").json()
check("audit report for ML role covers only ML applicants",
      sorted(x["candidate_id"] for x in report["candidates"]) == ["C05", "C06"],
      [x["candidate_id"] for x in report["candidates"]])

cmp = c.get("/candidates/compare?candidate_a=C05&candidate_b=C06")
check("compare works within the ML role", cmp.status_code == 200, cmp.status_code)
check("compare diffs against ML requirements",
      [d["requirement"] for d in cmp.json()["diff"]["requirement_diffs"]] == ml["required_skills"])
check("compare across roles is rejected",
      c.get("/candidates/compare?candidate_a=C01&candidate_b=C05").status_code == 400)

TOTAL = 19
print("\n%d checks, %d failed" % (TOTAL, len(fails)))
if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL CHECKS PASSED")
