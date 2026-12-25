"""
Tests for the Parsing Integrity Check.

Covers each flag condition (empty/short, error markers, low alpha ratio,
repetitive junk), that clean resumes are NOT flagged, and the end-to-end
behaviour of both upload paths: the candidate is still created, the timeline
event is written, the response carries the flag, and bulk reports a batch count.

Runs against a throwaway SQLite DB; never touches clearhire.db.

    python tests/test_parsing_integrity.py
"""
import os, sys, io as _io, json, tempfile, pathlib

tmp = pathlib.Path(tempfile.mkdtemp()) / "parsing.db"
# tests/ lives one level below the app root, where api.py is.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import api
from fastapi.testclient import TestClient

api.DB_PATH = tmp
api.init_db()
c = TestClient(api.app)

fails = []


def check(label, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + label + (("  -> " + str(detail)) if detail else ""))
    if not cond:
        fails.append(label)


cpi = api.check_parsing_integrity

GOOD = (
    "Jane Doe. Senior Backend Engineer with 6 years of professional experience "
    "building distributed systems in Python and FastAPI. Designed and shipped a "
    "real-time ingestion pipeline on AWS using Docker and Kubernetes. Strong SQL "
    "and PostgreSQL modelling background, plus React on the frontend."
)

# --- clean input is not flagged -------------------------------------------
r = cpi(GOOD, "jane.pdf")
check("clean resume -> OK", r["status"] == "OK", r)
check("clean resume -> no reasons", r["reasons"] == [])
check("clean resume alpha_ratio high", r["alpha_ratio"] > 0.7, r["alpha_ratio"])
check("returns char_count", r["char_count"] == len(GOOD.strip()))
check("returns filename", r["filename"] == "jane.pdf")

# --- (a) empty / too short -------------------------------------------------
r = cpi("", "empty.pdf")
check("empty -> LOW_CONFIDENCE", r["status"] == "LOW_CONFIDENCE")
check("empty -> 'No text' reason", any("No text" in x for x in r["reasons"]), r["reasons"])
check("empty -> char_count 0", r["char_count"] == 0)
check("empty -> alpha_ratio 0 (no div by zero)", r["alpha_ratio"] == 0.0)

r = cpi("   \n\t  ", "whitespace.pdf")
check("whitespace-only -> LOW_CONFIDENCE", r["status"] == "LOW_CONFIDENCE", r["reasons"])

r = cpi("Jane Doe, Engineer", "short.pdf")
check("under 50 chars -> LOW_CONFIDENCE", r["status"] == "LOW_CONFIDENCE")
check("short -> reason names the count", "18 characters" in " ".join(r["reasons"]), r["reasons"])

r = cpi("A" * 49, "edge49.pdf")
check("49 chars -> flagged", r["status"] == "LOW_CONFIDENCE")
r = cpi(GOOD[:60], "edge60.pdf")
check("60 chars of prose -> OK", r["status"] == "OK", r["reasons"])

# --- (b) error markers -----------------------------------------------------
for marker in ("PDF parsing notice: cannot open broken document",
               "Error reading PDF: code=2 format error"):
    r = cpi(marker, "broken.pdf")
    check("error marker flagged: " + marker[:22],
          r["status"] == "LOW_CONFIDENCE" and any("parser error" in x for x in r["reasons"]),
          r["reasons"])

# A long error message must still be caught (not saved by the length check).
long_err = "PDF parsing notice: " + ("something went badly wrong in the document. " * 5)
r = cpi(long_err, "broken2.pdf")
check("long error marker still flagged", r["status"] == "LOW_CONFIDENCE", r["reasons"])
check("long error marker -> parser-error reason",
      any("parser error" in x for x in r["reasons"]), r["reasons"])

# A resume merely *mentioning* the phrase mid-text must NOT be flagged.
r = cpi(GOOD + " I once debugged a PDF parsing notice: in production.", "mentions.pdf")
check("marker mid-text NOT flagged (startswith only)", r["status"] == "OK", r["reasons"])

# --- (c) low alphabetic ratio ---------------------------------------------
garbled = "%&*#@!" * 40
r = cpi(garbled, "garbled.pdf")
check("binary junk -> LOW_CONFIDENCE", r["status"] == "LOW_CONFIDENCE")
check("binary junk -> letters reason", any("letters" in x for x in r["reasons"]), r["reasons"])
check("binary junk alpha_ratio 0", r["alpha_ratio"] == 0.0)

mostly_digits = "1234567890 " * 30 + "abc"
r = cpi(mostly_digits, "digits.pdf")
check("mostly digits -> LOW_CONFIDENCE", r["status"] == "LOW_CONFIDENCE", r["alpha_ratio"])

# --- (d) repetitive junk ---------------------------------------------------
repetitive = "lorem lorem lorem " * 30
r = cpi(repetitive, "repeat.pdf")
check("repetitive -> LOW_CONFIDENCE", r["status"] == "LOW_CONFIDENCE")
check("repetitive -> repetition reason", any("repetitive" in x for x in r["reasons"]), r["reasons"])

# Short but legitimately varied text must not trip the repetition rule.
r = cpi(GOOD, "varied.pdf")
check("varied prose not flagged as repetitive",
      not any("repetitive" in x for x in r["reasons"]), r["reasons"])

# --- robustness ------------------------------------------------------------
r = cpi(None, "none.pdf")
check("None input handled", r["status"] == "LOW_CONFIDENCE" and r["char_count"] == 0, r)
r = cpi("héllo " * 40, "unicode.pdf")
check("unicode letters count as alphabetic", r["alpha_ratio"] > 0.7, r["alpha_ratio"])

# --- end to end: POST /candidate/apply ------------------------------------
api.init_db()


def apply_resume(text, name):
    return c.post("/candidate/apply", data={"name": name, "email": f"{name}@x.com",
                                            "resume_text": text})


r = c.post("/candidate/apply", data={"name": "Clean", "email": "c@x.com", "resume_text": GOOD})
check("apply clean -> 200", r.status_code == 200, r.status_code)
b = r.json()
check("apply clean -> integrity OK", b["parsing_integrity"]["status"] == "OK", b.get("parsing_integrity"))
clean_id = b["candidate_id"]

r = c.post("/candidate/apply", data={"name": "Junk", "email": "j@x.com",
                                     "resume_text": "PDF parsing notice: boom"})
check("apply junk -> still 200 (not blocked)", r.status_code == 200, r.status_code)
b = r.json()
junk_id = b["candidate_id"]
check("apply junk -> LOW_CONFIDENCE in response",
      b["parsing_integrity"]["status"] == "LOW_CONFIDENCE", b.get("parsing_integrity"))
check("apply junk -> reasons present", len(b["parsing_integrity"]["reasons"]) > 0)
check("apply junk -> candidate still created", bool(junk_id), junk_id)

conn = api.get_conn()
row = conn.execute("SELECT * FROM candidate_core WHERE id = ?", (junk_id,)).fetchone()
check("junk persisted status", row["parsing_integrity_status"] == "LOW_CONFIDENCE",
      row["parsing_integrity_status"])
check("junk persisted reasons as JSON", isinstance(json.loads(row["parsing_integrity_reasons"]), list))
clean_row = conn.execute("SELECT * FROM candidate_core WHERE id = ?", (clean_id,)).fetchone()
check("clean persisted status OK", clean_row["parsing_integrity_status"] == "OK")

tl = conn.execute(
    "SELECT * FROM candidate_timeline WHERE candidate_id = ? AND step_name = 'Parsing Integrity Warning'",
    (junk_id,)
).fetchall()
check("junk -> timeline event written", len(tl) == 1, len(tl))
check("timeline status is 'Flagged'", tl and tl[0]["status"] == "Flagged", tl[0]["status"] if tl else None)
check("timeline description lists reasons", tl and len(tl[0]["description"]) > 10)

tl_clean = conn.execute(
    "SELECT * FROM candidate_timeline WHERE candidate_id = ? AND step_name = 'Parsing Integrity Warning'",
    (clean_id,)
).fetchall()
check("clean -> NO timeline warning", len(tl_clean) == 0, len(tl_clean))
conn.close()

# --- end to end: POST /candidates/bulk ------------------------------------
files = [
    ("files", ("good_one.txt", GOOD.encode(), "text/plain")),
    ("files", ("good_two.txt", GOOD.encode(), "text/plain")),
    ("files", ("junk_one.txt", ("%&*#@!" * 40).encode(), "text/plain")),
    ("files", ("empty_one.txt", b"", "text/plain")),
]
r = c.post("/candidates/bulk", files=files)
check("bulk -> 200", r.status_code == 200, r.status_code)
b = r.json()
check("bulk added_count = 4", b["added_count"] == 4, b.get("added_count"))
check("bulk flagged_count = 2", b["flagged_count"] == 2, b.get("flagged_count"))
check("bulk legacy added_candidates kept", b["added_candidates"] == 4)
check("bulk flagged_candidates lists filenames",
      sorted(x["filename"] for x in b["flagged_candidates"]) == ["empty_one.txt", "junk_one.txt"],
      [x["filename"] for x in b["flagged_candidates"]])
check("bulk flagged entries carry reasons",
      all(len(x["reasons"]) > 0 for x in b["flagged_candidates"]))

conn = api.get_conn()
n_flagged = conn.execute(
    "SELECT COUNT(*) c FROM candidate_core WHERE parsing_integrity_status = 'LOW_CONFIDENCE'"
).fetchone()["c"]
check("bulk persisted 2 more flags (3 total incl. apply)", n_flagged == 3, n_flagged)
bulk_tl = conn.execute(
    "SELECT COUNT(*) c FROM candidate_timeline WHERE step_name = 'Parsing Integrity Warning'"
).fetchone()["c"]
check("bulk wrote timeline events (3 total)", bulk_tl == 3, bulk_tl)
conn.close()

# --- read path: loader exposes the flag, engine input untouched ------------
recs = api.load_candidate_records_dict()
check("loader exposes parsing_integrity_status",
      all("parsing_integrity_status" in v for v in recs.values()))
check("loader exposes reasons as list",
      all(isinstance(v["parsing_integrity_reasons"], list) for v in recs.values()))
check("loader marks the junk candidate",
      recs[junk_id]["parsing_integrity_status"] == "LOW_CONFIDENCE")
check("loader marks the clean candidate OK",
      recs[clean_id]["parsing_integrity_status"] == "OK")

# The engine loader must be unchanged: Candidate objects carry no integrity field.
cands = api.load_candidates_from_db()
check("engine Candidate objects have no integrity field",
      cands and not hasattr(cands[0], "parsing_integrity_status"))

TOTAL = 50
print("\n%d checks, %d failed" % (TOTAL, len(fails)))
if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL CHECKS PASSED")
