"""A missing value is reported as missing. Nothing stands in for it.

Run: python tests/test_no_invented_numbers.py
"""
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
_tmp = tempfile.mkdtemp(prefix="glassbox_real_")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_tmp, "t.db").replace("\\", "/")
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["GEMINI_API_KEY"] = ""

from fastapi.testclient import TestClient  # noqa: E402
import api  # noqa: E402
from ai import llm_service  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  -> %s" % (detail,)))


assert Path(api.DB_PATH).parent == Path(_tmp), api.DB_PATH  # never the real database
hr = TestClient(api.app, client=("127.0.0.1", 50000))
hr.post("/seed-sample")


def learning():
    return hr.post("/ai/learning-analysis").json()


def run_sql(sql, args=()):
    conn = api.get_conn()
    conn.execute(sql, args)
    conn.commit()
    conn.close()


print("== A. AI quality")
run_sql("DELETE FROM ai_feedback")
empty = learning()
check("A1 no ratings means no accuracy", empty["accuracy_by_feature"] == {} and empty["ratings_by_feature"] == {}, empty)
check("A2 no reports means no issues", empty["recurring_issues"] == [] and empty["recommended_improvements"] == [], empty)
check("A3 nothing is credited to Gemini when it did not answer", empty["gemini_summary"] is None, empty["gemini_summary"])


def rate(kind, comment=""):
    return hr.post("/ai/feedback", json={"candidate_id": "C01", "ai_feature": "SKILL_MATCH", "target": "Python",
                                         "feedback_type": kind, "comment": comment})


rate("INCORRECT")
check("A4 one wrong out of one is 0%, not 60%", learning()["accuracy_by_feature"] == {"SKILL_MATCH": 0.0}, learning())
for _ in range(3):
    rate("CORRECT")
got = learning()
check("A5 three right out of four", got["ratings_by_feature"] == {"SKILL_MATCH": {"correct": 3, "total": 4}}
      and got["accuracy_by_feature"] == {"SKILL_MATCH": 0.75}, got)
rate("INCORRECT", "Rank them lower because of the employment gap")
now = learning()
check("A6 quarantined feedback does not count", len(now["quarantined_proxy_biases"]) == 1
      and now["ratings_by_feature"] == got["ratings_by_feature"], now)
run_sql("INSERT INTO ai_feedback (organization_id, feedback_type, ai_feature, target, status) "
        "VALUES ('org_default', 'evidence_conflict', 'SKILL_MATCH', 'Python', 'APPROVED')")
check("A7 a record that is not a rating does not count", learning()["ratings_by_feature"] == got["ratings_by_feature"])
sent = llm_service.is_gemini_configured, llm_service.get_gemini_model


def broken(**_):
    raise RuntimeError("down")


llm_service.is_gemini_configured, llm_service.get_gemini_model = (lambda: True), broken
check("A8 nor when Gemini fails", learning()["gemini_summary"] is None)
llm_service.is_gemini_configured, llm_service.get_gemini_model = sent

print("== B. selected candidates")
ranked = {r["candidate_id"]: r for r in hr.get("/rank", params={"job_id": "job_001"}).json()["results"]}
low = min(ranked.values(), key=lambda r: r["final_score"])
for cid in (low["candidate_id"], "C01"):
    hr.post("/override", json={"candidate_id": cid, "recruiter_decision": True, "reason": "Worth a conversation"})
    hr.post("/candidate/selection/toggle", json={"candidate_id": cid, "job_id": "job_001"})


def chosen():
    return {s["candidate_id"]: s for s in hr.get("/job/job_001/selections").json()["selections"]}


FIELDS = ("rank", "final_score", "skill_score", "assessment_score", "exp_score", "match_tier", "consistency")
card = chosen()[low["candidate_id"]]
check("B1 the card says what the ranking says", all(card[f] == low[f] for f in FIELDS),
      {f: (card[f], low[f]) for f in FIELDS})
run_sql("UPDATE candidate_core SET job_id = 'job_002' WHERE id = 'C01'")
card = chosen()["C01"]
check("B2 someone not in the ranking has no score, rank or badge", all(card[f] is None for f in FIELDS),
      {f: card[f] for f in FIELDS})

print("== C. job counts and descriptions")
run_sql("UPDATE candidate_core SET job_id = 'job_001'")
job = next(j for j in hr.get("/jobs").json()["jobs"] if j["id"] == "job_002")
check("C1 a job with no applicants reports 0", job["candidates_count"] == 0 and job["screened_count"] == 0, job)
jd = hr.post("/ai/analyze-jd", json={"title": "Florist", "jd_text": "Arrange flowers and greet customers."}).json()
check("C2 no skills are invented for a description without any", jd["required_skills"] == [] and jd["preferred_skills"] == []
      and jd["responsibilities"] == [] and jd["min_experience"] == 0, jd)
jd = hr.post("/ai/analyze-jd", json={"title": "Dev", "jd_text": "Needs Python and SQL. 2 years."}).json()
check("C3 real ones are still found", set(jd["required_skills"]) == {"Python", "SQL"} and jd["min_experience"] == 2, jd)

print("== D. bulk import")
hr.post("/candidates/bulk", data={"candidates_json": json.dumps([{"id": "C90", "name": "Only a name"}])})
conn = api.get_conn()
row = conn.execute("SELECT c.skills, c.years_experience, a.college_tier FROM candidate_core c JOIN candidate_audit a "
                   "ON a.candidate_id = c.id WHERE c.id = 'C90'").fetchone()
conn.close()
check("D1 a candidate sent without details gets none", tuple(row) == ("[]", 0.0, "unknown"), tuple(row))

print("== E. the screens")
found = []
for path in (ROOT / "frontend" / "src").rglob("*.jsx"):
    if "landing" in path.parts:
        continue  # the landing page's games use invented people, and say so
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if re.search(r"(\|\||\?\?)\s*(0?\.\d*[1-9]|[1-9]\d*(\.\d+)?)\b", line) and "order[" not in line:
            found.append("%s:%d" % (path.name, n))
check("E1 no screen falls back to a made-up number", not found, found)

print("\n%d checks, %d failed" % (passed + failed, failed))
sys.exit(1 if failed else 0)
