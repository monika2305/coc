"""
Tests for GET /job/{job_id}/audit-report (PDF + CSV export).

Covers compilation across candidate_timeline / override_events /
verification_requests / verification_audit_events / candidate_selection,
the reuse of engine.override_bias_test(), download headers, CSV structure,
real PDF rendering (bytes are reopened and their text read back), the
"Confirmed" wording convention, and HTML-injection safety of free text.

Runs against a throwaway SQLite DB; never touches clearhire.db.

    python tests/test_audit_report.py
"""

# Pre-auth authorization (Phase 3A.1): privileged operations -- identity reveal,
# protected-attribute reads and destructive demo operations -- are restricted to
# loopback callers by default, and Starlette's in-process test transport is not a
# loopback peer. This suite opts in explicitly rather than the product carrying a
# test bypass. tests/test_preauth_authorization.py covers the refusal behaviour.
import os as _os
_os.environ["GLASSBOX_PREAUTH_ACCESS"] = "open"
import os, sys, csv, io, json, tempfile, pathlib

tmp = pathlib.Path(tempfile.mkdtemp()) / "audit.db"
# tests/ lives one level below the app root, where api.py is.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import api
import engine
import pymupdf
from fastapi.testclient import TestClient

api.DB_PATH = tmp
api.init_db()
c = TestClient(api.app)

fails = []


def check(label, cond, detail=""):
    # Windows consoles default to cp1252; detail strings can carry a BOM or other
    # non-encodable bytes, so render them ASCII-safe rather than crashing the run.
    line = ("PASS  " if cond else "FAIL  ") + label + (("  -> " + str(detail)) if detail else "")
    print(line.encode("ascii", "backslashreplace").decode("ascii"))
    if not cond:
        fails.append(label)


# --- empty job: must not crash --------------------------------------------
r = c.get("/job/job_001/audit-report?format=csv")
check("empty job csv -> 200", r.status_code == 200, r.status_code)
check("empty job csv has header row", "candidate_id" in r.text, r.text[:60])

r = c.get("/job/job_001/audit-report")
check("empty job pdf -> 200", r.status_code == 200, r.status_code)
check("empty job pdf is a real PDF", r.content[:5] == b"%PDF-", r.content[:8])

# --- seed a populated job with audit history ------------------------------
c.post("/seed-sample")
ranked = c.get("/rank/job_001").json()["results"]
cids = [x["candidate_id"] for x in ranked]
check("seeded candidates exist", len(cids) > 4, len(cids))

conn = api.get_conn()
cur = conn.cursor()
# Two proxy groups with enough events for Fisher's exact test.
for i, cid in enumerate(cids[:8]):
    group = "has_gap" if i % 2 == 0 else "no_gap"
    recruiter = 0 if i % 2 == 0 else 1  # group A overridden, group B concurred
    cur.execute(
        "INSERT INTO override_events (candidate_id, job_id, ai_rank, ai_recommended, "
        "recruiter_decision, proxy_group, reason, revealed_at_decision) VALUES (?,?,?,?,?,?,?,?)",
        (cid, "job_001", i + 1, 1, recruiter, group,
         'Reason with "quotes", a comma, and <b>markup</b>', 0)
    )
# A verification request with consent + a confirmed LinkedIn sign-in.
cur.execute(
    "INSERT INTO verification_requests (candidate_id, job_id, status, requested_at, "
    "consent_status, consent_timestamp) VALUES (?,?,?,CURRENT_TIMESTAMP,?,CURRENT_TIMESTAMP)",
    (cids[0], "job_001", "LinkedIn Connected", "Granted")
)
vrid = cur.lastrowid
cur.execute(
    "INSERT INTO linkedin_verifications (verification_request_id, candidate_id, provider, "
    "identity_status, name, email) VALUES (?,?,'LinkedIn','Verified','Ada L','ada@example.com')",
    (vrid, cids[0])
)
cur.execute(
    "INSERT INTO verification_audit_events (verification_request_id, event_type, actor, metadata) "
    "VALUES (?,?,?,?)", (vrid, "Consent Granted", "Candidate", "{}")
)
cur.execute(
    "INSERT INTO candidate_selection (job_id, candidate_id, status, identity_revealed_at, final_decision) "
    "VALUES (?,?,?,CURRENT_TIMESTAMP,?)", ("job_001", cids[0], "SELECTED", "FINAL_INTERVIEW")
)
cur.execute("UPDATE candidate_audit SET identity_revealed = 1 WHERE candidate_id = ?", (cids[0],))
conn.commit()
conn.close()

# --- compiled JSON (preview) -----------------------------------------------
rep = c.get("/job/job_001/audit-report/preview").json()
check("preview -> job_title present", bool(rep.get("job_title")), rep.get("job_title"))
check("preview -> disclaimer verbatim",
      rep["disclaimer"] == ("This report contains audit signals for human review. Statistical "
                            "disparities and evidence flags are not proof of discrimination or misconduct."),
      rep["disclaimer"])
check("preview -> candidates compiled", len(rep["candidates"]) == len(cids), len(rep["candidates"]))

summary = rep["summary"]
check("summary total_candidates", summary["total_candidates"] == len(cids), summary["total_candidates"])
check("summary counts override events", summary["total_override_events"] == 8, summary["total_override_events"])
check("summary counts actual overrides (4 of 8)", summary["overrides_occurred"] == 4, summary["overrides_occurred"])
check("summary counts revealed identities", summary["identities_revealed"] == 1, summary["identities_revealed"])
check("summary counts verifications", summary["verifications_requested"] == 1, summary["verifications_requested"])
check("summary counts linkedin confirmed", summary["linkedin_confirmed"] == 1, summary["linkedin_confirmed"])
check("summary lists proxy groups", summary["proxy_groups_observed"] == ["has_gap", "no_gap"],
      summary["proxy_groups_observed"])

# --- bias test reuses engine.override_bias_test ---------------------------
bt = rep.get("bias_test")
check("bias_test ran with 2 proxy groups", bt is not None)
check("bias_test has flag", bool(bt and bt.get("flag")), bt.get("flag") if bt else None)
check("bias_test has interpretation", bool(bt and bt.get("interpretation")))
check("bias_test compares the two seeded groups",
      bt and {bt["group_a"], bt["group_b"]} == {"has_gap", "no_gap"},
      (bt.get("group_a"), bt.get("group_b")) if bt else None)

# Confirm it is literally the engine function, not a reimplementation.
called = {"n": 0}
_real = api.override_bias_test


def spy(events, a, b):
    called["n"] += 1
    return _real(events, a, b)


api.override_bias_test = spy
c.get("/job/job_001/audit-report/preview")
api.override_bias_test = _real
check("engine.override_bias_test is the function used", called["n"] == 1, called["n"])

# --- per-candidate compilation --------------------------------------------
first = [x for x in rep["candidates"] if x["candidate_id"] == cids[0]][0]
check("candidate has timeline entries", len(first["timeline"]) > 0, len(first["timeline"]))
check("timeline ordered by created_at",
      [t["created_at"] for t in first["timeline"]] == sorted(t["created_at"] for t in first["timeline"]))
check("candidate has override records", len(first["overrides"]) == 1, len(first["overrides"]))
check("override carries proxy_group", first["overrides"][0]["proxy_group"] == "has_gap")
check("override carries reason", "quotes" in first["overrides"][0]["reason"])
check("override is_override computed", first["overrides"][0]["is_override"] is True)
check("verification requested", first["verification"]["requested"] is True)
check("consent_status carried", first["verification"]["consent_status"] == "Granted")
check("verification events carried", len(first["verification"]["events"]) >= 1)
check("identity_revealed true", first["identity_revealed"] is True)
check("identity_revealed_at present", bool(first["identity_revealed_at"]))
check("final_decision carried", first["final_decision"] == "FINAL_INTERVIEW")
check("ranking fields reused", isinstance(first["final_score"], (int, float)) and first["rank"] is not None)

# --- wording convention: Confirmed, never Verified -------------------------
check("linkedin_signin says 'Confirmed'", first["verification"]["linkedin_signin"] == "Confirmed",
      first["verification"]["linkedin_signin"])
no_li = [x for x in rep["candidates"] if not x["verification"]["requested"]][0]
check("unrequested says 'Not confirmed'", no_li["verification"]["linkedin_signin"] == "Not confirmed",
      no_li["verification"]["linkedin_signin"])

# --- CSV -------------------------------------------------------------------
r = c.get("/job/job_001/audit-report?format=csv")
check("csv -> 200", r.status_code == 200, r.status_code)
check("csv content-type", r.headers["content-type"].startswith("text/csv"), r.headers.get("content-type"))
cd = r.headers.get("content-disposition", "")
check("csv content-disposition attachment", cd.startswith("attachment;"), cd)
check("csv filename pattern", "glassbox-audit-job_001-" in cd and cd.endswith('.csv"'), cd)

text = r.content.decode("utf-8-sig")
rows = list(csv.reader(io.StringIO(text)))
check("csv header row correct",
      rows[0][:4] == ["candidate_id", "blind_label", "rank", "final_score"], rows[0][:4])
check("csv one row per candidate", len(rows) - 1 == len(cids), len(rows) - 1)
check("csv every row has full column count",
      all(len(row) == len(rows[0]) for row in rows), sorted({len(row) for row in rows}))

hdr = rows[0]
row0 = dict(zip(hdr, rows[1]))
check("csv override_occurred is Y/N", row0["override_occurred"] in ("Y", "N"), row0["override_occurred"])
check("csv identity_revealed is Y/N", row0["identity_revealed"] in ("Y", "N"))
check("csv carries linkedin_signin wording",
      set(dict(zip(hdr, r_))["linkedin_signin"] for r_ in rows[1:]) <= {"Confirmed", "Not confirmed"},
      set(dict(zip(hdr, r_))["linkedin_signin"] for r_ in rows[1:]))
check("csv embedded comma/quote survives round-trip",
      any('quotes' in dict(zip(hdr, r_))["override_reason"] for r_ in rows[1:]))
check("csv has UTF-8 BOM for Excel", r.content[:3] == b"\xef\xbb\xbf", r.content[:3])

# --- PDF -------------------------------------------------------------------
r = c.get("/job/job_001/audit-report?format=pdf")
check("pdf -> 200", r.status_code == 200, r.status_code)
check("pdf content-type", r.headers["content-type"] == "application/pdf", r.headers.get("content-type"))
cd = r.headers.get("content-disposition", "")
check("pdf content-disposition attachment", cd.startswith("attachment;"), cd)
check("pdf filename pattern", "glassbox-audit-job_001-" in cd and cd.endswith('.pdf"'), cd)
check("pdf magic bytes", r.content[:5] == b"%PDF-", r.content[:8])
check("pdf is non-trivial in size", len(r.content) > 5000, len(r.content))

doc = pymupdf.open(stream=r.content, filetype="pdf")
check("pdf opens and paginates", doc.page_count >= 1, doc.page_count)
_raw = "".join(doc[i].get_text() for i in range(doc.page_count))


def norm(t):
    """Normalise extracted PDF text for substring assertions.

    The embedded font emits typographic ligatures (fi -> U+FB01), and extraction
    inserts newlines at line-wrap points, so raw substring matching is brittle.
    Neither affects what a reader sees.
    """
    import re as _re
    for lig, plain in (("ﬁ", "fi"), ("ﬂ", "fl"), ("ﬀ", "ff")):
        t = t.replace(lig, plain)
    return _re.sub(r"\s+", " ", t)


full = norm(_raw)
check("pdf has title", "GlassBox Audit Report" in full)
check("pdf cover has disclaimer",
      "not proof of discrimination or misconduct" in full, full[:200])
check("pdf has summary section", "Summary" in full and "Total candidates" in full)
check("pdf has disparity section", "Override Disparity Test" in full)
check("pdf has per-candidate section", "Candidate Audit Trail" in full)
check("pdf includes a blind label", any(x["blind_label"] in full for x in rep["candidates"]))
check("pdf includes timeline steps", "Resume Submitted" in full or "Identity Masked" in full)
check("pdf says Confirmed not Verified for linkedin",
      "LinkedIn sign-in: Confirmed" in full, [l for l in full.splitlines() if "LinkedIn sign-in" in l][:2])

# --- HTML injection safety -------------------------------------------------
# The seeded reason contains <b>markup</b>; it must be escaped, not rendered.
html = api._audit_report_html(api._compile_audit_report("job_001"))
check("free text is HTML-escaped in the report source",
      "&lt;b&gt;markup&lt;/b&gt;" in html, "<b>markup</b>" in html)
check("raw markup not present in report source",
      "a <b>markup</b>" not in html)

# --- bad format ------------------------------------------------------------
r = c.get("/job/job_001/audit-report?format=docx")
check("invalid format -> 400", r.status_code == 400, r.status_code)

# --- no new dependency -----------------------------------------------------
reqs = pathlib.Path(__file__).resolve().parent.parent / "requirements.txt"
body = reqs.read_text(encoding="utf-8").lower()
check("no reportlab added to requirements.txt", "reportlab" not in body)
check("pymupdf still declared", "pymupdf" in body)

# ---------------------------------------------------------------------------
# REGRESSION: POST /override-audit must survive a real Fisher's exact test.
#
# override_bias_test() returns is_significant as a numpy.bool_ (scipy comparison
# result). FastAPI's encoder raises ValueError on it, so this endpoint 500'd on
# every call that got PAST the insufficient-data early return. Only the trivial
# insufficient-data path had ever been exercised, which is why it looked fine.
#
# The override_events seeded above already clear the engine's threshold
# (>= 2 events per group, >= 4 total) across has_gap / no_gap.
# ---------------------------------------------------------------------------
import numpy as _np

# Precondition: confirm the engine really does hand back a numpy scalar here,
# so this test keeps its teeth if a future scipy/engine change alters the types.
_conn = api.get_conn()
_rows = _conn.execute("SELECT * FROM override_events").fetchall()
_conn.close()
_events = [
    engine.OverrideEvent(
        candidate_id=r["candidate_id"], ai_rank=r["ai_rank"],
        ai_recommended=bool(r["ai_recommended"]), recruiter_decision=bool(r["recruiter_decision"]),
        proxy_group=r["proxy_group"], reason=r["reason"] or "",
        revealed_at_decision=bool(r["revealed_at_decision"]),
    ) for r in _rows
]
_raw = engine.override_bias_test(_events, "has_gap", "no_gap")
check("engine reaches the real test (not insufficient data)",
      _raw.get("flag") != "INSUFFICIENT DATA", _raw.get("flag"))
check("engine result carries at least one numpy scalar (the thing that broke it)",
      any(isinstance(v, _np.generic) for v in _raw.values()),
      {k: type(v).__name__ for k, v in _raw.items() if isinstance(v, _np.generic)})

# The endpoint itself.
r = c.post("/override-audit", json={"proxy_group_a": "has_gap", "proxy_group_b": "no_gap"})
check("POST /override-audit -> 200 (was 500)", r.status_code == 200, r.status_code)

body = r.json()
check("override-audit returns valid JSON body", isinstance(body, dict))
check("override-audit did NOT take the insufficient-data path",
      body.get("insufficient_data") is False, body.get("insufficient_data"))
check("override-audit flag is a real verdict",
      body.get("flag") and body["flag"] != "INSUFFICIENT DATA", body.get("flag"))

pv = body.get("p_value")
check("p_value is present and not None", pv is not None, pv)
check("p_value is a plain Python number", isinstance(pv, (int, float)) and not isinstance(pv, bool), type(pv).__name__)
check("p_value in [0,1]", 0.0 <= float(pv) <= 1.0, pv)

orv = body.get("odds_ratio")
check("odds_ratio present and not None", orv is not None, orv)
# The engine reports an unbounded ratio as a descriptive string; both forms are valid.
check("odds_ratio is a number or the engine's unbounded marker",
      isinstance(orv, (int, float)) or isinstance(orv, str), type(orv).__name__)

check("is_significant is a plain Python bool",
      isinstance(body.get("is_significant"), bool), type(body.get("is_significant")).__name__)
check("contingency_table survived coercion", isinstance(body.get("contingency_table"), dict))
check("contingency_table values are plain ints",
      all(isinstance(v, int) and not isinstance(v, bool) for v in body["contingency_table"].values()),
      {k: type(v).__name__ for k, v in body["contingency_table"].items()})
check("interpretation text carried through", bool(body.get("interpretation")))

# No numpy types anywhere in the serialised payload.
def _has_numpy(v):
    if isinstance(v, dict):
        return any(_has_numpy(x) for x in v.values())
    if isinstance(v, (list, tuple)):
        return any(_has_numpy(x) for x in v)
    return isinstance(v, _np.generic)


check("no numpy scalars survive anywhere in the response", not _has_numpy(body))

# The insufficient-data path must still behave as before.
r = c.post("/override-audit", json={"proxy_group_a": "tier1", "proxy_group_b": "tier3"})
check("insufficient-data path still 200", r.status_code == 200, r.status_code)
check("insufficient-data path still flags itself",
      r.json().get("insufficient_data") is True, r.json().get("insufficient_data"))
check("insufficient-data path still returns p_value None",
      r.json().get("p_value") is None, r.json().get("p_value"))

# engine.py must not have been modified to achieve any of this.
_engine_src = (pathlib.Path(__file__).resolve().parent.parent / "engine.py").read_text(encoding="utf-8")
check("engine.py contains no _json_safe / numpy coercion", "_json_safe" not in _engine_src)

TOTAL = 84
print("\n%d checks, %d failed" % (TOTAL, len(fails)))
if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL CHECKS PASSED")
