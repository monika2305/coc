"""
Tests for GET /override-audit/summary (Recruiter Bias Fingerprint).

Covers proxy-group discovery, the minimum-sample threshold reused from
engine.override_bias_test(), pairwise aggregation across all qualifying pairs,
per-group raw override rates, the folded-in identity-reveal divergence, the
insufficient-data shape, numpy coercion, and -- importantly -- that the existing
POST /override-audit response is byte-identical after the shared-helper refactor.

Runs against a throwaway SQLite DB; never touches clearhire.db.

    python tests/test_bias_fingerprint.py
"""
import os, sys, json, itertools, tempfile, pathlib

tmp = pathlib.Path(tempfile.mkdtemp()) / "fingerprint.db"
# tests/ lives one level below the app root, where api.py is.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import api
import engine
import numpy as np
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


def seed_override(cid, group, ai_rec, recruiter, revealed=0):
    conn = api.get_conn()
    conn.execute(
        "INSERT INTO override_events (candidate_id, job_id, ai_rank, ai_recommended, "
        "recruiter_decision, proxy_group, reason, revealed_at_decision) VALUES (?,?,?,?,?,?,?,?)",
        (cid, "job_001", 1, ai_rec, recruiter, group, "seeded", revealed)
    )
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Empty state
# ---------------------------------------------------------------------------
r = c.get("/override-audit/summary")
check("empty -> 200", r.status_code == 200, r.status_code)
b = r.json()
check("empty -> insufficient_data true", b["insufficient_data"] is True)
check("empty -> no pairwise results", b["pairwise_results"] == [])
check("empty -> no groups found", b["proxy_groups_found"] == [])
check("empty -> still carries divergence key", "identity_reveal_divergence" in b)

# The insufficient-data detail must match /override-audit's shape exactly.
detail = b["insufficient_data_detail"]
single = c.post("/override-audit", json={"proxy_group_a": "x", "proxy_group_b": "y"}).json()
check("insufficient shape: same keys as /override-audit",
      set(detail.keys()) == set(single.keys()), (sorted(detail.keys()), sorted(single.keys())))
check("insufficient shape: same flag", detail["flag"] == single["flag"] == "INSUFFICIENT DATA")
check("insufficient shape: same disclaimer", detail["disclaimer"] == single["disclaimer"])
check("insufficient shape: p_value None", detail["p_value"] is None)
check("insufficient shape: contingency_table zeros",
      detail["contingency_table"] == single["contingency_table"])

# ---------------------------------------------------------------------------
# REGRESSION: the shared-helper refactor must not alter /override-audit's
# no-events response. Compare against the literal payload it returned before.
# ---------------------------------------------------------------------------
EXPECTED_PRE_REFACTOR = {
    "group_a": "alpha",
    "group_b": "beta",
    "flag": "INSUFFICIENT DATA",
    "insufficient_data": True,
    "p_value": None,
    "is_significant": False,
    "interpretation": (
        "No recruiter decision events have been recorded yet. "
        "Record real recruiter decisions (agree or override) through the screening interface "
        "before running the Fisher's Exact Test. "
        "Statistical tests require observations from both comparison groups."
    ),
    "disclaimer": "Never interpret the absence of data as evidence of fairness.",
    "contingency_table": {
        "group_a_overridden": 0, "group_a_concurred": 0,
        "group_b_overridden": 0, "group_b_concurred": 0,
    },
}
got = c.post("/override-audit", json={"proxy_group_a": "alpha", "proxy_group_b": "beta"}).json()
check("/override-audit no-events payload byte-identical after refactor",
      got == EXPECTED_PRE_REFACTOR,
      {k: (got.get(k), EXPECTED_PRE_REFACTOR.get(k))
       for k in set(got) | set(EXPECTED_PRE_REFACTOR) if got.get(k) != EXPECTED_PRE_REFACTOR.get(k)})

# ---------------------------------------------------------------------------
# One qualifying group only -> still insufficient
# ---------------------------------------------------------------------------
for i in range(3):
    seed_override(f"C0{i}", "has_gap", 1, 0)

b = c.get("/override-audit/summary").json()
check("one group -> insufficient_data true", b["insufficient_data"] is True, b["insufficient_data"])
check("one group -> qualifying lists it", b["qualifying_groups"] == ["has_gap"], b["qualifying_groups"])
check("one group -> group_rates still populated", len(b["group_rates"]) == 1)
check("one group -> rate is 100%", b["group_rates"][0]["override_rate"] == 1.0, b["group_rates"][0])
check("one group -> message explains why",
      "no comparison can be run" in b["insufficient_data_detail"]["interpretation"],
      b["insufficient_data_detail"]["interpretation"][:80])

# ---------------------------------------------------------------------------
# Below-threshold group is discovered but not tested
# ---------------------------------------------------------------------------
seed_override("C90", "tiny_group", 1, 1)  # only 1 recommended decision
b = c.get("/override-audit/summary").json()
check("below-threshold group is discovered", "tiny_group" in b["proxy_groups_found"])
check("below-threshold group is NOT qualifying", "tiny_group" not in b["qualifying_groups"],
      b["qualifying_groups"])
tiny = [g for g in b["group_rates"] if g["proxy_group"] == "tiny_group"][0]
check("below-threshold group flagged qualifies_for_testing=False",
      tiny["qualifies_for_testing"] is False)
check("threshold value matches engine's rule (2 per group)",
      b["minimum_events_per_group"] == 2, b["minimum_events_per_group"])

# ---------------------------------------------------------------------------
# Three qualifying groups -> all 3 pairs tested
# ---------------------------------------------------------------------------
for i in range(3):
    seed_override(f"C1{i}", "no_gap", 1, 1)
for i in range(3):
    seed_override(f"C2{i}", "tier3", 1, 0 if i == 0 else 1)

b = c.get("/override-audit/summary").json()
qual = b["qualifying_groups"]
check("three groups qualify", set(qual) == {"has_gap", "no_gap", "tier3"}, qual)
expected_pairs = len(list(itertools.combinations(sorted(qual), 2)))
check("all pairs tested (n choose 2)", b["pairs_tested"] == expected_pairs == 3,
      (b["pairs_tested"], expected_pairs))
check("pairwise_results length matches pairs_tested",
      len(b["pairwise_results"]) == b["pairs_tested"])

pairs_seen = {(pr["group_a"], pr["group_b"]) for pr in b["pairwise_results"]}
check("each pair appears exactly once (no duplicates, no self-pairs)",
      len(pairs_seen) == len(b["pairwise_results"]) and all(a != bb for a, bb in pairs_seen),
      sorted(pairs_seen))
check("tiny_group excluded from all pairs",
      all("tiny_group" not in pr for pr in pairs_seen), sorted(pairs_seen))

# ---------------------------------------------------------------------------
# Results are the engine's, unreformatted
# ---------------------------------------------------------------------------
events = api._load_override_events()
for pr in b["pairwise_results"]:
    direct = api._json_safe(engine.override_bias_test(events, pr["group_a"], pr["group_b"]))
    for key in ("flag", "p_value", "interpretation", "disclaimer", "group_a_count", "group_b_count"):
        if key in direct:
            same = direct[key] == pr.get(key) or (
                key == "p_value" and pr.get("insufficient_data") and pr.get(key) is None
            )
            if not same:
                check("pairwise '%s' matches engine output for %s vs %s"
                      % (key, pr["group_a"], pr["group_b"]), False, (direct[key], pr.get(key)))
                break
    else:
        continue
    break
else:
    check("every pairwise field matches engine output verbatim", True)

check("each pair carries its own disclaimer",
      all(pr.get("disclaimer") for pr in b["pairwise_results"]))
check("each pair carries its own interpretation",
      all(pr.get("interpretation") for pr in b["pairwise_results"]))
check("each pair carries insufficient_data flag",
      all("insufficient_data" in pr for pr in b["pairwise_results"]))

# ---------------------------------------------------------------------------
# numpy coercion
# ---------------------------------------------------------------------------
def has_numpy(v):
    if isinstance(v, dict):
        return any(has_numpy(x) for x in v.values())
    if isinstance(v, (list, tuple)):
        return any(has_numpy(x) for x in v)
    return isinstance(v, np.generic)


check("no numpy scalars anywhere in the summary response", not has_numpy(b))
sig = [pr for pr in b["pairwise_results"] if pr.get("is_significant")]
check("at least one comparison reached a real verdict",
      any(pr.get("p_value") is not None for pr in b["pairwise_results"]),
      [pr.get("p_value") for pr in b["pairwise_results"]])
check("is_significant values are plain bools",
      all(isinstance(pr.get("is_significant"), bool) for pr in b["pairwise_results"]))

# ---------------------------------------------------------------------------
# Ordering and counts
# ---------------------------------------------------------------------------
rates = [g["override_rate"] for g in b["group_rates"]]
check("group_rates sorted highest rate first", rates == sorted(rates, reverse=True), rates)
check("significant_pairs count matches",
      b["significant_pairs"] == len(sig), (b["significant_pairs"], len(sig)))
if sig:
    check("significant pairs sorted first",
          bool(b["pairwise_results"][0].get("is_significant")),
          [pr.get("is_significant") for pr in b["pairwise_results"]])

conn = api.get_conn()
total_events = conn.execute("SELECT COUNT(*) c FROM override_events").fetchone()["c"]
conn.close()
check("total_override_events matches the table", b["total_override_events"] == total_events,
      (b["total_override_events"], total_events))

rate_row = [g for g in b["group_rates"] if g["proxy_group"] == "no_gap"][0]
check("override_rate = overrides / total decisions",
      rate_row["override_rate"] == round(rate_row["overrides"] / rate_row["total_decisions"], 3),
      rate_row)

# ---------------------------------------------------------------------------
# Folded-in identity divergence must equal /identity-audit exactly
# ---------------------------------------------------------------------------
direct_div = c.get("/identity-audit").json()
check("identity_reveal_divergence equals /identity-audit output",
      b["identity_reveal_divergence"] == direct_div,
      {k: (b["identity_reveal_divergence"].get(k), direct_div.get(k))
       for k in set(direct_div) if b["identity_reveal_divergence"].get(k) != direct_div.get(k)})
check("divergence carries decision_divergence_rate",
      "decision_divergence_rate" in b["identity_reveal_divergence"])
check("divergence carries post_reveal_overrides",
      "post_reveal_overrides" in b["identity_reveal_divergence"])

# ---------------------------------------------------------------------------
# The single-pair endpoint still works unchanged for a real comparison
# ---------------------------------------------------------------------------
r = c.post("/override-audit", json={"proxy_group_a": "has_gap", "proxy_group_b": "no_gap"})
check("single-pair /override-audit still 200", r.status_code == 200, r.status_code)
single = r.json()
check("single-pair still reaches a real verdict", single.get("p_value") is not None, single.get("flag"))
summary_pair = [pr for pr in b["pairwise_results"]
                if {pr["group_a"], pr["group_b"]} == {"has_gap", "no_gap"}][0]
check("summary agrees with the single-pair endpoint on p_value",
      summary_pair["p_value"] == single["p_value"], (summary_pair["p_value"], single["p_value"]))
check("summary agrees with the single-pair endpoint on flag",
      summary_pair["flag"] == single["flag"], (summary_pair["flag"], single["flag"]))

# engine.py untouched
_engine_src = (pathlib.Path(__file__).resolve().parent.parent / "engine.py").read_text(encoding="utf-8")
check("engine.py has no summary/aggregation code", "override_audit_summary" not in _engine_src)
check("engine.py has no _json_safe", "_json_safe" not in _engine_src)

# ---------------------------------------------------------------------------
# A genuinely significant comparison: exercises the path the UI colours red,
# plus significant_pairs counting and significant-first ordering. Without this
# the whole is_significant branch would go untested.
# ---------------------------------------------------------------------------
for i in range(6):
    seed_override(f"C3{i}", "zip_48201", 1, 0)   # overridden every time
for i in range(6):
    seed_override(f"C4{i}", "zip_94103", 1, 1)   # concurred every time

b2 = c.get("/override-audit/summary").json()
sig2 = [pr for pr in b2["pairwise_results"] if pr.get("is_significant")]
check("a significant comparison is now detected", len(sig2) >= 1,
      [(pr["group_a"], pr["group_b"], pr.get("p_value"), pr.get("is_significant"))
       for pr in b2["pairwise_results"]])
check("significant_pairs count matches the flagged set",
      b2["significant_pairs"] == len(sig2), (b2["significant_pairs"], len(sig2)))
check("significant results sort to the front",
      bool(b2["pairwise_results"][0].get("is_significant")),
      [pr.get("is_significant") for pr in b2["pairwise_results"]])
check("significant pair has a real p_value below 0.05",
      sig2 and sig2[0]["p_value"] is not None and float(sig2[0]["p_value"]) < 0.05,
      sig2[0]["p_value"] if sig2 else None)
check("significant pair still carries the engine's disclaimer",
      bool(sig2 and sig2[0].get("disclaimer")))
check("still no numpy scalars once significance is reached", not has_numpy(b2))
check("significant flag text comes from the engine",
      sig2 and "DISPARITY" in sig2[0]["flag"].upper(), sig2[0]["flag"] if sig2 else None)

# Cross-check one significant pair against a direct single-pair call.
sp = c.post("/override-audit", json={"proxy_group_a": sig2[0]["group_a"],
                                     "proxy_group_b": sig2[0]["group_b"]}).json()
check("significant pair agrees with the single-pair endpoint",
      sp["p_value"] == sig2[0]["p_value"] and sp["flag"] == sig2[0]["flag"],
      (sp.get("p_value"), sig2[0].get("p_value")))

# Pair count grows correctly as groups are added (n choose 2).
_q = b2["qualifying_groups"]
check("pairs_tested equals n-choose-2 for the larger group set",
      b2["pairs_tested"] == len(list(itertools.combinations(_q, 2))),
      (b2["pairs_tested"], len(_q)))

TOTAL = 54
print("\n%d checks, %d failed" % (TOTAL, len(fails)))
if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL CHECKS PASSED")
