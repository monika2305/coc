"""The demo's second job has its own applicants, and approving a suggestion is recorded.

    python tests/test_demo_jobs_and_approvals.py
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for name in ("GLASSBOX_PREAUTH_ACCESS", "RENDER_EXTERNAL_HOSTNAME"):
    os.environ.pop(name, None)
os.environ["GLASSBOX_PUBLIC_DEMO"] = "on"
os.environ["GEMINI_API_KEY"] = ""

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


api.DB_PATH = Path(tempfile.mkdtemp()) / "jobs.db"
api.init_db()
demo_mode.start(api.get_conn, repositories.default_org_context(), api.load_full_demo)


def person(role):
    c = TestClient(api.app, client=("203.0.113.9", 40001))
    assert c.post("/auth/demo", json={"role": role}).status_code == 200
    return c


admin, recruiter, reviewer, compliance = map(person, ("admin", "recruiter", "reviewer", "compliance"))


def ranking(job):
    return recruiter.get("/rank", params={"job_id": job}).json()["results"]


print("== A. two jobs")
backend, ml = ranking("job_001"), ranking("job_002")
check("A1 20 and 12 applicants, none in both", len(backend) == 20 and len(ml) == 12
      and not {r["candidate_id"] for r in backend} & {r["candidate_id"] for r in ml}, (len(backend), len(ml)))
counts = {j["id"]: j["candidates_count"] for j in recruiter.get("/jobs").json()["jobs"]}
check("A2 the job cards agree", counts == {"job_001": 20, "job_002": 12}, counts)
print("      " + ", ".join("%s %.3f" % (r["candidate_id"], r["final_score"]) for r in ml))
check("A3 the ML scores are spread out", ml[0]["final_score"] > 0.9 and ml[-1]["final_score"] < 0.4
      and len({r["final_score"] for r in ml}) == 12)
check("A4 one resume claim does not match its test", [r["candidate_id"] for r in ml if not r["consistency"]["is_consistent"]] != [])
check("A5 everyone starts blind", not any(r["identity_revealed"] for r in ml) and "Ishaan" not in str(ml))
check("A6 decide first works for the ML job", len(recruiter.post("/job/job_002/decide-first").json()["cases"]) == 6)
check("A7 loading both twice gives the same people", admin.post("/seed-sample?both_jobs=true").json()["candidate_count"] == 32
      and len(ranking("job_002")) == 12)
full = admin.post("/ai/evaluate-system").json()
check("A8 the plain sample is still 20", admin.post("/seed-sample").json()["candidate_count"] == 20 and ranking("job_002") == [])
plain = admin.post("/ai/evaluate-system").json()
check("A9 ML applicants do not change the accuracy benchmark", full == plain, (full["ranking_metrics"], plain["ranking_metrics"]))
admin.post("/seed-sample?both_jobs=true")

print("== B. approving a suggestion")


def issue():
    return next(i for i in reviewer.post("/ai/learning-analysis").json()["recurring_issues"] if i["target"] == "Kubernetes")


def approve(who, feature="SKILL_MATCH", target="Kubernetes"):
    return who.post("/ai/improvements/approve", json={"feature": feature, "target": target})


check("B1 it starts unapproved", issue()["approval"] is None)
check("B2 a recruiter or compliance cannot approve", approve(recruiter).status_code == approve(compliance).status_code == 403)
check("B3 a suggestion nobody made cannot be approved", approve(reviewer, target="Everything").status_code == 404
      and approve(reviewer, target="Python").status_code == 404 and approve(reviewer, target="Gap Penalty").status_code == 404)
scores = [(r["candidate_id"], r["final_score"]) for r in ranking("job_001")]
r = approve(reviewer)
check("B4 a reviewer can", r.status_code == 200 and "reviewer" in r.json()["approval"]["by"], r.text)
check("B5 it is remembered", issue()["approval"] == r.json()["approval"], issue())
entry = admin.get("/audit-ledger").json()["entries"][0]
check("B6 the audit log says who, what and on how many reports", entry["event_type"] == "IMPROVEMENT_APPROVED"
      and entry["actor"] == r.json()["approval"]["by"] and entry["detail"]["reports"] == 2
      and entry["detail"]["improvement"] == issue()["improvement"], entry)
check("B7 approving twice is refused", approve(admin).status_code == 409)
check("B8 no score moves", scores == [(r["candidate_id"], r["final_score"]) for r in ranking("job_001")])
check("B9 the log is intact", admin.get("/audit-ledger/verify").json()["intact"])
admin.post("/seed-sample?both_jobs=true")
check("B10 fresh sample data starts unapproved again", issue()["approval"] is None)

print("\n%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
