"""
Regression tests for data lifecycle bugs found in the project audit.

1. Reset / Load Demo must clear ALL per-candidate history. Candidate IDs are
   reused (C01..C20) on every seed, so any table left behind silently attaches
   an old candidate's consent, LinkedIn sign-in, verification events, documents,
   re-analysis history or selection decision to a brand-new candidate.
2. Re-analysis must not store literal "\\n" text, drop existing evidence, or
   store the analyzer's generic placeholder projects as if they were evidence.

Runs against a throwaway SQLite DB; never touches clearhire.db.

    python tests/test_data_reset.py
"""

# Pre-auth authorization (Phase 3A.1): privileged operations -- identity reveal,
# protected-attribute reads and destructive demo operations -- are restricted to
# loopback callers by default, and Starlette's in-process test transport is not a
# loopback peer. This suite opts in explicitly rather than the product carrying a
# test bypass. tests/test_preauth_authorization.py covers the refusal behaviour.
import os as _os
_os.environ["GLASSBOX_PREAUTH_ACCESS"] = "open"
import sys, json, tempfile, pathlib

tmp = pathlib.Path(tempfile.mkdtemp()) / "reset.db"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import api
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


def count(table):
    conn = api.get_conn()
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    except Exception:
        return 0
    finally:
        conn.close()


def dirty_up():
    """Create history of every kind for C01, the way a real session would."""
    c.post("/seed-sample")
    c.post("/candidate/selection/toggle", json={"candidate_id": "C01", "job_id": "job_001"})
    rid = c.post("/verification/request", json={"candidate_id": "C01", "job_id": "job_001"}).json()["verification_id"]
    c.post(f"/verification/{rid}/consent", json={"consent": True})
    c.post(f"/verification/{rid}/linkedin/connect?name=Ada&email=ada@example.com")
    c.post(f"/verification/{rid}/document?filename=letter.pdf&document_type=Experience%20Letter")
    c.post("/candidate/C01/reanalyze")
    c.get("/candidate/C01/conflicts?job_id=job_001")  # creates evidence_conflicts lazily
    return rid


HISTORY = ["candidate_selection", "verification_requests", "verification_audit_events",
           "linkedin_verifications", "supporting_documents", "ai_reanalysis_audit"]

# --- precondition: history really exists ----------------------------------
dirty_up()
for t in HISTORY:
    check(f"precondition: {t} has rows", count(t) > 0, count(t))

# --- Load Demo must not carry history onto the reseeded C01 ---------------
c.post("/seed-sample")
for t in HISTORY:
    check(f"Load Demo clears {t}", count(t) == 0, count(t))
check("Load Demo recreates candidates", count("candidate_core") == 20, count("candidate_core"))

v = c.get("/verification/C01?job_id=job_001").json()
check("reseeded C01 has no inherited verification", v.get("status") == "Not Requested", v.get("status"))
sel = c.get("/job/job_001/selections").json().get("selections", [])
check("reseeded job has no inherited selections", sel == [], sel)

# --- Reset must clear everything too --------------------------------------
dirty_up()
c.post("/reset")
for t in HISTORY + ["candidate_core", "candidate_audit", "job_openings", "override_events", "candidate_timeline"]:
    check(f"Reset clears {t}", count(t) == 0, count(t))

# Reset on a DB where lazily-created tables don't exist yet must not crash.
fresh = pathlib.Path(tempfile.mkdtemp()) / "fresh.db"
api.DB_PATH = fresh
api.init_db()
r = c.post("/reset")
check("Reset works before lazy tables exist", r.status_code == 200, r.status_code)
r = c.post("/seed-sample")
check("Load Demo works before lazy tables exist", r.status_code == 200, r.status_code)

# --- Re-analysis evidence integrity ---------------------------------------
LIT = "\\" + "n"
PLACEHOLDERS = {"Designed distributed microservices and RESTful APIs.",
                "Implemented asynchronous background job processing and database optimization."}


def snippets(cid):
    conn = api.get_conn()
    row = conn.execute("SELECT evidence_snippets FROM candidate_core WHERE id = ?", (cid,)).fetchone()
    conn.close()
    return json.loads(row[0])


lost = fabricated = escaped = 0
for i in range(1, 21):
    cid = f"C{i:02d}"
    before = snippets(cid)
    c.post(f"/candidate/{cid}/reanalyze")
    c.post(f"/candidate/{cid}/reanalyze")
    after = snippets(cid)
    lost += sum(1 for s in before if s not in after)
    fabricated += sum(1 for s in after if s in PLACEHOLDERS and s not in before)
    escaped += sum(1 for s in after if LIT in s or "\n" in s)
check("re-analysis never drops existing evidence", lost == 0, lost)
check("re-analysis never stores placeholder evidence", fabricated == 0, fabricated)
check("re-analysis never stores literal or real newlines", escaped == 0, escaped)

h = api._clean_evidence_snippets
check("cleaner leaves clean input unchanged", h(["a b c", "d e f"]) == ["a b c", "d e f"])
corrupted = LIT + "Projects and technical experience:" + LIT + "- 6+ years X" + LIT + "- Built Y"
check("cleaner repairs the corrupted form", h([corrupted]) == ["6+ years X", "Built Y"], h([corrupted]))

TOTAL = 33
print("\n%d checks, %d failed" % (TOTAL, len(fails)))
if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL CHECKS PASSED")
