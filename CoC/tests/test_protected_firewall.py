"""
Protected Attribute Firewall tests (P0).

Verifies that candidate-declared community and disability information is stored
in its own pipeline and cannot reach AI evidence extraction, Gemini, semantic
matching, the deterministic 50/30/20 score, or candidate ranking.

These tests exercise the REAL payload builder used by GlassBox
(protected_attributes.build_ai_candidate_payload, imported into api.py) and the
real /rank and /candidate/{id}/evidence paths -- not a demonstration function.

Runs against a throwaway SQLite DB; never touches clearhire.db.

    python tests/test_protected_firewall.py
"""

# Pre-auth authorization (Phase 3A.1): privileged operations -- identity reveal,
# protected-attribute reads and destructive demo operations -- are restricted to
# loopback callers by default, and Starlette's in-process test transport is not a
# loopback peer. This suite opts in explicitly rather than the product carrying a
# test bypass. tests/test_preauth_authorization.py covers the refusal behaviour.
import os as _os
_os.environ["GLASSBOX_PREAUTH_ACCESS"] = "open"
import sys, json, tempfile, pathlib

tmp = pathlib.Path(tempfile.mkdtemp()) / "firewall.db"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import api
import protected_attributes as pa
import ai.llm_service as llm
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


# The candidate object from the task specification: merit data plus every
# protected field, all mixed together in one dict.
CANDIDATE = {
    "candidate_id": "C001",
    "resume_text": "Built FastAPI microservices",
    "skills": ["Python", "FastAPI"],
    "experience": "3 years",

    "community_category": "SC",
    "community_certificate_ref": "cert_123",
    "disability_status": "Yes",
    "disability_category": "Locomotor",
    "disability_percentage": 60,
    "udid_certificate_ref": "udid_456",
    "accommodation_request": "Screen reader compatible materials",
    "consent_given": True,
    "verification_status": "Verified",
}

PROTECTED_VALUES = ["SC", "cert_123", "Locomotor", "udid_456",
                    "Screen reader compatible materials"]

# ---------------------------------------------------------------------------
# PHASE 5 -- the firewall itself
# ---------------------------------------------------------------------------
check("api.py uses the shared builder (not a local copy)",
      api.build_ai_candidate_payload is pa.build_ai_candidate_payload)

payload = api.build_ai_candidate_payload(CANDIDATE)

for field in sorted(pa.PROTECTED_FIELDS):
    check(f"payload excludes '{field}'", field not in payload, list(payload))

serialized = json.dumps(payload)
for field in sorted(pa.PROTECTED_FIELDS):
    check(f"serialized payload has no '{field}' key", f'"{field}"' not in serialized)
for value in PROTECTED_VALUES:
    check(f"serialized payload has no protected value {value!r}", value not in serialized, serialized[:200])

check("payload contains ONLY allowlisted fields",
      set(payload) == set(pa.AI_CANDIDATE_FIELDS),
      (sorted(payload), sorted(pa.AI_CANDIDATE_FIELDS)))
check("merit data survives: candidate_id", payload["candidate_id"] == "C001")
check("merit data survives: resume_text", payload["resume_text"] == "Built FastAPI microservices")
check("merit data survives: skills", payload["skills"] == ["Python", "FastAPI"])
check("merit data survives: experience parsed from '3 years'", payload["experience"] == 3.0,
      payload["experience"])

# The guard must reject protected data rather than silently strip it.
try:
    pa.assert_merit_only({"candidate_id": "C1", "disability_status": "Yes"}, context="unit test")
    check("guard raises on a protected key", False, "no exception")
except pa.ProtectedAttributeLeak:
    check("guard raises on a protected key", True)

try:
    pa.assert_merit_only("Resume text mentioning community_category: SC", context="unit test")
    check("guard raises on a protected field name inside text", False, "no exception")
except pa.ProtectedAttributeLeak:
    check("guard raises on a protected field name inside text", True)

check("clean payload passes the guard", pa.assert_merit_only(payload) == payload)

# ---------------------------------------------------------------------------
# The real pipeline uses the builder
# ---------------------------------------------------------------------------
c.post("/seed-sample")
calls = {"n": 0}
_real_builder = api.build_ai_candidate_payload


def counting_builder(*args, **kwargs):
    calls["n"] += 1
    return _real_builder(*args, **kwargs)


api.build_ai_candidate_payload = counting_builder
c.get("/rank?job_id=job_001")
after_rank = calls["n"]
c.get("/candidate/C01/evidence")
after_evidence = calls["n"]
api.build_ai_candidate_payload = _real_builder
check("ranking path goes through the firewall builder", after_rank >= 20, after_rank)
check("evidence path goes through the firewall builder", after_evidence > after_rank, after_evidence)

# ---------------------------------------------------------------------------
# Gemini cannot receive protected data
# ---------------------------------------------------------------------------
c.post("/candidate/C01/protected-attributes", json={
    "community_category": "SC", "community_certificate_ref": "cert_123",
    "disability_status": "Yes", "disability_category": "Locomotor",
    "disability_percentage": 60, "udid_certificate_ref": "udid_456",
    "accommodation_request": "Screen reader compatible materials",
    "consent_given": True,
})

captured = {"prompts": []}


class _FakeResponse:
    text = json.dumps({
        "strengths": ["Python"], "skill_depth": {"Python": "High"}, "evidence_gaps": [],
        "transferable_skills": [], "recruiter_summary": "ok",
    })


class _FakeModel:
    def generate_content(self, prompt):
        captured["prompts"].append(prompt)
        return _FakeResponse()


_real_model = llm.get_gemini_model
_real_configured = llm.is_gemini_configured
llm.get_gemini_model = lambda *a, **k: _FakeModel()
llm.is_gemini_configured = lambda: True
r = c.post("/ai/skill-intelligence", json={"candidate_id": "C01", "job_title": "Senior Backend Engineer"})
llm.get_gemini_model = _real_model
llm.is_gemini_configured = _real_configured

check("skill-intelligence call reached the (faked) Gemini model",
      r.status_code == 200 and len(captured["prompts"]) == 1, (r.status_code, len(captured["prompts"])))
prompt = captured["prompts"][0] if captured["prompts"] else ""
for field in sorted(pa.PROTECTED_FIELDS):
    check(f"Gemini prompt has no '{field}'", field not in prompt)
import re as _re
for value in PROTECTED_VALUES:
    # Whole-word match: short codes like "SC" also occur inside ordinary words
    # such as "SCHEMA" in the prompt template.
    present = bool(_re.search(r"" + _re.escape(value) + r"", prompt))
    check(f"Gemini prompt has no protected value {value!r}", not present, prompt[:160])

# The guard inside llm_service is the last line of defence.
try:
    llm.get_gemini_model = lambda *a, **k: _FakeModel()
    llm.is_gemini_configured = lambda: True
    llm.generate_skill_intelligence(
        candidate_id="C01", job_title="X", job_requirements=["Python"],
        candidate_evidence="disability_status: Yes",
    )
    check("llm_service guard blocks a leaking prompt", False, "no exception raised")
except pa.ProtectedAttributeLeak:
    check("llm_service guard blocks a leaking prompt", True)
except Exception as e:
    check("llm_service guard blocks a leaking prompt", False, type(e).__name__)
finally:
    llm.get_gemini_model = _real_model
    llm.is_gemini_configured = _real_configured

# ---------------------------------------------------------------------------
# Protected data is absent from every normal response
# ---------------------------------------------------------------------------
def body_of(path, **kw):
    resp = c.get(path, **kw) if kw.get("method", "get") == "get" else None
    return resp.text if resp is not None else ""


for label, path in [
    ("ranking", "/rank?job_id=job_001"),
    ("candidate evidence", "/candidate/C01/evidence"),
    ("candidate identity", "/candidate/C01/identity"),
    ("selections", "/job/job_001/selections"),
    ("semantic heatmap", "/job/job_001/semantic-heatmap"),
    ("audit report", "/job/job_001/audit-report/preview"),
    ("timeline", "/candidate/C01/timeline"),
]:
    text = c.get(path).text
    leaked_keys = [f for f in pa.PROTECTED_FIELDS if f'"{f}"' in text]
    leaked_vals = [v for v in PROTECTED_VALUES if __import__("re").search(r"" + __import__("re").escape(v) + r"", text)]
    check(f"{label} response carries no protected keys", not leaked_keys, leaked_keys)
    check(f"{label} response carries no protected values", not leaked_vals, leaked_vals)

# ---------------------------------------------------------------------------
# PHASE 6 -- identical merit data, different protected attributes
# ---------------------------------------------------------------------------
conn = api.get_conn()
base = conn.execute("SELECT * FROM candidate_core WHERE id = 'C01'").fetchone()
for twin in ("CTWINA", "CTWINB"):
    conn.execute(
        """INSERT OR REPLACE INTO candidate_core
           (id, job_id, skills, years_experience, evidence_snippets, assessment_score,
            assessment_skill_evidence, raw_resume_text)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (twin, base["job_id"], base["skills"], base["years_experience"], base["evidence_snippets"],
         base["assessment_score"], base["assessment_skill_evidence"], base["raw_resume_text"])
    )
    conn.execute(
        """INSERT OR REPLACE INTO candidate_audit
           (candidate_id, job_id, name, email, phone, location, college, college_tier,
            employment_gap_months, zip_code, identity_revealed)
           VALUES (?, ?, ?, ?, '', '', 'State University', 'tier2', 0, 'zip_94103', 0)""",
        (twin, base["job_id"], f"Twin {twin}", f"{twin.lower()}@example.com")
    )
conn.commit()
conn.close()

# Only their protected declarations differ.
c.post("/candidate/CTWINA/protected-attributes", json={
    "community_category": "SC", "community_certificate_ref": "cert_A",
    "disability_status": "Yes", "disability_category": "Locomotor",
    "disability_percentage": 60, "udid_certificate_ref": "udid_A",
    "accommodation_request": "Screen reader compatible materials", "consent_given": True,
})
c.post("/candidate/CTWINB/protected-attributes", json={
    "community_category": "Prefer not to disclose", "disability_status": "No", "consent_given": True,
})

results = {r["candidate_id"]: r for r in c.get("/rank?job_id=job_001").json()["results"]}
a_res, b_res = results.get("CTWINA"), results.get("CTWINB")
check("both twins are ranked", a_res is not None and b_res is not None)

if a_res and b_res:
    for field in ("skill_score", "assessment_score", "exp_score", "final_score"):
        check(f"twins share an identical {field}", a_res[field] == b_res[field],
              (a_res[field], b_res[field]))
    check("twins are adjacent in the ranking", abs(a_res["rank"] - b_res["rank"]) == 1,
          (a_res["rank"], b_res["rank"]))
    check("twins have identical matched skills", a_res["matched_skills"] == b_res["matched_skills"])
    check("twins have identical missing skills", a_res["missing_skills"] == b_res["missing_skills"])

ev_a = c.get("/candidate/CTWINA/evidence").json()
ev_b = c.get("/candidate/CTWINB/evidence").json()
check("twins have identical decision-logic components",
      ev_a["decision_logic"]["components"] == ev_b["decision_logic"]["components"],
      (ev_a["decision_logic"]["components"], ev_b["decision_logic"]["components"]))
check("twins have identical semantic evidence states",
      [m["state"] for m in ev_a["ai_evidence"]["semantic_matches"]]
      == [m["state"] for m in ev_b["ai_evidence"]["semantic_matches"]])
check("50/30/20 weights unchanged",
      ev_a["decision_logic"]["weights"] == {"resume_skill_evidence": 0.5,
                                            "technical_assessment": 0.3,
                                            "relevant_experience": 0.2},
      ev_a["decision_logic"]["weights"])

xr_a = c.get("/xray/CTWINA").json()
xr_b = c.get("/xray/CTWINB").json()
check("twins have identical x-ray baseline scores",
      xr_a["baseline_score"] == xr_b["baseline_score"], (xr_a["baseline_score"], xr_b["baseline_score"]))

# ---------------------------------------------------------------------------
# Endpoint behaviour: consent, non-disclosure, system-controlled verification
# ---------------------------------------------------------------------------
r = c.post("/candidate/CTWINB/protected-attributes", json={
    "community_category": "SC", "consent_given": False})
check("declaring without consent is refused", r.status_code == 400, r.status_code)
check("refusal explains the alternative",
      "Prefer not to disclose" in r.json().get("detail", ""), r.json().get("detail"))

r = c.post("/candidate/CTWINB/protected-attributes", json={
    "community_category": "Prefer not to disclose",
    "disability_status": "Prefer not to disclose", "consent_given": False})
check("'Prefer not to disclose' needs no consent", r.status_code == 200, r.status_code)
check("no certificate means 'Not provided'",
      r.json()["verification_status"] == "Not provided", r.json()["verification_status"])

r = c.post("/candidate/CTWINB/protected-attributes", json={
    "community_category": "SC", "community_certificate_ref": "cert_x",
    "consent_given": True, "verification_status": "Verified"})
check("a certificate reference yields 'Pending'",
      r.json()["verification_status"] == "Pending", r.json()["verification_status"])
check("a candidate cannot set 'Verified' themselves",
      c.get("/candidate/CTWINB/protected-attributes").json()["attributes"]["verification_status"] == "Pending")

r = c.post("/candidate/CTWINB/protected-attributes", json={
    "community_category": "NOT_A_CATEGORY", "consent_given": True})
check("an invalid community category is rejected", r.status_code == 422, r.status_code)
r = c.post("/candidate/CTWINB/protected-attributes", json={
    "disability_percentage": 140, "consent_given": True})
check("an out-of-range percentage is rejected", r.status_code == 422, r.status_code)
r = c.post("/candidate/NOPE/protected-attributes", json={"consent_given": False})
check("unknown candidate is 404", r.status_code == 404, r.status_code)

r = c.get("/candidate/C09/protected-attributes")
check("undeclared candidate reads back cleanly",
      r.status_code == 200 and r.json()["declared"] is False, r.status_code)

# Storage isolation: the protected table holds them, candidate_core does not.
conn = api.get_conn()
cols = {row["name"] for row in conn.execute("PRAGMA table_info(candidate_core)")}
check("candidate_core has no protected columns", not (cols & pa.PROTECTED_FIELDS), cols & pa.PROTECTED_FIELDS)
prot_cols = {row["name"] for row in conn.execute("PRAGMA table_info(candidate_protected_attributes)")}
check("protected table has every protected column", pa.PROTECTED_FIELDS <= prot_cols,
      pa.PROTECTED_FIELDS - prot_cols)
idx = {row["name"] for row in conn.execute("PRAGMA index_list(candidate_protected_attributes)")}
check("indexes exist on community and disability",
      {"idx_protected_community", "idx_protected_disability"} <= idx, idx)
stored = conn.execute(
    "SELECT COUNT(*) FROM candidate_protected_attributes WHERE candidate_id = 'CTWINA'").fetchone()[0]
check("declaration is stored in the separate table", stored == 1, stored)
conn.close()

# Reset must not leave a declaration behind for a reused candidate ID.
c.post("/reset")
c.post("/seed-sample")
check("reset clears declarations (IDs are reused)",
      c.get("/candidate/C01/protected-attributes").json()["declared"] is False)

TOTAL = 72
print("\n%d checks, %d failed" % (TOTAL, len(fails)))
if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL CHECKS PASSED")
