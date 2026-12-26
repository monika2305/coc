"""An applicant can erase their application, and the audit log stays honest about it.

    python tests/test_erasure.py
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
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


api.DB_PATH = Path(tempfile.mkdtemp()) / "erase.db"
api.init_db()
ORG = repositories.default_org_context()
demo_mode.start(api.get_conn, ORG, api.load_full_demo)
applicant = TestClient(api.app, client=("203.0.113.5", 40001))
hr = TestClient(api.app, client=("203.0.113.6", 40002))
hr.post("/auth/demo", json={"role": "recruiter"})
SECRET = "Zephyrine Quillfeather"
RESUME = SECRET + "\n4 years of experience\n- Built Python tools for the Quillfeather archive"


def apply(name="Someone Else", email="else@example.com", phone="555 0100", text="3 years of experience\n- Wrote SQL reports"):
    r = applicant.post("/candidate/apply", data={"name": name, "email": email, "phone": phone,
                                                 "job_id": "job_001", "resume_text": text}).json()
    return r["candidate_id"], {"X-Application-Token": r["application_token"]}


def everything():
    """Every value in every table, as one string."""
    conn = api.get_conn()
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    text = {t: "\n".join(str(tuple(r)) for r in conn.execute("SELECT * FROM %s" % t)) for t in tables}
    conn.close()
    return text


def verify():
    return hr.get("/audit-ledger/verify").json()


cid, link = apply(SECRET, "zq@example.com", "555 0199", RESUME)
other, other_link = apply()
applicant.post("/candidate/%s/protected-attributes" % cid, headers=link,
               json={"community_category": "OBC", "disability_status": "NO", "consent_given": True})
applicant.post("/candidate/assessment/submit", json={"candidate_id": cid, "answers": {}}, headers=link)
applicant.post("/candidate/%s/review-request" % cid, json={"reason": "Quillfeather archive was missed"}, headers=link)
hr.post("/candidate/%s/reveal" % cid)
hr.post("/candidate/%s/stability-audit" % cid)
hr.post("/override", json={"candidate_id": cid, "recruiter_decision": True, "reason": "Strong archive work"})
hr.post("/candidate/selection/toggle", json={"candidate_id": cid, "job_id": "job_001"})
before = {r["candidate_id"]: r for r in hr.get("/rank", params={"job_id": "job_001"}).json()["results"]}
decisions = len(hr.get("/overrides").json())
check("A1 the details are there to begin with", SECRET in str(everything()) and verify()["intact"] and cid in before)

print("== B. who may erase")
codes = [c.request("DELETE", "/application", headers=h).status_code
         for c, h in ((applicant, {}), (hr, {}), (applicant, {"X-Application-Token": "wrong"}))]
check("B1 only the private link can erase, not a recruiter", codes == [401] * 3 and cid in str(everything()["candidate_core"]), codes)

print("== C. erasing")
r = applicant.request("DELETE", "/application", headers=link)
left = everything()
found = [w for w in (SECRET, "Quillfeather", "zq@example.com", "555 0199") if w in str(left)]
check("C1 it works", r.status_code == 200, r.text)
conn = api.get_conn()
own = {}
for table in left:
    columns = {c[1] for c in conn.execute("PRAGMA table_info(%s)" % table)}
    key = "id" if table == "candidate_core" else "candidate_id"
    if key in columns:
        own[table] = conn.execute("SELECT COUNT(*) FROM %s WHERE %s = ?" % (table, key), (cid,)).fetchone()[0]
conn.close()
check("C2 only the recruiter's decision still mentions the number", {t for t, n in own.items() if n} == {"override_events"}, own)
check("C3 no name, contact or resume text is left", not found, found)
if not api.on_server():
    conn = api.get_conn()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    check("C3 not even in the database file itself", b"Quillfeather" not in api.DB_PATH.read_bytes())
check("C4 the link is dead", applicant.get("/application", headers=link).status_code == 401)
after = {r["candidate_id"]: r for r in hr.get("/rank", params={"job_id": "job_001"}).json()["results"]}
check("C5 they leave the ranking and nobody else's score moves", cid not in after
      and all(after[c]["final_score"] == before[c]["final_score"] for c in after) and len(after) == len(before) - 1)
check("C6 the other applicant is untouched", applicant.get("/application", headers=other_link).json()["candidate_id"] == other)
check("C7 nor is the decision count", len(hr.get("/overrides").json()) == decisions)

print("== D. the log")
check("D1 still intact", verify()["intact"], verify()["problems"][:3])
entry = hr.get("/audit-ledger?limit=1").json()["entries"][0]
check("D2 the erasure is on record, without the person", entry["event_type"] == "APPLICATION_ERASED"
      and entry["subject"] == cid and entry["actor"] == "Candidate" and SECRET not in str(entry), entry)
conn = api.get_conn()
conn.execute("DELETE FROM candidate_timeline WHERE candidate_id = ?", (other,))
check("D3 deleting someone's history without an erasure still shows",
      not repositories.ledger.verify(conn, ORG)["intact"])
conn.rollback()
conn.execute("INSERT INTO candidate_timeline (organization_id, candidate_id, step_name, status, description)"
             " VALUES (?, ?, 'Forged', 'Logged', 'x')", (ORG.organization_id, cid))
check("D4 and so does adding history for the erased person", not repositories.ledger.verify(conn, ORG)["intact"])
conn.rollback()
conn.close()
third, _ = apply("New Person")
fourth_link = other_link
applicant.request("DELETE", "/application", headers=fourth_link)
newest, newest_link = apply("Newest Person")
applicant.request("DELETE", "/application", headers=newest_link)
again, _ = apply("Next Person")
check("D5 an erased number is never given to someone else", len({cid, other, third, newest, again}) == 5, (newest, again))
check("D6 the reports still work", all(hr.get(p).status_code == 200 for p in (
    "/job/job_001/audit-report/preview", "/job/job_001/audit-report", "/override-audit/summary", "/identity-audit",
    "/job/job_001/decide-first", "/job/job_001/selections")) and verify()["intact"])

print("\n%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
