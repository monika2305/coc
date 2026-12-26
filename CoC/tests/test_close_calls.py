"""What an override record says comes from the server, and close calls are never overrides.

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


def decide(r, advance, reason="A clear reason", **extra):
    return hr.post("/override", json={"candidate_id": r["candidate_id"], "recruiter_decision": advance,
                                      "reason": reason, **extra}).json()


def set_gap(candidate_id, months):
    conn = api.get_conn()
    conn.execute("UPDATE candidate_audit SET employment_gap_months = ? WHERE candidate_id = ?", (months, candidate_id))
    conn.commit()
    conn.close()


print("== B. recording")
near = [r for r in ranked if r["candidate_id"] in close]
sure = [r for r in ranked if r["candidate_id"] not in close and r["ai_recommended"]]
for r, advance, group in zip(sure, (False, False, True, True), ("has_gap", "has_gap", "no_gap", "no_gap")):
    set_gap(r["candidate_id"], 8 if group == "has_gap" else 0)
    res = decide(r, advance)
    check("B1 a clear score is judged as before", res["is_override"] is not advance and res["close_call"] is False, res)
baseline = hr.post("/override-audit", json={}).json(), hr.get("/override-audit/summary").json(), hr.get("/identity-audit").json()
eighth = next(r for r in near if r["rank"] == 8)
ninth = next(r for r in near if r["rank"] == 9)
results = [decide(eighth, False, ""), decide(ninth, False, "")]
check("B2 rejecting 8th and 9th is recorded the same way",
      all(r["close_call"] and not r["is_override"] and r["reason"] == api.NO_RECOMMENDATION for r in results), results)
check("B3 a stated reason is kept", decide(near[0], True, "Strong portfolio")["reason"] == "Strong portfolio")
line = hr.get("/candidate/%s/timeline" % eighth["candidate_id"]).text
check("B4 the timeline says so", "Too close to call" in line and "Override:" not in line and "Concurred" not in line)
check("B5 the browser cannot relabel a clear case",
      decide(sure[0], False, close_call=True)["close_call"] is False)
check("B6 an unknown candidate cannot be decided on",
      hr.post("/override", json={"candidate_id": "C999", "recruiter_decision": True}).status_code == 404
      and len(hr.get("/overrides").json()) == 8)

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

print("== E. the browser cannot write the facts")
first, last = ranked[0], ranked[-1]
set_gap(first["candidate_id"], 8)
decide(first, False, "No SQL in production", ai_rank=20, ai_recommended=False, proxy_group="no_gap",
       revealed_at_decision=True, job_id="job_002")
saved = hr.get("/overrides").json()[0]
check("E1 false values are ignored", (saved["ai_rank"], saved["ai_recommended"], saved["proxy_group"],
      saved["revealed_at_decision"], saved["job_id"]) == (1, 1, "has_gap", 0, "job_001"), saved)
count = len(hr.get("/overrides").json())
refused = [hr.post("/override", json={"candidate_id": first["candidate_id"], "recruiter_decision": False, "reason": text}).status_code
           for text in ("", "   ", "no", "          x")]
check("E2 going against the recommendation needs a written reason", refused == [422] * 4
      and len(hr.get("/overrides").json()) == count, refused)
conn = api.get_conn()
conn.execute("UPDATE candidate_audit SET identity_revealed = 1 WHERE candidate_id = ?", (last["candidate_id"],))
conn.commit()
conn.close()
decide(last, False, "Checked the mismatch", revealed_at_decision=False)
saved = hr.get("/overrides").json()[0]
check("E3 a real reveal is recorded even if the browser denies it", saved["revealed_at_decision"] == 1, saved)
check("E4 a reason given while agreeing is kept", saved["reason"] == "Checked the mismatch"
      and "Checked the mismatch" in hr.get("/candidate/%s/timeline" % last["candidate_id"]).text, saved)
conn = api.get_conn()
conn.execute("UPDATE candidate_core SET job_id = 'job_002' WHERE id = ?", (last["candidate_id"],))
conn.commit()
conn.close()
decide(last, True)
check("E5 it is filed under the job the candidate applied to", hr.get("/overrides").json()[0]["job_id"] == "job_002")

print("== F. one person, one observation")
hr.delete("/overrides")
conn = api.get_conn()
conn.execute("DELETE FROM override_events")
conn.execute("UPDATE candidate_core SET job_id = 'job_001'")
conn.commit()
conn.close()
for r, advance, months in zip(sure, (False, False, True, True), (8, 8, 0, 0)):
    set_gap(r["candidate_id"], months)
    decide(r, advance)


def figures():
    page = hr.get("/job/job_001/audit-report/preview").json()
    return (hr.post("/override-audit", json={}).json(), hr.get("/override-audit/summary").json()["group_rates"],
            {k: v for k, v in hr.get("/identity-audit").json().items() if k != "total_replaced_decisions"},
            page["bias_test"], page["summary"]["overrides_occurred"])


once = figures()
check("F1 the test runs", once[0]["p_value"] is not None and once[4] == 2, once[0])
for _ in range(5):
    decide(sure[0], False)
check("F2 repeating a decision changes no figure", figures() == once, figures())
check("F3 every decision is still kept", len(hr.get("/overrides").json()) == 9
      and hr.get("/identity-audit").json()["total_replaced_decisions"] == 5)
shown = next(c for c in hr.get("/job/job_001/audit-report/preview").json()["candidates"]
             if c["candidate_id"] == sure[0]["candidate_id"])["overrides"]
check("F4 the report marks the earlier ones", [o["replaced"] for o in shown] == [True] * 5 + [False], shown)
decide(sure[0], True)
now = hr.get("/identity-audit").json()
check("F5 changing your mind counts the new decision only",
      (now["total_agreements"], now["total_overrides"], now["total_decisions"]) == (3, 1, 4), now)
conn = api.get_conn()
conn.execute("INSERT INTO organizations (id, name) VALUES ('org_b', 'B')")
conn.execute("INSERT INTO override_events (organization_id, candidate_id, job_id, ai_rank, ai_recommended, "
             "recruiter_decision, proxy_group) VALUES ('org_b', ?, 'job_001', 1, 1, 0, 'x')", (sure[0]["candidate_id"],))
conn.commit()
conn.close()
check("F6 another organization's decision on the same id replaces nothing",
      hr.get("/identity-audit").json() == now)

print("== F. every way of deciding goes on the record")
weak, strong = next(r for r in reversed(ranked) if r["candidate_id"] != last["candidate_id"]), sure[1]
W, S = weak["candidate_id"], strong["candidate_id"]


def about(candidate_id):
    return [d for d in hr.get("/overrides").json() if d["candidate_id"] == candidate_id]


def toggle(candidate_id):
    return hr.post("/candidate/selection/toggle", json={"candidate_id": candidate_id, "job_id": "job_001"})


def set_status(candidate_id, status):
    return hr.post("/candidate/selection/update-status", json={"candidate_id": candidate_id, "job_id": "job_001", "status": status})


refused = toggle(W).status_code, set_status(W, "FINAL_INTERVIEW").status_code
chosen = [x["candidate_id"] for x in hr.get("/job/job_001/selections").json()["selections"]]
check("F1 quick select cannot skip the reason", refused == (422, 422) and not about(W) and W not in chosen, refused)
decide(weak, True, "Great portfolio call")
check("F2 with a reason it goes through, once", toggle(W).status_code == 200 and len(about(W)) == 1, about(W))
decide(strong, False, "No example of SQL")
before = len(about(S))
r = toggle(S)
check("F3 selecting someone you rejected keeps the rejection", r.status_code == 200 and len(about(S)) == before + 1
      and any(not d["recruiter_decision"] and d["reason"] == "No example of SQL" for d in about(S)), about(S))
check("F4 rejecting them later needs a reason too", set_status(S, "REJECTED").status_code == 422)
check("F5 moving them on adds nothing twice", set_status(S, "FINAL_INTERVIEW").status_code == 200 and len(about(S)) == before + 1)
check("F6 a made-up status is refused", set_status(S, "HIRED").status_code == 422)
check("F7 the log is intact", hr.get("/audit-ledger/verify").json()["intact"])

print("== G. undoing a decision")
COUNTS = ("total_decisions", "total_agreements", "total_overrides", "total_close_calls")


def counts():
    d = hr.get("/identity-audit").json()
    return [d[k] for k in COUNTS], d["total_withdrawn_decisions"], d["total_replaced_decisions"]


P = next(r for r in ranked[:8] if not about(r["candidate_id"]))["candidate_id"]
start = counts()
toggle(P)
during = counts()
toggle(P)
after = counts()
check("G1 selecting counts one decision", during[0][0] == start[0][0] + 1, (start, during))
check("G2 undoing it takes that decision out of every count", after[0] == start[0] and after[2] == start[2], (start, after))
check("G3 and says one was undone, so nothing is hidden", after[1] == start[1] + 1 and len(about(P)) == 1, after)
entry = next(c for c in hr.get("/job/job_001/audit-report/preview").json()["candidates"] if c["candidate_id"] == P)["overrides"]
check("G4 the report marks it undone, not replaced", [(o["withdrawn"], o["replaced"]) for o in entry] == [(True, False)], entry)
toggle(P)
check("G5 selecting again records a new decision", counts()[0][0] == start[0][0] + 1 and len(about(P)) == 2, counts())
conn = api.get_conn()
conn.execute("INSERT INTO override_events (organization_id, candidate_id, job_id, ai_rank, ai_recommended, "
             "recruiter_decision, proxy_group) VALUES ('org_b', ?, 'job_001', 1, 1, 1, 'x')", (P,))
conn.commit()
toggle(P)
left = conn.execute("SELECT withdrawn FROM override_events WHERE organization_id = 'org_b' AND candidate_id = ? "
                    "ORDER BY row_id DESC", (P,)).fetchone()["withdrawn"]
conn.close()
check("G6 another organization's decision is not undone", left == 0 and counts()[0] == start[0], left)
check("G7 the log is still intact", hr.get("/audit-ledger/verify").json()["intact"])

print("\n%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
