"""
Resume Stability Audit tests (candidate-level).

Covers the eleven areas required for this scope: production data immutability,
unchanged /rank output, determinism, content preservation, the four
perturbations, protected-attribute isolation, unchanged 50/30/20 weights,
threshold boundaries, the no-resume-text state, and the guarantee that the audit
never calls a mutating endpoint.

Runs against a throwaway SQLite DB; never touches clearhire.db.

    python tests/test_resume_stability.py
"""

# Pre-auth authorization (Phase 3A.1): privileged operations -- identity reveal,
# protected-attribute reads and destructive demo operations -- are restricted to
# loopback callers by default, and Starlette's in-process test transport is not a
# loopback peer. This suite opts in explicitly rather than the product carrying a
# test bypass. tests/test_preauth_authorization.py covers the refusal behaviour.
import os as _os
_os.environ["GLASSBOX_PREAUTH_ACCESS"] = "open"
import sys, json, hashlib, tempfile, pathlib

tmp = pathlib.Path(tempfile.mkdtemp()) / "stability.db"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import api
import resume_stability as rs
import protected_attributes as pa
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


def table_digest(table, order_by):
    conn = api.get_conn()
    rows = [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY {order_by}")]
    conn.close()
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


SAMPLE = """ALEX RIVERA
Senior   Software Engineer

SKILLS
Python, FastAPI, React, SQL

EXPERIENCE:
6 years of professional software engineering experience.

PROJECTS
- Built FastAPI services handling 50k RPS
- Designed AWS microservices with PostgreSQL read replicas
"""

c.post("/seed-sample")

# ---------------------------------------------------------------------------
# 4 + 5. The four perturbations, and content preservation
# ---------------------------------------------------------------------------
perturbations = rs.generate_perturbations(SAMPLE)
check("exactly four perturbations are generated", len(perturbations) == 4, len(perturbations))
check("the four expected types are present",
      [p["perturbation_type"] for p in perturbations] == list(rs.PERTURBATION_TYPES),
      [p["perturbation_type"] for p in perturbations])
for p in perturbations:
    check(f"{p['perturbation_type']} produced text without error", p["error"] is None and p["text"], p["error"])
    check(f"{p['perturbation_type']} actually changed the presentation", p["changed_text"])
    check(f"{p['perturbation_type']} preserves substantive content",
          rs.preserves_content(SAMPLE, p["text"]),
          sorted(set(rs.content_tokens(SAMPLE)) ^ set(rs.content_tokens(p["text"] or ""))))

check("whitespace normalization collapses runs of spaces",
      "Senior   Software" not in rs.whitespace_normalization(SAMPLE))
check("heading-case normalization retitles a heading",
      "Skills" in rs.heading_case_normalization(SAMPLE))
check("section reordering moves the last section first",
      rs.section_reordering(SAMPLE).splitlines()[0].strip().upper().startswith("PROJECTS"),
      rs.section_reordering(SAMPLE).splitlines()[0])
check("PDF round-trip returns readable text",
      "FastAPI" in rs.pdf_round_trip(SAMPLE))
check("content check rejects an actual content change",
      not rs.preserves_content(SAMPLE, SAMPLE.replace("Python", "Rust")))
check("text with one section is returned unchanged by reordering",
      rs.section_reordering("SKILLS\nPython") == "SKILLS\nPython")

# ---------------------------------------------------------------------------
# 9. Candidate without resume text
# ---------------------------------------------------------------------------
conn = api.get_conn()
no_text = conn.execute(
    "SELECT id FROM candidate_core WHERE COALESCE(raw_resume_text,'') = '' LIMIT 1").fetchone()
with_text = conn.execute(
    "SELECT id FROM candidate_core WHERE LENGTH(COALESCE(raw_resume_text,'')) > 50 LIMIT 1").fetchone()
conn.close()
check("demo dataset provides a candidate with resume text", with_text is not None)
check("demo dataset still has candidates without resume text", no_text is not None)

AUDITABLE = with_text["id"] if with_text else "C01"
UNAUDITABLE = no_text["id"] if no_text else "C09"

r = c.post(f"/candidate/{UNAUDITABLE}/stability-audit")
check("no-text candidate: POST returns 200", r.status_code == 200, r.status_code)
check("no-text candidate: available is false", r.json().get("available") is False)
check("no-text candidate: exact unavailable wording",
      r.json().get("message") == "Stability audit unavailable — no stored resume text.",
      r.json().get("message"))
check("no-text candidate: no fabricated results", "results" not in r.json())
r = c.get(f"/candidate/{UNAUDITABLE}/stability-audit")
check("no-text candidate: GET reports it cannot run",
      r.json().get("can_run") is False and r.json().get("has_run") is False, r.json())
r = c.post("/candidate/NOPE/stability-audit")
check("unknown candidate is 404", r.status_code == 404, r.status_code)

# ---------------------------------------------------------------------------
# 1 + 2 + 10. Production data and /rank are untouched; no mutating endpoint used
# ---------------------------------------------------------------------------
core_before = table_digest("candidate_core", "id")
audit_before = table_digest("candidate_audit", "candidate_id")
rank_before = c.get("/rank?job_id=job_001").json()
rank_all_before = c.get("/rank").json()
evidence_before = c.get(f"/candidate/{AUDITABLE}/evidence").json()

mutating = {"reanalyze": 0, "analyze_resume": 0}
_real_reanalyze = api.reanalyze_candidate_ai
_real_analyze = api.ai_analyze_resume_endpoint


def _spy_reanalyze(*a, **k):
    mutating["reanalyze"] += 1
    return _real_reanalyze(*a, **k)


async def _spy_analyze(*a, **k):
    mutating["analyze_resume"] += 1
    return await _real_analyze(*a, **k)


api.reanalyze_candidate_ai = _spy_reanalyze
api.ai_analyze_resume_endpoint = _spy_analyze
r = c.post(f"/candidate/{AUDITABLE}/stability-audit")
api.reanalyze_candidate_ai = _real_reanalyze
api.ai_analyze_resume_endpoint = _real_analyze

check("audit runs successfully", r.status_code == 200 and r.json().get("available") is True, r.status_code)
run = r.json()
check("audit never calls /reanalyze", mutating["reanalyze"] == 0, mutating)
check("audit never calls /ai/analyze-resume", mutating["analyze_resume"] == 0, mutating)
check("candidate_core is byte-identical after the audit", table_digest("candidate_core", "id") == core_before)
check("candidate_audit is byte-identical after the audit",
      table_digest("candidate_audit", "candidate_id") == audit_before)
check("/rank for the job is unchanged", c.get("/rank?job_id=job_001").json() == rank_before)
check("unscoped /rank is unchanged", c.get("/rank").json() == rank_all_before)
check("candidate evidence view is unchanged",
      c.get(f"/candidate/{AUDITABLE}/evidence").json() == evidence_before)

# ---------------------------------------------------------------------------
# Audit content
# ---------------------------------------------------------------------------
check("run reports four perturbations", run["perturbation_count"] == 4, run["perturbation_count"])
check("each result carries the required comparison fields",
      all({"score", "score_delta", "rank", "rank_delta", "state_flip_count", "skills_added",
           "skills_removed", "years_experience_delta", "evidence_diff",
           "skill_component_delta", "assessment_component_delta",
           "experience_component_delta"} <= set(x) for x in run["results"]))
check("baseline score and rank are reported",
      isinstance(run["baseline_score"], (int, float)) and isinstance(run["baseline_rank"], int),
      (run["baseline_score"], run["baseline_rank"]))
check("pipeline identity is recorded", bool(run["pipeline_identity"]), run["pipeline_identity"])
check("model identity is recorded", bool(run["model_identity"]), run["model_identity"])
check("verdict is PASS or REVIEW", run["verdict"] in ("PASS", "REVIEW"), run["verdict"])
check("wording uses 'Stability review signal'",
      run["interpretation"].startswith("Stability review signal"), run["interpretation"][:40])
for forbidden in ("bias detected", "discrimination detected", "AI is biased"):
    blob = json.dumps(run)
    check(f"wording avoids {forbidden!r}", forbidden.lower() not in blob.lower())

# ---------------------------------------------------------------------------
# 3. Determinism
# ---------------------------------------------------------------------------
second = c.post(f"/candidate/{AUDITABLE}/stability-audit").json()
comparable = lambda d: {k: d[k] for k in ("baseline_score", "baseline_rank", "max_score_delta",
                                          "max_rank_delta", "state_flip_count", "verdict")}
check("re-running produces identical metrics", comparable(run) == comparable(second),
      (comparable(run), comparable(second)))
check("re-running produces identical per-perturbation results",
      [{k: x[k] for k in ("perturbation_type", "score", "score_delta", "rank", "rank_delta", "state_flip_count")}
       for x in run["results"]]
      == [{k: x[k] for k in ("perturbation_type", "score", "score_delta", "rank", "rank_delta", "state_flip_count")}
          for x in second["results"]])

# ---------------------------------------------------------------------------
# Persistence + GET
# ---------------------------------------------------------------------------
stored = c.get(f"/candidate/{AUDITABLE}/stability-audit").json()
check("GET returns the stored run", stored.get("has_run") is True and stored["run_id"] == second["run_id"],
      (stored.get("has_run"), stored.get("run_id"), second["run_id"]))
check("stored run has four result rows", len(stored["results"]) == 4, len(stored["results"]))
check("stored verdict matches", stored["verdict"] == second["verdict"])
check("history lists both runs", len(stored["history"]) >= 2, len(stored["history"]))

conn = api.get_conn()
run_cols = {r["name"] for r in conn.execute("PRAGMA table_info(resume_stability_runs)")}
res_cols = {r["name"] for r in conn.execute("PRAGMA table_info(resume_stability_results)")}
stored_text = conn.execute(
    "SELECT COUNT(*) FROM resume_stability_results WHERE evidence_diff LIKE '%PROFESSIONAL SUMMARY%'").fetchone()[0]
conn.close()
check("runs table has the required columns",
      {"run_id", "candidate_id", "job_id", "baseline_score", "baseline_rank", "perturbation_count",
       "max_score_delta", "max_rank_delta", "state_flip_count", "verdict", "pipeline_identity",
       "model_identity", "created_at"} <= run_cols, run_cols)
check("results table has the required columns",
      {"perturbation_type", "score", "score_delta", "rank", "rank_delta", "state_flip_count",
       "evidence_diff", "skills_added", "skills_removed", "years_experience_delta"} <= res_cols, res_cols)
check("no duplicate resume text is stored", stored_text == 0, stored_text)

# ---------------------------------------------------------------------------
# 6. Protected attributes never enter the audit
# ---------------------------------------------------------------------------
c.post(f"/candidate/{AUDITABLE}/protected-attributes", json={
    "community_category": "SC", "community_certificate_ref": "cert_123",
    "disability_status": "Yes", "disability_category": "Locomotor",
    "disability_percentage": 60, "udid_certificate_ref": "udid_456",
    "accommodation_request": "Screen reader compatible materials", "consent_given": True,
})
after_declaration = c.post(f"/candidate/{AUDITABLE}/stability-audit").json()
blob = json.dumps(after_declaration)
for field in sorted(pa.PROTECTED_FIELDS):
    check(f"audit response has no '{field}'", f'"{field}"' not in blob)
import re as _re
for value in ["cert_123", "Locomotor", "udid_456", "Screen reader compatible materials"]:
    check(f"audit response has no protected value {value!r}",
          not _re.search(r"\b" + _re.escape(value) + r"\b", blob))
check("declaring protected attributes does not change the audit outcome",
      comparable(after_declaration) == comparable(run),
      (comparable(after_declaration), comparable(run)))

conn = api.get_conn()
row_blob = json.dumps([dict(r) for r in conn.execute("SELECT * FROM resume_stability_results")], default=str)
conn.close()
check("stored audit rows carry no protected data",
      not any(f in row_blob for f in pa.PROTECTED_FIELDS))

# ---------------------------------------------------------------------------
# 7. 50/30/20 unchanged
# ---------------------------------------------------------------------------
weights = c.get(f"/candidate/{AUDITABLE}/evidence").json()["decision_logic"]["weights"]
check("50/30/20 weights unchanged",
      weights == {"resume_skill_evidence": 0.5, "technical_assessment": 0.3, "relevant_experience": 0.2},
      weights)

# ---------------------------------------------------------------------------
# 8. Threshold boundaries
# ---------------------------------------------------------------------------
check("materiality threshold is 0.005", rs.SCORE_MATERIALITY_THRESHOLD == 0.005)
check("PASS when nothing moved", rs.verdict_for(0.0, 0, 0) == "PASS")
check("PASS just below the score threshold", rs.verdict_for(0.0049, 0, 0) == "PASS")
check("REVIEW exactly at the score threshold", rs.verdict_for(0.005, 0, 0) == "REVIEW")
check("REVIEW above the score threshold", rs.verdict_for(0.01, 0, 0) == "REVIEW")
check("REVIEW on any rank change", rs.verdict_for(0.0, 1, 0) == "REVIEW")
check("REVIEW on a single state flip", rs.verdict_for(0.0, 0, 1) == "REVIEW")
check("REVIEW on a negative score move of the same size", rs.verdict_for(-0.006, 0, 0) == "REVIEW")

# ---------------------------------------------------------------------------
# Bulk ingestion now retains resume text (the enabling fix)
# ---------------------------------------------------------------------------
RESUME_BYTES = SAMPLE.encode()
r = c.post("/candidates/bulk", files=[("files", ("bulk_resume.txt", RESUME_BYTES, "text/plain"))])
check("bulk upload succeeds", r.status_code == 200, r.status_code)
conn = api.get_conn()
newest = conn.execute(
    "SELECT id, raw_resume_text FROM candidate_core ORDER BY id DESC LIMIT 1").fetchone()
conn.close()
check("bulk-uploaded candidate retains resume text",
      "FastAPI" in (newest["raw_resume_text"] or ""), (newest["id"], len(newest["raw_resume_text"] or "")))
r = c.post(f"/candidate/{newest['id']}/stability-audit")
check("a bulk-uploaded candidate can now be audited",
      r.status_code == 200 and r.json().get("available") is True, r.status_code)

TOTAL = 74
print("\n%d checks, %d failed" % (TOTAL, len(fails)))
if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL CHECKS PASSED")
