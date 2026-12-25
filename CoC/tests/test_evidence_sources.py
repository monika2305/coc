"""Every line of evidence says where it really came from.

    python tests/test_evidence_sources.py
"""
import io
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
for name in ("GLASSBOX_PREAUTH_ACCESS", "GLASSBOX_PUBLIC_DEMO", "RENDER_EXTERNAL_HOSTNAME"):
    os.environ.pop(name, None)
os.environ["GEMINI_API_KEY"] = ""

import api  # noqa: E402
import evidence_sources as es  # noqa: E402
from ai.schemas import ResumeAnalysisResponse, ResumeProjectItem, ResumeSkillEvidence  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

checks = failures = 0


def check(label, ok, detail=""):
    global checks, failures
    checks += 1
    failures += not ok
    print(("%s  %s%s" % ("PASS" if ok else "FAIL", label, "" if ok else "  -> %r" % (detail,)))
          .encode("ascii", "backslashreplace").decode())


api.DB_PATH = Path(tempfile.mkdtemp()) / "sources.db"
api.init_db()
client = TestClient(api.app, client=("127.0.0.1", 5000))
assert client.post("/seed-sample").status_code == 200


def sources(cid):
    r = client.get(f"/candidate/{cid}/evidence-sources")
    assert r.status_code == 200, r.text
    return r.json()


def stored(cid):
    conn = api.get_conn()
    row = conn.execute("SELECT evidence_snippets FROM candidate_core WHERE id = ?", (cid,)).fetchone()
    conn.close()
    return json.loads(row[0])


print("== A. each way in")
c01 = sources("C01")
check("A1 sample evidence says it was written for the demo",
      set(c01["lines"]) == set(stored("C01")) and set(c01["lines"].values()) == {es.DEMO} and c01["resume_text"] == es.DEMO, c01)

RESUME = "SKILLS\nPython, SQL\nEXPERIENCE\n5 years of experience\n- Built Python services for a payments team of nine\n- Tuned SQL queries on a large reporting database\n"
applied = client.post("/candidate/apply", data={"name": "Test Person", "email": "t@example.com", "job_id": "job_001", "resume_text": RESUME}).json()["candidate_id"]
got = sources(applied)
check("A2 an application was read by keyword rules, not Gemini",
      got["lines"] and set(got["lines"].values()) == {es.TEXT_RULES} and got["resume_text"] == es.RESUME, got)

client.post("/candidates/bulk", data={"candidates_json": json.dumps([{"id": "C70", "skills": ["Python"], "evidence_snippets": ["Ran Python jobs"]}])})
check("A3 a data file is marked as uploaded", sources("C70")["lines"] == {"Ran Python jobs": es.UPLOADED} and sources("C70")["resume_text"] is None, sources("C70"))
r = client.post("/candidates/bulk", files={"files": ("one.txt", io.BytesIO(RESUME.encode()), "text/plain")})
bulk = "C71"
check("A4 a bulk resume was read by keyword rules", set(sources(bulk)["lines"].values()) == {es.TEXT_RULES}, r.text)

reply = ResumeAnalysisResponse(candidate_id=applied, summary="", skills=[ResumeSkillEvidence(name="Python", subskills=[], evidence="Built Python services")],
                               experience=[], projects=[ResumeProjectItem(name="p", description="", skills_demonstrated=[], evidence="Tuned SQL queries")])
def held(candidate_id):
    row = dict(api.get_conn().execute("SELECT * FROM candidate_core WHERE id = ?", (candidate_id,)).fetchone())
    ranked = client.get("/rank", params={"job_id": "job_001"}).json()["results"]
    return row, next(c["final_score"] for c in ranked if c["candidate_id"] == candidate_id)


was = held(applied)
with patch.object(api, "ai_llm_analyze_resume", return_value=reply), patch.dict(os.environ, {"GEMINI_MODEL": "gemini-test"}):
    r = client.post("/ai/analyze-resume", data={"candidate_id": applied})
check("A5 a Gemini reading is shown, but changes nothing held about them and no score",
      r.status_code == 200 and r.json()["skills"][0]["name"] == "Python" and held(applied) == was, r.text[:200])

print("== B. reading a resume again")
before = sources("C01")["lines"]
r = client.post("/candidate/C01/reanalyze").json()
after = sources("C01")["lines"]
check("B1 every stored line still has a source", set(after) == set(stored("C01")), after)
check("B2 the lines already there keep theirs", all(after.get(k) == v for k, v in before.items() if k in after), after)
check("B3 added lines are credited to the text rules", all(v == es.TEXT_RULES for k, v in after.items() if k not in before), after)
history = client.get("/candidate/C01/reanalysis-history").json()["history"][0]["model_used"]
check("B4 the history does not credit Gemini", "Gemini" not in history and "Gemini" not in r["ai_model"], history)
check("B5 it names what really matched the skills", sources("C01")["matcher"]["name"] in history, history)

print("== C. unknown stays unknown")
conn = api.get_conn()
conn.execute("UPDATE candidate_core SET evidence_sources = '{}' WHERE id = 'C02'")
conn.commit()
conn.close()
client.post("/candidate/C02/reanalyze")
old = set(json.loads((ROOT / "sample_data.json").read_text(encoding="utf-8"))["candidates"][1]["evidence_snippets"])
check("C1 older lines without a source are not given one", not old & set(sources("C02")["lines"]), sources("C02"))
with patch.object(api, "get_embedding_model", return_value="TFIDF_FALLBACK"):
    check("C2 word matching is not called a language model",
          sources("C01")["matcher"] == {"name": "Basic word matching", "measures_meaning": False})
check("C3 an unknown candidate is a 404", client.get("/candidate/C99/evidence-sources").status_code == 404)

ai = client.get("/candidate/C01/evidence").json()["ai_evidence"]
check("C4 the evidence data holds only what was worked out", set(ai) == {"overall_confidence", "semantic_matches"}, sorted(ai))

print("== D. the screens")
app = (ROOT / "frontend/src/App.jsx").read_text(encoding="utf-8")
check("D1 no model name is typed into a screen", not any(w in app for w in ("Gemini 3", "Gemini 1", "SentenceTransformer", "AI-extracted")))
landing = (ROOT / "frontend/src/components/LandingPage.jsx").read_text(encoding="utf-8")
check("D2 the landing page does not say Gemini reads resumes", "Gemini reads resumes" not in landing)

print("\n%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
