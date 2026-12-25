"""Decisions on scores near the cut-off are recorded but never counted as overrides.

    python tests/test_close_calls.py
"""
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


api.DB_PATH = Path(tempfile.mkdtemp()) / "close.db"
api.init_db()
CTX = repositories.default_org_context()
demo_mode.start(api.get_conn, CTX, api.load_sample_data)
hr = TestClient(api.app, client=("203.0.113.9", 40001))
hr.post("/auth/demo", json={"role": "recruiter"})

print("== A. the rule")
ranked = hr.get("/rank?job_id=job_001").json()["results"]
close = api.close_call_ids(ranked)
by_score = {}
for r in ranked:
    by_score.setdefault(r["final_score"], set()).add(r["candidate_id"] in close)
check("A1 equal scores are always treated alike", all(len(v) == 1 for v in by_score.values()), by_score)
check("A2 candidates 8 and 9 are close, the best and worst are not",
      {ranked[7]["candidate_id"], ranked[8]["candidate_id"]} <= close
      and not {ranked[0]["candidate_id"], ranked[-1]["candidate_id"]} & close)
check("A3 no cut-off, no close calls", api.close_call_ids(ranked[:8]) == set() == api.close_call_ids([]))
edge = [{"candidate_id": str(i), "final_score": v} for i, v in
        enumerate([.9, .9, .9, .9, .9, .9, .72, .70, .70, .68, .67])]
check("A4 exactly 2 points away counts as close, 3 does not",
      api.close_call_ids(edge) == {"6", "7", "8", "9"}, api.close_call_ids(edge))


def decide(r, advance, group, reason="A reason"):
    return hr.post("/override", json={
        "candidate_id": r["candidate_id"], "ai_rank": r["rank"], "ai_recommended": r["ai_recommended"],
        "recruiter_decision": advance, "proxy_group": group, "reason": reason}).json()


print("== B. recording")
near = [r for r in ranked if r["candidate_id"] in close]
sure = [r for r in ranked if r["candidate_id"] not in close and r["ai_recommended"]]
for r, advance, group in zip(sure, (False, False, True, True), ("has_gap", "has_gap", "no_gap", "no_gap")):
    res = decide(r, advance, group)
    check("B1 a clear score is judged as before", res["is_override"] is not advance and res["close_call"] is False, res)
baseline = hr.post("/override-audit", json={}).json(), hr.get("/override-audit/summary").json(), hr.get("/identity-audit").json()
eighth = next(r for r in near if r["rank"] == 8)
ninth = next(r for r in near if r["rank"] == 9)
results = [decide(eighth, False, "has_gap", ""), decide(ninth, False, "no_gap", "")]
check("B2 rejecting 8th and 9th is recorded the same way",
      all(r["close_call"] and not r["is_override"] and r["reason"] == api.NO_RECOMMENDATION for r in results), results)
check("B3 a stated reason is kept", decide(near[0], True, "has_gap", "Strong portfolio")["reason"] == "Strong portfolio")
line = hr.get("/candidate/%s/timeline" % eighth["candidate_id"]).text
check("B4 the timeline says so", "Too close to call" in line and "Override:" not in line and "Concurred" not in line)
check("B5 the browser cannot relabel a clear case",
      hr.post("/override", json={"candidate_id": sure[0]["candidate_id"], "ai_rank": 1, "ai_recommended": True,
                                 "recruiter_decision": False, "close_call": True, "reason": "x"}).json()["close_call"] is False)
check("B6 an unknown candidate is not a close call", api.is_close_call("C999") is False)

print("== C. the auditor")
conn = api.get_conn()
conn.execute("DELETE FROM override_events WHERE row_id = (SELECT MAX(row_id) FROM override_events)")
conn.commit()
conn.close()
audit, summary, identity = hr.post("/override-audit", json={}).json(), hr.get("/override-audit/summary").json(), hr.get("/identity-audit").json()
check("C1 the test ran", audit["p_value"] is not None, audit)
check("C2 close calls do not change its result", audit == baseline[0], audit)
check("C3 nor any group's rate", summary["group_rates"] == baseline[1]["group_rates"]
      and summary["pairwise_results"] == baseline[1]["pairwise_results"])
check("C4 nor agreements and overrides", all(
    identity[k] == baseline[2][k] for k in ("total_agreements", "total_overrides", "total_overrides_away")))
check("C5 they are counted on their own", identity["total_close_calls"] == 3
      and identity["total_decisions"] == identity["total_agreements"] + identity["total_overrides"] + 3, identity)
page = hr.get("/job/job_001/audit-report/preview")
check("C6 the audit report counts them apart", '"close_calls":3' in page.text.replace(" ", ""), page.text[:300])
check("C7 every decision is still listed", len(hr.get("/overrides").json()) == 7)

print("== D. older databases")
conn = api.get_conn()
conn.execute("ALTER TABLE override_events DROP COLUMN close_call")
conn.commit()
conn.close()
api.init_db()
api.init_db()
check("D1 upgraded in place, earlier decisions still counted",
      len(hr.get("/overrides").json()) == 7 and hr.get("/identity-audit").json()["total_close_calls"] == 0)

print("\n%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
