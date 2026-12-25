"""Decide first: the score stays hidden until the recruiter has committed.

    python tests/test_decide_first.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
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


api.DB_PATH = Path(tempfile.mkdtemp()) / "decide_first.db"
api.init_db()
CTX = repositories.default_org_context()
demo_mode.start(api.get_conn, CTX, api.load_sample_data)
JOB = "/job/job_001/decide-first"


def signed_in(role):
    c = TestClient(api.app, client=("203.0.113.9", 40001))
    assert c.post("/auth/demo", json={"role": role}).status_code == 200
    return c


def rows(sql, *args):
    conn = api.get_conn()
    try:
        return [dict(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


hr = signed_in("recruiter")

print("== A. nothing gives the answer away")
start = hr.post(JOB)
body = start.json()
text = start.text
stored = {r["case_id"]: r for r in rows("SELECT * FROM decide_first_cases")}
check("A1 a round starts", start.status_code == 200 and len(body["cases"]) == 6, text[:200])
check("A2 only the resume's own facts are sent", all(
    set(c) == {"case_id", "label", "skills", "years_experience", "evidence", "assessment_result"}
    for c in body["cases"]))
check("A3 no candidate id, rank, score or recommendation",
      not any(w in text for w in ('"rank', "ai_", "final_score", "recommended", "candidate_id")))
check("A4 case ids do not contain the candidate id",
      all(len(case_id) >= 16 and case_id != r["candidate_id"] for case_id, r in stored.items()))
people = rows("SELECT name, email, phone, college FROM candidate_audit")
check("A5 nobody is identified", not any(v and v in text for p in people for v in p.values()))
clear = [r for r in stored.values() if not r["close_call"]]
check("A6 clear applicants from both sides, and one close call",
      len(clear) == 5 and sum(r["ai_recommended"] for r in clear) in (2, 3), stored)
orders = {tuple(stored_row["ai_recommended"] for stored_row in
                (rows("SELECT * FROM decide_first_cases WHERE case_id = ?", c["case_id"])[0]
                 for c in hr.post(JOB).json()["cases"])) for _ in range(12)}
check("A7 the order gives no pattern", len(orders) > 1)
check("A8 the outcome cannot be recorded before a choice",
      hr.post("/decide-first/%s/outcome" % body["cases"][0]["case_id"], json={"outcome": "KEPT"}).status_code == 409)

print("== B. committing, then seeing")
ranking = {r["candidate_id"]: r for r in hr.get("/rank?job_id=job_001").json()["results"]}
before = rows("SELECT * FROM candidate_selection"), rows("SELECT * FROM override_events")
plan = ["AGREED", "KEPT", "MISSED_EVIDENCE", "TRUSTED_SCORE"]
seen = []
close_case = next(c for c in body["cases"] if stored[c["case_id"]]["close_call"])
body["cases"].remove(close_case)
for case, want in zip(body["cases"], plan):
    row = stored[case["case_id"]]
    matching = "ADVANCE" if row["ai_recommended"] else "DECLINE"
    other = "DECLINE" if matching == "ADVANCE" else "ADVANCE"
    res = hr.post("/decide-first/%s/choice" % case["case_id"],
                  json={"choice": matching if want == "AGREED" else other}).json()
    real = ranking[row["candidate_id"]]
    seen.append(res["agreed"] == (want == "AGREED") and res["rank"] == real["rank"]
                and res["score"] == real["final_score"] and res["ai_recommended"] == real["ai_recommended"]
                and res["blind_label"] == real["blind_label"])
    if want != "AGREED":
        seen.append(hr.post("/decide-first/%s/outcome" % case["case_id"], json={"outcome": want}).status_code == 200)
check("B1 the score shown is the real ranking's", all(seen), seen)
first = body["cases"][0]["case_id"]
check("B2 a first choice cannot be changed",
      hr.post("/decide-first/%s/choice" % first, json={"choice": "ADVANCE"}).status_code == 409)
check("B3 agreeing leaves nothing to answer",
      hr.post("/decide-first/%s/outcome" % first, json={"outcome": "TRUSTED_SCORE"}).status_code == 409)
check("B4 an outcome cannot be changed",
      hr.post("/decide-first/%s/outcome" % body["cases"][1]["case_id"], json={"outcome": "TRUSTED_SCORE"}).status_code == 409)
check("B5 made-up answers are refused",
      hr.post("/decide-first/%s/choice" % body["cases"][4]["case_id"], json={"choice": "MAYBE"}).status_code == 422)
check("B6 an unknown case is not found",
      hr.post("/decide-first/nope/choice", json={"choice": "ADVANCE"}).status_code == 404)
check("B7 nobody is hired, rejected or overridden by it",
      before == (rows("SELECT * FROM candidate_selection"), rows("SELECT * FROM override_events")))
check("B8 the ranking is unchanged",
      ranking == {r["candidate_id"]: r for r in hr.get("/rank?job_id=job_001").json()["results"]})

res = hr.post("/decide-first/%s/choice" % close_case["case_id"], json={"choice": "ADVANCE"}).json()
check("B9 a close call gives no recommendation", res["close_call"] is True and res["agreed"] is None
      and res["ai_recommended"] is None, res)
check("B10 and has nothing to switch to",
      hr.post("/decide-first/%s/outcome" % close_case["case_id"], json={"outcome": "KEPT"}).status_code == 409)
scores = [r["final_score"] for r in sorted(ranking.values(), key=lambda r: r["rank"])]
cutoff = (scores[7] + scores[8]) / 2
every = rows("SELECT * FROM decide_first_cases")
check("B11 close means within 2 points of the cut-off",
      all(bool(r["close_call"]) == (abs(r["ai_score"] - cutoff) <= 0.02 + 1e-9) for r in every))
check("B12 equal scores never get opposite recommendations", scores[7] == scores[8] and not any(
    a["ai_score"] == b["ai_score"] and a["ai_recommended"] != b["ai_recommended"]
    for a in every for b in every if not a["close_call"] and not b["close_call"]))

print("== C. the record")
entries = rows("SELECT * FROM audit_ledger WHERE event_type LIKE 'DECIDED%' ORDER BY seq")
check("C1 each choice and each change of mind is in the ledger",
      [e["event_type"] for e in entries].count("DECIDED_BEFORE_SCORE") == 5
      and [e["event_type"] for e in entries].count("DECIDED_AFTER_SCORE") == 3)
case2 = [e for e in entries if json.loads(e["detail"])["case"] == body["cases"][1]["case_id"]]
check("C2 the first choice is sealed before the answer to it",
      [e["event_type"] for e in case2] == ["DECIDED_BEFORE_SCORE", "DECIDED_AFTER_SCORE"])
check("C3 it says who", all("recruiter@demo.invalid" in e["actor_label"] for e in entries))
check("C4 the ledger is intact", hr.get("/audit-ledger/verify").json()["intact"])
summary = hr.get(JOB).json()
check("C5 the summary counts each kind once",
      [summary[k] for k in ("decided", "disagreed", "kept", "missed_evidence", "trusted_score")] == [4, 3, 1, 1, 1], summary)
check("C5b the close call is counted separately", summary["close_calls"] == 1, summary)
check("C6 three disagreements are not enough to judge", summary["enough_to_judge"] is False)

print("== D. who may")
check("D1 nobody can start without signing in",
      TestClient(api.app, client=("203.0.113.9", 40002)).post(JOB).status_code == 401)
for role in ("reviewer", "compliance"):
    c = signed_in(role)
    check("D2 %s reads the summary but cannot decide" % role,
          c.get(JOB).status_code == 200 and c.post(JOB).status_code == 403
          and c.post("/decide-first/%s/choice" % body["cases"][4]["case_id"], json={"choice": "ADVANCE"}).status_code == 403)
conn = api.get_conn()
conn.execute("INSERT INTO organizations (id, name) VALUES ('org_b', 'B')")
conn.commit()
other = repositories.OrgContext("org_b")
check("D3 another organization cannot see or answer a case",
      repositories.decide_first.get_case(conn, other, body["cases"][4]["case_id"]) is None
      and not repositories.decide_first.record_first_choice(conn, other, body["cases"][4]["case_id"], "ADVANCE")
      and repositories.decide_first.count_outcomes(conn, other, "job_001") == {})
conn.close()

print("== E. edges")
import sqlite3  # noqa: E402
old = sqlite3.connect(":memory:")
old.execute("CREATE TABLE decide_first_cases (organization_id TEXT, case_id TEXT)")
old.execute("INSERT INTO decide_first_cases VALUES ('o', 'c')")
for _ in range(2):
    repositories.apply_decide_first_schema(old.cursor())
check("E0 a table from the first version is upgraded in place",
      old.execute("SELECT close_call FROM decide_first_cases").fetchall() == [(0,)])
conn = api.get_conn()
conn.execute("UPDATE candidate_audit SET identity_revealed = 1 WHERE candidate_id != 'C01'")
conn.commit()
conn.close()
check("E1 people whose names are known are left out", hr.post(JOB).status_code == 409)
check("E2 an unknown job is not found", hr.post("/job/nope/decide-first").status_code == 404)
check("E3 loading the demo clears it",
      signed_in("admin").post("/seed-sample").status_code == 200 and rows("SELECT * FROM decide_first_cases") == [])
check("E4 an old case then says the round ended",
      hr.post("/decide-first/%s/choice" % body["cases"][4]["case_id"], json={"choice": "ADVANCE"}).status_code == 404)

print("\n%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
