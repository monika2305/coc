"""An applicant hears the outcome from a person, and never an outdated one.

    python tests/test_applicant_outcome.py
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


api.DB_PATH = Path(tempfile.mkdtemp()) / "outcome.db"
api.init_db()
demo_mode.start(api.get_conn, repositories.default_org_context(), api.load_full_demo)
applicant, hr, reviewer = (TestClient(api.app, client=("203.0.113.%d" % n, 40000 + n)) for n in (5, 6, 7))
hr.post("/auth/demo", json={"role": "recruiter"})
reviewer.post("/auth/demo", json={"role": "reviewer"})
sent = applicant.post("/candidate/apply", data={"name": "Kim Lee", "email": "kim@example.com", "job_id": "job_001",
                                                "resume_text": "2 years of experience\n- Built Python tools"}).json()
cid, link = sent["candidate_id"], {"X-Application-Token": sent["application_token"]}
MESSAGE = "We need more SQL in production than your resume shows."


def seen():
    return applicant.get("/candidate/%s/explanation" % cid, headers=link).json()


def decide(advance, message=None, **extra):
    body = {"candidate_id": cid, "recruiter_decision": advance, "reason": "Checked by hand", **extra}
    if message is not None:
        body["applicant_message"] = message
    return hr.post("/override", json=body)


check("A1 nothing is said before a decision", seen()["outcome"] is None)
decide(False)
check("A2 nor when the recruiter wrote nothing", seen()["outcome"] is None)
check("A3 a word or two is not a message", decide(False, "no").status_code == 422)
decide(False, MESSAGE)
got = seen()["outcome"]
check("A4 they read the decision and the message", got and not got["advanced"] and got["message"] == MESSAGE, got)
check("A5 the recruiter's internal reason is not shown", "Checked by hand" not in str(seen()))
check("A6 only their own link opens it", applicant.get("/candidate/%s/explanation" % cid).status_code == 401)
check("A7 it is sealed in the log", hr.get("/audit-ledger/verify").json()["intact"]
      and "Outcome Shared" in hr.get("/audit-ledger?limit=3").text)

print("== B. a changed decision")
decide(True)
check("B1 the old message goes", seen()["outcome"] is None)
decide(True, "Your Python work stood out. We will call you.")
check("B2 a new one takes its place", seen()["outcome"]["advanced"] is True)
hr.post("/candidate/selection/update-status", json={"job_id": "job_001", "candidate_id": cid, "status": "REJECTED",
                                                    "final_decision": "Declined in Review"})
check("B3 it goes if they are rejected another way", seen()["outcome"] is None)

decide(True, "Good news, we would like to talk.")
hr.post("/candidate/selection/toggle", json={"candidate_id": cid, "job_id": "job_001"})
before = seen()["outcome"]
hr.post("/candidate/selection/toggle", json={"candidate_id": cid, "job_id": "job_001"})
check("B4 and if they are taken off the list", before and seen()["outcome"] is None, (before, seen()["outcome"]))

print("== C. a review is answered")
applicant.post("/candidate/%s/review-request" % cid, json={"reason": "My SQL work was missed"}, headers=link)
check("C1 no answer yet", seen()["review_answer"] is None and seen()["review_requested"])
reviewer.post("/candidate/%s/review-request/resolve" % cid, json={"outcome": "You are right, we found it on page two."})
check("C2 the applicant reads the answer", "page two" in (seen()["review_answer"] or "") and not seen()["review_requested"], seen()["review_answer"])

print("\n%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
