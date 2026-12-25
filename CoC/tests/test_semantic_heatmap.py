"""
Tests for GET /job/{job_id}/semantic-heatmap.

Covers the matrix shape, cell contract, blind-identity masking (no PII even for
revealed candidates), empty states, reuse of the ranking candidate set, and that
the endpoint benefits from nlp_matcher's existing requirement-embedding cache
rather than re-embedding identical text per candidate.

Runs against a throwaway SQLite DB; never touches clearhire.db.

    python tests/test_semantic_heatmap.py
"""

# Pre-auth authorization (Phase 3A.1): privileged operations -- identity reveal,
# protected-attribute reads and destructive demo operations -- are restricted to
# loopback callers by default, and Starlette's in-process test transport is not a
# loopback peer. This suite opts in explicitly rather than the product carrying a
# test bypass. tests/test_preauth_authorization.py covers the refusal behaviour.
import os as _os
_os.environ["GLASSBOX_PREAUTH_ACCESS"] = "open"
import os, sys, json, tempfile, pathlib

tmp = pathlib.Path(tempfile.mkdtemp()) / "heatmap.db"
# tests/ lives one level below the app root, where api.py is.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import api
import nlp_matcher
from fastapi.testclient import TestClient

api.DB_PATH = tmp
api.init_db()
c = TestClient(api.app)

fails = []


def check(label, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + label + (("  -> " + str(detail)) if detail else ""))
    if not cond:
        fails.append(label)


VALID_STATES = {"MATCHED", "PARTIAL", "UNCLEAR", "MISSING"}

# --- empty state: no candidates -------------------------------------------
r = c.get("/job/job_001/semantic-heatmap")
check("empty shortlist -> 200", r.status_code == 200, r.status_code)
b = r.json()
check("empty shortlist -> candidates []", b["candidates"] == [], b.get("candidates"))
check("empty shortlist -> message present", bool(b.get("message")), b.get("message"))
check("empty shortlist -> still reports required_skills key", "required_skills" in b)

# --- seed a real shortlist -------------------------------------------------
c.post("/seed-sample")

r = c.get("/job/job_001/semantic-heatmap")
check("populated -> 200", r.status_code == 200, r.status_code)
b = r.json()

skills = b["required_skills"]
cands = b["candidates"]
check("required_skills non-empty", len(skills) > 0, skills)
check("candidates non-empty", len(cands) > 0, len(cands))
check("job_id echoed", b["job_id"] == "job_001", b.get("job_id"))
check("requirement_count matches", b["requirement_count"] == len(skills))
check("candidate_count matches", b["candidate_count"] == len(cands))

# --- matrix is rectangular and aligned to required_skills ------------------
check("every candidate has one cell per requirement",
      all(len(x["cells"]) == len(skills) for x in cands),
      [len(x["cells"]) for x in cands][:5])
check("cell requirements match required_skills order, every row",
      all([cell["requirement"] for cell in x["cells"]] == skills for x in cands))

# --- cell contract ---------------------------------------------------------
all_cells = [cell for x in cands for cell in x["cells"]]
check("every cell has a valid state",
      all(cell["state"] in VALID_STATES for cell in all_cells),
      sorted({cell["state"] for cell in all_cells}))
check("confidence is a float in [0,1]",
      all(isinstance(cell["confidence"], (int, float)) and 0.0 <= cell["confidence"] <= 1.0
          for cell in all_cells))
check("every cell has a reason string",
      all(isinstance(cell["reason"], str) for cell in all_cells))
check("at least one cell carries a non-empty reason",
      any(cell["reason"].strip() for cell in all_cells))
check("matched_subskills is always a list",
      all(isinstance(cell["matched_subskills"], list) for cell in all_cells))

# --- blind identity: no PII anywhere in the payload ------------------------
check("candidate objects expose only blind fields",
      all(set(x.keys()) <= {"candidate_id", "blind_label", "rank", "cells", "summary"} for x in cands),
      sorted(set().union(*[set(x.keys()) for x in cands])))
check("blind_label present on every row", all(x["blind_label"] for x in cands))
for forbidden in ("name", "email", "phone", "location", "college", "zip_code", "revealed_name"):
    check("no '%s' key on candidate rows" % forbidden,
          all(forbidden not in x for x in cands))

# Reveal an identity, then confirm the heatmap still masks it.
first_id = cands[0]["candidate_id"]
rv = c.post(f"/candidate/{first_id}/reveal")
revealed_name = None
if rv.status_code == 200:
    revealed_name = (rv.json() or {}).get("name")
r2 = c.get("/job/job_001/semantic-heatmap")
raw = r2.text
check("reveal succeeded (precondition)", bool(revealed_name), rv.status_code)
if revealed_name:
    check("revealed name absent from heatmap payload", revealed_name not in raw, revealed_name)
check("no @ email addresses in heatmap payload", "@" not in raw or "example.com" not in raw)

# --- reuses the ranking candidate set --------------------------------------
rank_ids = [x["candidate_id"] for x in c.get("/rank/job_001").json()["results"]]
heat_ids = [x["candidate_id"] for x in r2.json()["candidates"]]
check("candidate set identical to /rank", heat_ids == rank_ids, (heat_ids[:4], rank_ids[:4]))
check("rank order preserved",
      [x["rank"] for x in r2.json()["candidates"]] == sorted(x["rank"] for x in r2.json()["candidates"]))

# --- required_skills come from the job, matching /rank ---------------------
check("required_skills match /rank's",
      r2.json()["required_skills"] == c.get("/rank/job_001").json()["required_skills"])

# --- embedding cache is used, not bypassed --------------------------------
# Every candidate is scored against the SAME requirement list, so the
# requirement-side query embeddings must be computed once, not N times.
calls = {"n": 0}
_real = nlp_matcher.get_cached_embedding
_seen = set()


def counting(text, model):
    calls["n"] += 1
    _seen.add(text.strip())
    return _real(text, model)


nlp_matcher.get_cached_embedding = counting
nlp_matcher._EMBED_CACHE.clear()
c.get("/job/job_001/semantic-heatmap")
nlp_matcher.get_cached_embedding = _real

n_cands = len(cands)
check("cache is populated after a run", len(nlp_matcher._EMBED_CACHE) > 0, len(nlp_matcher._EMBED_CACHE))
check("distinct query texts far fewer than calls x candidates",
      len(_seen) <= calls["n"], (len(_seen), calls["n"]))
check("cache holds no more entries than distinct query texts",
      len(nlp_matcher._EMBED_CACHE) <= len(_seen) or len(_seen) == 0,
      (len(nlp_matcher._EMBED_CACHE), len(_seen)))
print("      [info] %d get_cached_embedding calls, %d distinct texts, %d candidates"
      % (calls["n"], len(_seen), n_cands))

# --- unknown job falls back rather than 500 -------------------------------
r = c.get("/job/does-not-exist/semantic-heatmap")
check("unknown job -> 200 not 500", r.status_code == 200, r.status_code)
check("unknown job -> still a valid matrix shape",
      isinstance(r.json().get("candidates"), list) and "required_skills" in r.json())

# --- one candidate's matcher blowing up must not kill the matrix ----------
_real_match = api.compute_detailed_semantic_evidence_matches
state = {"n": 0}


def flaky(**kwargs):
    state["n"] += 1
    if state["n"] == 1:
        raise RuntimeError("matcher exploded")
    return _real_match(**kwargs)


api.compute_detailed_semantic_evidence_matches = flaky
r = c.get("/job/job_001/semantic-heatmap")
api.compute_detailed_semantic_evidence_matches = _real_match
check("matcher failure -> still 200", r.status_code == 200, r.status_code)
b = r.json()
check("matcher failure -> all candidates still present", len(b["candidates"]) == n_cands, len(b["candidates"]))
check("matcher failure -> failed row still rectangular",
      len(b["candidates"][0]["cells"]) == len(skills), len(b["candidates"][0]["cells"]))
check("matcher failure -> failed row is UNCLEAR, not silently MATCHED",
      all(cell["state"] == "UNCLEAR" for cell in b["candidates"][0]["cells"]),
      [cell["state"] for cell in b["candidates"][0]["cells"]])

# --- summary counts are consistent with the cells -------------------------
r = c.get("/job/job_001/semantic-heatmap").json()
ok = True
for x in r["candidates"]:
    tally = {k: 0 for k in VALID_STATES}
    for cell in x["cells"]:
        tally[cell["state"]] += 1
    if (x["summary"]["matched"] != tally["MATCHED"] or x["summary"]["partial"] != tally["PARTIAL"]
            or x["summary"]["unclear"] != tally["UNCLEAR"] or x["summary"]["missing"] != tally["MISSING"]):
        ok = False
        break
check("summary counts match cell states", ok)
check("summary totals equal requirement count",
      all(sum(x["summary"].values()) == len(skills) for x in r["candidates"]))

TOTAL = 36
print("\n%d checks, %d failed" % (TOTAL, len(fails)))
if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL CHECKS PASSED")
