"""
Tests for GET /candidates/compare (Close-Match Evidence Diff).

Covers reuse of get_candidate_ai_evidence() for both sides, the per-requirement
state diff, the decision-logic component deltas and score-driver attribution,
validation (404 / same-candidate / cross-job), and that non-close-matched pairs
are still comparable rather than blocked.

Runs against a throwaway SQLite DB; never touches clearhire.db.

    python tests/test_candidate_compare.py
"""

# Pre-auth authorization (Phase 3A.1): privileged operations -- identity reveal,
# protected-attribute reads and destructive demo operations -- are restricted to
# loopback callers by default, and Starlette's in-process test transport is not a
# loopback peer. This suite opts in explicitly rather than the product carrying a
# test bypass. tests/test_preauth_authorization.py covers the refusal behaviour.
import os as _os
_os.environ["GLASSBOX_PREAUTH_ACCESS"] = "open"
import os, sys, json, tempfile, pathlib

tmp = pathlib.Path(tempfile.mkdtemp()) / "compare.db"
# tests/ lives one level below the app root, where api.py is.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import api
import engine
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


VALID_STATES = {"MATCHED", "PARTIAL", "UNCLEAR", "MISSING"}

# --- validation before any data ------------------------------------------
r = c.get("/candidates/compare?candidate_a=C01&candidate_b=C02")
check("missing candidates -> 404", r.status_code == 404, r.status_code)
check("404 names the missing ids", "C01" in r.json().get("detail", ""), r.json().get("detail"))

c.post("/seed-sample")
ranked = c.get("/rank/job_001").json()["results"]
ids = [x["candidate_id"] for x in ranked]
check("seeded candidates available", len(ids) >= 4, len(ids))

r = c.get(f"/candidates/compare?candidate_a={ids[0]}&candidate_b={ids[0]}")
check("same candidate twice -> 400", r.status_code == 400, r.status_code)
check("same-candidate message is clear",
      "two different" in r.json().get("detail", "").lower(), r.json().get("detail"))

r = c.get(f"/candidates/compare?candidate_a={ids[0]}&candidate_b=NOPE")
check("one unknown id -> 404", r.status_code == 404, r.status_code)
check("404 names only the unknown one",
      "NOPE" in r.json()["detail"] and ids[0] not in r.json()["detail"], r.json()["detail"])

# --- happy path -----------------------------------------------------------
a, b = ids[0], ids[1]
r = c.get(f"/candidates/compare?candidate_a={a}&candidate_b={b}")
check("valid pair -> 200", r.status_code == 200, r.status_code)
body = r.json()

check("returns both candidate payloads", "candidate_a" in body and "candidate_b" in body)
check("candidate_a is the requested id", body["candidate_a"]["candidate_id"] == a)
check("candidate_b is the requested id", body["candidate_b"]["candidate_id"] == b)
check("payloads carry blind_label", bool(body["candidate_a"]["blind_label"]))
check("payloads carry ai_evidence", "ai_evidence" in body["candidate_a"])
check("payloads carry decision_logic", "decision_logic" in body["candidate_a"])
check("reports job_id", body.get("job_id") is not None, body.get("job_id"))
check("reports is_close_match as a bool", isinstance(body.get("is_close_match"), bool))

# --- reuse: payloads identical to the single-candidate endpoint -----------
solo_a = c.get(f"/candidate/{a}/evidence").json()
solo_b = c.get(f"/candidate/{b}/evidence").json()
check("candidate_a payload identical to /candidate/{id}/evidence",
      body["candidate_a"] == solo_a,
      [k for k in set(solo_a) | set(body["candidate_a"])
       if solo_a.get(k) != body["candidate_a"].get(k)])
check("candidate_b payload identical to /candidate/{id}/evidence",
      body["candidate_b"] == solo_b,
      [k for k in set(solo_b) | set(body["candidate_b"])
       if solo_b.get(k) != body["candidate_b"].get(k)])

# Confirm it literally calls that function rather than reimplementing it.
calls = {"n": 0}
_real = api.get_candidate_ai_evidence


def spy(cid):
    calls["n"] += 1
    return _real(cid)


api.get_candidate_ai_evidence = spy
c.get(f"/candidates/compare?candidate_a={a}&candidate_b={b}")
api.get_candidate_ai_evidence = _real
check("get_candidate_ai_evidence called exactly twice", calls["n"] == 2, calls["n"])

# --- per-requirement diff -------------------------------------------------
diffs = body["diff"]["requirement_diffs"]
reqs_a = [m["requirement"] for m in solo_a["ai_evidence"]["semantic_matches"]]
check("one diff row per requirement", len(diffs) == len(reqs_a), (len(diffs), len(reqs_a)))
check("requirement order follows candidate A", [d["requirement"] for d in diffs] == reqs_a)
check("every row has both sides", all("candidate_a" in d and "candidate_b" in d for d in diffs))
check("states are valid on both sides",
      all(d["candidate_a"]["state"] in VALID_STATES and d["candidate_b"]["state"] in VALID_STATES
          for d in diffs),
      sorted({d["candidate_a"]["state"] for d in diffs}))
check("states_differ is a bool everywhere", all(isinstance(d["states_differ"], bool) for d in diffs))

# states_differ must actually reflect the two states.
ok = all((d["candidate_a"]["state"] != d["candidate_b"]["state"]) == d["states_differ"] for d in diffs)
check("states_differ matches the two states", ok)

# confidence_delta must equal a - b.
ok = all(
    abs(d["confidence_delta"] - round(d["candidate_a"]["confidence"] - d["candidate_b"]["confidence"], 3)) < 1e-6
    for d in diffs
)
check("confidence_delta equals a minus b", ok)

# stronger must agree with the confidences.
def expected_stronger(d):
    ca, cb = d["candidate_a"]["confidence"], d["candidate_b"]["confidence"]
    return "a" if ca > cb else "b" if cb > ca else "tie"


check("stronger side matches confidences", all(d["stronger"] == expected_stronger(d) for d in diffs))

check("differing_requirements matches the rows",
      sorted(body["diff"]["differing_requirements"]) ==
      sorted(d["requirement"] for d in diffs if d["states_differ"]))
check("requirements_differing count matches",
      body["diff"]["requirements_differing"] == sum(1 for d in diffs if d["states_differ"]))
check("requirements_compared count matches", body["diff"]["requirements_compared"] == len(diffs))

# Evidence text and reason are carried through from the source payloads.
src = {m["requirement"]: m for m in solo_a["ai_evidence"]["semantic_matches"]}
ok = all(d["candidate_a"]["reason"] == (src[d["requirement"]].get("reason") or "") for d in diffs)
check("reason text carried verbatim from the evidence payload", ok)

# --- decision-logic diff --------------------------------------------------
dl = body["diff"]["decision_logic_diff"]
comps = dl["components"]
check("three score components compared", len(comps) == 3, [x["component"] for x in comps])
check("component names match decision_logic",
      {x["component"] for x in comps} ==
      {"skill_evidence_match", "technical_assessment_score", "experience_match_score"},
      {x["component"] for x in comps})

src_a = solo_a["decision_logic"]["components"]
src_b = solo_b["decision_logic"]["components"]
ok = all(
    abs(x["candidate_a"] - round(float(src_a[x["component"]]), 3)) < 1e-6 and
    abs(x["candidate_b"] - round(float(src_b[x["component"]]), 3)) < 1e-6
    for x in comps
)
check("component values taken from the evidence payloads unchanged", ok)
ok = all(abs(x["delta"] - round(x["candidate_a"] - x["candidate_b"], 3)) < 1e-6 for x in comps)
check("component delta equals a minus b", ok)
ok = all(abs(x["weighted_delta"] - round(x["delta"] * x["weight"], 4)) < 1e-6 for x in comps)
check("weighted_delta equals delta times weight", ok)

w = solo_a["decision_logic"]["weights"]
check("weights match the evidence payload's weights",
      {x["component"]: x["weight"] for x in comps} == {
          "skill_evidence_match": w["resume_skill_evidence"],
          "technical_assessment_score": w["technical_assessment"],
          "experience_match_score": w["relevant_experience"],
      })

fs = dl["final_score"]
check("final scores taken from the payloads",
      abs(fs["candidate_a"] - round(float(src_a["final_score"]), 3)) < 1e-6 and
      abs(fs["candidate_b"] - round(float(src_b["final_score"]), 3)) < 1e-6)
check("final_score delta equals a minus b",
      abs(fs["delta"] - round(fs["candidate_a"] - fs["candidate_b"], 3)) < 1e-6)

driver = dl["score_driver"]
if driver:
    biggest = max(comps, key=lambda x: abs(x["weighted_delta"]))
    check("score_driver is the largest weighted delta",
          driver["component"] == biggest["component"],
          (driver["component"], biggest["component"]))
    check("score_driver favours the right side",
          driver["favors"] == ("a" if driver["weighted_delta"] > 0 else "b"))
else:
    check("score_driver absent only when components are identical",
          all(x["weighted_delta"] == 0 for x in comps), [x["weighted_delta"] for x in comps])

# --- identical candidates: deltas should be zero, no driver ---------------
conn = api.get_conn()
row = conn.execute("SELECT * FROM candidate_core WHERE id = ?", (a,)).fetchone()
conn.execute(
    "INSERT OR REPLACE INTO candidate_core (id, job_id, skills, years_experience, evidence_snippets, "
    "assessment_score, assessment_skill_evidence, raw_resume_text) VALUES (?,?,?,?,?,?,?,?)",
    ("CTWIN", row["job_id"], row["skills"], row["years_experience"], row["evidence_snippets"],
     row["assessment_score"], row["assessment_skill_evidence"], row["raw_resume_text"])
)
conn.commit()
conn.close()

twin = c.get(f"/candidates/compare?candidate_a={a}&candidate_b=CTWIN").json()
check("identical candidates -> no differing requirements",
      twin["diff"]["requirements_differing"] == 0, twin["diff"]["differing_requirements"])
check("identical candidates -> zero final-score delta",
      twin["diff"]["decision_logic_diff"]["final_score"]["delta"] == 0.0,
      twin["diff"]["decision_logic_diff"]["final_score"])
check("identical candidates -> no score driver",
      twin["diff"]["decision_logic_diff"]["score_driver"] is None,
      twin["diff"]["decision_logic_diff"]["score_driver"])
check("identical candidates -> every stronger is 'tie'",
      all(d["stronger"] == "tie" for d in twin["diff"]["requirement_diffs"]))

# --- cross-job pairs are rejected ----------------------------------------
conn = api.get_conn()
conn.execute("UPDATE candidate_core SET job_id = 'job_999' WHERE id = ?", ("CTWIN",))
conn.commit()
conn.close()
r = c.get(f"/candidates/compare?candidate_a={a}&candidate_b=CTWIN")
check("cross-job pair -> 400", r.status_code == 400, r.status_code)
check("cross-job message names both jobs",
      "job_999" in r.json()["detail"], r.json()["detail"])

# --- non-close-matched pairs are still comparable -------------------------
far_a, far_b = ids[0], ids[-1]
r = c.get(f"/candidates/compare?candidate_a={far_a}&candidate_b={far_b}")
check("distant pair still comparable (not blocked)", r.status_code == 200, r.status_code)
check("distant pair reports is_close_match False",
      r.json()["is_close_match"] is False, r.json()["is_close_match"])
check("distant pair still produces a full diff",
      len(r.json()["diff"]["requirement_diffs"]) == len(reqs_a))

# --- engine untouched -----------------------------------------------------
eng = (pathlib.Path(__file__).resolve().parent.parent / "engine.py").read_text(encoding="utf-8")
check("engine.py has no compare code", "compare_candidates" not in eng)
nlp = (pathlib.Path(__file__).resolve().parent.parent / "nlp_matcher.py").read_text(encoding="utf-8")
check("nlp_matcher.py has no compare code", "compare_candidates" not in nlp)

# ---------------------------------------------------------------------------
# A genuinely DIFFERENT pair: exercises the highlighted-row path, a real
# score_driver, and non-zero deltas. The top seeded pair happens to score
# identically, so without this the interesting branch never runs.
# ---------------------------------------------------------------------------
strong, weak = ids[0], ids[-1]
d = c.get(f"/candidates/compare?candidate_a={strong}&candidate_b={weak}").json()
dd = d["diff"]

check("different pair -> some requirements differ", dd["requirements_differing"] > 0,
      dd["differing_requirements"])
check("different pair -> differing rows are flagged states_differ",
      all(x["states_differ"] for x in dd["requirement_diffs"]
          if x["requirement"] in dd["differing_requirements"]))
check("different pair -> non-differing rows are not flagged",
      all(not x["states_differ"] for x in dd["requirement_diffs"]
          if x["requirement"] not in dd["differing_requirements"]))
check("different pair -> non-zero final score delta",
      dd["decision_logic_diff"]["final_score"]["delta"] != 0.0,
      dd["decision_logic_diff"]["final_score"])
check("different pair -> score_driver identified",
      dd["decision_logic_diff"]["score_driver"] is not None,
      dd["decision_logic_diff"]["score_driver"])

drv = dd["decision_logic_diff"]["score_driver"]
comps2 = dd["decision_logic_diff"]["components"]
biggest2 = max(comps2, key=lambda x: abs(x["weighted_delta"]))
check("driver is the largest weighted contributor",
      drv["component"] == biggest2["component"], (drv, biggest2))
check("driver's weighted_delta is non-zero", abs(drv["weighted_delta"]) > 0, drv["weighted_delta"])

# The weighted deltas must account for the final-score gap (same formula).
_sum = round(sum(x["weighted_delta"] for x in comps2), 3)
_gap = dd["decision_logic_diff"]["final_score"]["delta"]
check("weighted deltas sum to the final-score gap", abs(_sum - _gap) < 0.002, (_sum, _gap))

check("different pair -> at least one side is stronger somewhere",
      any(x["stronger"] in ("a", "b") for x in dd["requirement_diffs"]),
      sorted({x["stronger"] for x in dd["requirement_diffs"]}))
check("different pair -> MISSING or PARTIAL appears on the weaker side",
      any(x["candidate_b"]["state"] in ("MISSING", "PARTIAL", "UNCLEAR")
          for x in dd["requirement_diffs"]),
      sorted({x["candidate_b"]["state"] for x in dd["requirement_diffs"]}))

# Reversing the pair must mirror the deltas.
rev = c.get(f"/candidates/compare?candidate_a={weak}&candidate_b={strong}").json()
check("reversing the pair negates the final-score delta",
      abs(rev["diff"]["decision_logic_diff"]["final_score"]["delta"] + _gap) < 1e-6,
      (rev["diff"]["decision_logic_diff"]["final_score"]["delta"], _gap))
check("reversing the pair keeps the same differing requirements",
      sorted(rev["diff"]["differing_requirements"]) == sorted(dd["differing_requirements"]))
check("reversing the pair flips the driver's favoured side",
      rev["diff"]["decision_logic_diff"]["score_driver"]["favors"] != drv["favors"],
      (rev["diff"]["decision_logic_diff"]["score_driver"]["favors"], drv["favors"]))

TOTAL = 61
print("\n%d checks, %d failed" % (TOTAL, len(fails)))
if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL CHECKS PASSED")
