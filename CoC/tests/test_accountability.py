"""Who acted, can the record be trusted, and is anything made up?

Run:  python tests/test_accountability.py
"""
import io
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
os.environ.pop("GLASSBOX_PREAUTH_ACCESS", None)

import actors  # noqa: E402
import api  # noqa: E402
import explanation  # noqa: E402
import fairness  # noqa: E402
import repositories  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from resume_dates import stated_years, years_from_dates  # noqa: E402

checks = failures = 0


def check(label, ok, detail=""):
    global checks, failures
    checks += 1
    if not ok:
        failures += 1
    print("%s  %s%s" % ("PASS" if ok else "FAIL", label, "" if ok else "  -> %r" % (detail,)))


api.DB_PATH = Path(tempfile.mkdtemp()) / "accountability.db"
api.init_db()
local = TestClient(api.app, client=("127.0.0.1", 40001))
remote = TestClient(api.app, client=("203.0.113.9", 40002))
CTX = api.default_org_context()


def sql(query, params=(), write=False):
    conn = api.get_conn()
    try:
        rows = conn.execute(query, params).fetchall()
        if write:
            conn.commit()
        return rows
    finally:
        conn.close()


def named(name):
    return {"X-GlassBox-Actor": quote(name)}


def verify(**params):
    return local.get("/audit-ledger/verify", params=params).json()


def last_event(candidate_id):
    return local.get("/candidate/%s/timeline" % candidate_id).json()["timeline"][-1]


assert local.post("/seed-sample").status_code == 200

print("\n== A. actors")
local.post("/candidate/C03/reveal", headers=named("Monika M"))
check("A1 a named HR user is recorded, marked self-declared",
      last_event("C03")["actor"] == "Monika M (self-declared)", last_event("C03"))
local.post("/candidate/C04/reveal")
check("A2 no name means unidentified, not a made-up one", last_event("C04")["actor"] == "Unidentified HR user")
check("A3 a non-Latin name survives", actors.from_header(quote("மிதுனா")).declared_name == "மிதுனா")
check("A4 a name cannot fake its own qualifier",
      actors.from_header(quote("Eve (verified)")).label == "Eve verified (self-declared)")
check("A5 newlines are removed and length is bounded",
      actors.clean_name("a%0Ab") == "a b" and len(actors.clean_name("x" * 500)) == 80)
check("A6 the actor does not leak into the next request", actors.current() is actors.SYSTEM)
seeded = {r["actor"] for r in sql("SELECT DISTINCT actor FROM candidate_timeline WHERE candidate_id = 'C01'")}
check("A7 seeded events belong to the system", seeded == {"System"}, seeded)
r = local.post("/candidate/selection/update-status", headers=named("Asha"),
               json={"job_id": "job_001", "candidate_id": "C05", "status": "SELECTED"})
sel = sql("SELECT selected_by FROM candidate_selection WHERE candidate_id = 'C05'")
check("A8 selections record who made them", sel and sel[0][0] == "Asha (self-declared)", (r.status_code, [tuple(x) for x in sel]))
source = (Path(api.__file__)).read_text(encoding="utf-8")
check("A9 no hardcoded recruiter remains", "HR Recruiter'" not in source and "HR-Recruiter" not in source)
before = sql("SELECT COUNT(*) FROM candidate_timeline")[0][0]
r = local.post("/candidate/NOPE/reveal")
check("A10 revealing a missing candidate records nothing",
      r.status_code == 404 and sql("SELECT COUNT(*) FROM candidate_timeline")[0][0] == before)
check("A11 a name grants no access", remote.get("/candidate/C03/identity", headers=named("Admin")).status_code == 403)

print("\n== B. ledger")
state = verify()
check("B1 intact after normal use", state["intact"] and state["entries"] > 0, state["problems"][:3])
check("B2 every event is sealed", state["unsealed_events"] == 0, state["unsealed_events"])
for verb, query in (("update", "UPDATE audit_ledger SET actor_label = 'x' WHERE seq = 2"),
                    ("delete", "DELETE FROM audit_ledger WHERE seq = 2")):
    try:
        sql(query, write=True)
        blocked = False
    except Exception as e:
        blocked = "append-only" in str(e)
    check("B3 the database refuses to %s an entry" % verb, blocked)

saved = state["head"]
row = dict(sql("SELECT * FROM candidate_timeline WHERE candidate_id = 'C03' ORDER BY id DESC LIMIT 1")[0])


def tamper(query, params, undo, undo_params, expected, label):
    sql(query, params, write=True)
    found = {p["problem"] for p in verify()["problems"]}
    check(label, found == {expected}, found)
    sql(undo, undo_params, write=True)


tamper("UPDATE candidate_timeline SET actor = 'Someone else' WHERE id = ?", (row["id"],),
       "UPDATE candidate_timeline SET actor = ? WHERE id = ?", (row["actor"], row["id"]),
       "EVENT_ALTERED", "B4 changing who acted is detected")
names = ", ".join(row)
tamper("DELETE FROM candidate_timeline WHERE id = ?", (row["id"],),
       "INSERT INTO candidate_timeline (%s) VALUES (%s)" % (names, ", ".join("?" * len(row))), tuple(row.values()),
       "EVENT_REMOVED", "B5 deleting an event is detected")
tamper("INSERT INTO candidate_timeline (id, organization_id, candidate_id, step_name) VALUES (99999, ?, 'C03', 'x')",
       (CTX.organization_id,), "DELETE FROM candidate_timeline WHERE id = 99999", (),
       "EVENT_UNRECORDED", "B6 slipping in an event is detected")
check("B7 intact again once undone", verify()["intact"], verify()["problems"])

local.post("/reset")
local.post("/seed-sample")
state = verify(anchor_seq=saved["seq"], anchor_hash=saved["hash"])
check("B8 a reset is recorded, not mistaken for tampering", state["intact"], state["problems"][:3])
check("B9 an old anchor still matches after a reset", state["anchor"] == "MATCHED")
check("B10 the reset itself is in the ledger",
      any(e["event_type"] == "WORKSPACE_CLEARED" for e in local.get("/audit-ledger?limit=500").json()["entries"]))

# Someone with full database access rebuilds a perfectly consistent chain.
conn = api.get_conn()
conn.execute("DROP TRIGGER audit_ledger_no_delete")
conn.execute("DELETE FROM audit_ledger")
conn.execute("DELETE FROM candidate_timeline")
conn.commit()
for _ in range(saved["seq"] + 2):
    repositories.timeline.log_event(conn, CTX, "C03", "Forged", "Complete", "x")
conn.commit()
conn.close()
check("B11 without an anchor a rebuilt chain looks fine (documented limit)", verify()["intact"])
check("B12 with an anchor the rebuild is caught",
      verify(anchor_seq=saved["seq"], anchor_hash=saved["hash"])["anchor"] == "MISMATCHED")
api.init_db()
local.post("/reset")
local.post("/seed-sample")

conn = api.get_conn()
conn.execute("INSERT INTO organizations (id, name) VALUES ('org_b', 'B')")
repositories.ledger.append(conn, repositories.OrgContext("org_b"), "TEST")
conn.commit()
b = repositories.ledger.list_entries(conn, repositories.OrgContext("org_b"))
conn.close()
check("B13 each organization has its own chain", [e["seq"] for e in b] == [2, 1])
report = local.get("/job/job_001/audit-report/preview").json()
check("B14 the exported report carries the ledger head",
      report["audit_ledger"]["head"] == verify()["head"], report["audit_ledger"])
check("B15 the PDF still renders with it",
      local.get("/job/job_001/audit-report").content[:4] == b"%PDF")

print("\n== C. resume dates")
NOW = datetime(2026, 6, 15)
for label, text, want in (
    ("year range", "Acme 2020 - 2022", 2.0),
    ("named months", "Jan 2020 - Mar 2022", 2.2),
    ("numeric months", "01/2019 - 12/2021", 3.0),
    ("1990s", "Acme 1998 - 2005", 7.0),
    ("present", "Acme 2022 \u2013 present", 4.0),
    ("overlap counted once", "A 2020 - 2024\nB 2021 - 2023", 4.0),
    ("education section ignored", "Education\nAnna Univ 2018 - 2022\nExperience\nAcme 2022 - 2024", 2.0),
    ("degree line ignored", "B.Tech Computer Science 2018 - 2022\nAcme 2022 - 2024", 2.0),
    ("dates under a degree line ignored", "B.Tech in CSE\n2018 - 2022\nAcme 2022 - 2024", 2.0),
    ("phone numbers are not dates", "Phone 555-2010-2015", None),
    ("nothing stated", "I like Python", None),
):
    got = years_from_dates(text, NOW)
    check("C  %s" % label, got == want, got)

for text, want in (("6 years of professional experience", 6.0), ("5+ years of experience", 5.0),
                   ("3.5 yrs exp", 3.5), ("Experience: 4 years", 4.0),
                   ("Experience 2020 - 2022", None), ("Founded 10 years ago", None)):
    check("C  stated: %s" % text, stated_years(text) == want, stated_years(text))

print("\n== D. nothing invented")
blank = api.extract_candidate_from_text("Hello. I enjoy gardening and submitted a poem.", "X1")
check("D1 no skills credited", blank["skills"] == [], blank["skills"])
check("D2 no experience credited", blank["years_experience"] == 0.0)
check("D3 no evidence written", blank["evidence_snippets"] == [], blank["evidence_snippets"])
check("D4 no contact details invented", not (blank["email"] or blank["phone"] or blank["location"]))
check("D5 'submitted' is not MIT", blank["college_tier"] == "unknown", blank["college_tier"])
check("D6 the gaps are reported", len(blank["extraction_gaps"]) == 2)
up = local.post("/candidates/bulk", files={"files": ("r.txt", io.BytesIO(b"Enjoys gardening. Nothing else here at all."), "text/plain")})
flag = up.json().get("flagged_candidates") if up.status_code == 200 else up.text
check("D7 bulk upload flags it for a person", bool(flag), flag)
if flag and up.status_code == 200:
    a = sql("SELECT assessment_score FROM candidate_core WHERE id = ?", (flag[0]["candidate_id"],))
    check("D8 nobody is given an assessment score they did not earn", a[0][0] == 0.0, a[0][0])
big = local.post("/candidates/bulk", files={"files": ("r.txt", io.BytesIO(b"x" * (4 * 1024 * 1024 + 1)), "text/plain")})
check("D9 oversized uploads are refused", big.status_code == 413, big.status_code)

for text, want in (
    ("Built PostgreSQL services on AWS", ["SQL", "Cloud/AWS", "PostgreSQL"]),
    ("Wrote C++, Go and Rust", ["C++", "Go", "Rust"]),
    ("Go to our site. Good to go.", []),
    ("Django and JavaScript", []),
):
    got = api.skills_in(text)
    check("D10 skills in %r" % text, sorted(got) == sorted(want), got)


def analysed(candidate_id, filename):
    """Drive a verification request through to its analysis."""
    pick = {"candidate_id": candidate_id, "job_id": "job_001"}
    local.post("/candidate/selection/update-status", json=dict(pick, status="SELECTED"))
    rid = local.post("/verification/request", json=pick).json()["verification_id"]
    assert local.post("/verification/%s/document" % rid, params={"filename": filename}).status_code == 200
    local.post("/verification/%s/analyze" % rid)
    return local.get("/verification/%s" % candidate_id, params={"job_id": "job_001"}).json()


v = analysed("C05", "letter.pdf")
check("D11 an unread document is never marked verified",
      v["status"] == "Human Review Required" and [c["status"] for c in v["claims"]] == ["NEEDS HUMAN CHECK"], v)
v = analysed("C02", "marcus_vance_experience_letter.pdf")
check("D12 the scripted demo document says it is simulated",
      len(v["claims"]) == 4 and all(c["simulated"] for c in v["claims"]), v)

print("\n== E. impact ratios")
people = ([{"g": "A", "score": 1, "selected": i < 5} for i in range(10)]
          + [{"g": "B", "score": 0, "selected": i < 2} for i in range(10)]
          + [{"g": "Tiny", "score": 0, "selected": True} for _ in range(4)])
t = fairness.impact_table(people, "g", "selected")
rows = {r["group"]: r for r in t["rows"]}
check("E1 ratio is rate over best rate", rows["B"]["impact_ratio"] == 0.4 and rows["A"]["impact_ratio"] == 1.0, rows)
check("E2 below four-fifths asks for review", rows["B"]["below_four_fifths"] and t["status"] == "REVIEW")
check("E3 small groups are withheld by name and count", "Tiny" not in rows and t["groups_withheld"] == 1)
check("E4 nobody selected is reported as such",
      fairness.impact_table([dict(p, selected=False) for p in people], "g", "selected")["status"] == "NO_POSITIVE_OUTCOMES")
r = local.get("/job/job_001/impact-ratios")
check("E5 the endpoint answers locally", r.status_code == 200 and len(r.json()["attributes"]) == 4, r.text[:200])
check("E6 and refuses remote callers", remote.get("/job/job_001/impact-ratios").status_code == 403)
check("E7 no candidate is identified in it", "C01" not in r.text)

check("E8 ties at the median are counted", fairness.tied_at_median([{"score": s} for s in (1, 2, 2, 2, 3)]) == 3)

print("\n== F. explanation and review")
r = local.get("/candidate/C08/explanation")
body = r.json()
check("F1 answers", r.status_code == 200, r.text[:200])
check("F2 the parts add up to the score",
      abs(sum(c["points"] for c in body["components"]) - body["score"]) < 0.3, body)
who = sql("SELECT name, email FROM candidate_audit WHERE candidate_id = 'C08'")[0]
check("F3 contains no name or email", who["name"] not in r.text and who["email"] not in r.text)
target = next(c for c in api.load_candidates_from_db() if c.id == "C08")
crit = api.load_evaluation_criteria()
jd = api.load_jd_for_job("job_001")
skill = next((s for s in body["skills_not_found"]), None)
if skill:
    stated = next(w["points"] for w in body["what_would_change_it"] if skill in w["change"])
    target.skills.append(skill)
    real = 100 * explanation._total(target, jd, crit) - body["score"]
    check("F4 a stated change is what the engine really does", abs(real - stated) < 0.11, (real, stated))
check("F5 short reasons are refused", local.post("/candidate/C08/review-request", json={"reason": "no"}).status_code == 422)
check("F6 a review can be requested",
      local.post("/candidate/C08/review-request", json={"reason": "My FastAPI work was missed."}).status_code == 200)
check("F7 but not twice", local.post("/candidate/C08/review-request", json={"reason": "My FastAPI work was missed."}).status_code == 409)
check("F8 recruiters can see it", [x["candidate_id"] for x in local.get("/review-requests").json()["open"]] == ["C08"])
local.post("/candidate/C08/review-request/resolve", json={"outcome": "Checked the resume again."}, headers=named("Asha"))
check("F9 and close it under their name",
      local.get("/review-requests").json()["open"] == [] and last_event("C08")["actor"] == "Asha (self-declared)")
check("F10 the ledger is still intact", verify()["intact"], verify()["problems"][:3])

print("\n%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
