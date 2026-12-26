"""A resume is read for what the job asks, not only for a fixed list of skills.

    python tests/test_job_skills.py
"""
import json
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


print("== A. what counts as naming a skill")
for wanted, text, expected in [
    ("PyTorch", "Trained models in pytorch.", True),
    ("Welding", "Certified in welding and fabrication", True),
    ("ML Pipelines", "Ran an ML pipeline nightly", True),
    ("Full Stack", "A full-stack engineer", True),
    ("Natural Language Processing", "Worked on NLP", True),
    ("AWS", "Amazon Web Services", True),
    ("Golang", "Services in Go and Rust", True),
    ("Golang", "I go to work by bus", False),
    ("MySQL", "Strong SQL", False),
    ("Azure", "Used AWS and the cloud", False),
    ("C", "Ten years of C++ and C#", False),
    ("C", "Firmware in C, some Python", True),
    ("R", "Statistics in R and Python", True),
    ("R", "Joined the R&D team", False),
    ("R", "a letter for our team", False),
    ("C#", "Built games in C#.", True),
    (".NET", "Services on .NET Core", True),
    ("Excel", "I excelled at school", False),
    ("PyTorch", "Python only", False),
    ("---", "Anything at all", False),
]:
    got = wanted in api.skills_in(text, [wanted])
    check("A %s in %r is %s" % (wanted, text, expected), got == expected, api.skills_in(text, [wanted]))
check("A the usual skills are read as before", api.skills_in("Python, SQL") == ["Python", "SQL"])
check("A nothing is listed twice", api.skills_in("python and PyTorch", ["PYTHON", "PyTorch", "pytorch"]) == ["Python", "PyTorch"])

api.DB_PATH = Path(tempfile.mkdtemp()) / "skills.db"
api.init_db()
CTX = repositories.default_org_context()
demo_mode.start(api.get_conn, CTX, api.load_full_demo)
hr, applicant = (TestClient(api.app, client=("203.0.113.%d" % n, 40000 + n)) for n in (5, 6))
hr.post("/auth/demo", json={"role": "recruiter"})


def ranking(job):
    return {r["candidate_id"]: r for r in hr.get("/rank", params={"job_id": job}).json()["results"]}


def apply(text, job="job_002"):
    return applicant.post("/candidate/apply", data={"name": "A B", "email": "a@example.com", "job_id": job,
                                                    "resume_text": text}).json()["candidate_id"]


print("== B. a real application")
wanted = hr.get("/job/job_002").json()["required_skills"]
everything = apply("4 years of experience\n- Used %s at work" % ", ".join(wanted))
check("B1 naming every required skill earns full marks for skills", ranking("job_002")[everything]["skill_score"] == 1.0,
      ranking("job_002")[everything]["missing_skills"])
none = apply("4 years of experience\n- Painted houses and fixed fences for a living")
check("B2 naming none earns none", ranking("job_002")[none]["skill_score"] == 0.0)
check("B3 a skill is credited only where the job asks for it",
      "PyTorch" not in json.loads(api.get_conn().execute("SELECT skills FROM candidate_core WHERE id = ?", (apply(
          "4 years of experience\n- Used PyTorch and Python", "job_001"),)).fetchone()["skills"]))

print("== C. reading a resume again")
before = {**ranking("job_001"), **ranking("job_002")}
for cid in before:
    hr.post("/candidate/%s/reanalyze" % cid)
after = {**ranking("job_001"), **ranking("job_002")}
lost = {c: (before[c]["final_score"], after[c]["final_score"]) for c in before if after[c]["final_score"] < before[c]["final_score"]}
check("C1 nobody's score drops when their resume has not changed", not lost, lost)
check("C2 someone read correctly the first time stays the same", after[everything]["final_score"] == before[everything]["final_score"])

print("== D. the test and the job")
import assessment_bank as bank  # noqa: E402

check("D1 a skill of one letter is not found inside another", [bank._bank_skill_for(s) for s in ("R", "C", "AWS", "PostgreSQL")]
      == [None, None, "Cloud/AWS", "SQL"])
jobs = {j["id"]: j["test_coverage"] for j in hr.get("/jobs").json()["jobs"]}
check("D2 both sample jobs are tested on what they ask for", not any(j["not_tested"] or j["asked_instead"] for j in jobs.values()), jobs)
mixed = bank.assessment_coverage(["Python", "Welding"])
check("D3 recruiters are told what the test leaves out, and what it asks that the job does not",
      mixed["not_tested"] == ["Welding"] and "React" in mixed["asked_instead"] and "Python" not in mixed["asked_instead"], mixed)
nurse = bank.assessment_coverage(["Nursing", "First Aid"])
check("D4 for a job outside software, that is everything", nurse["not_tested"] == ["Nursing", "First Aid"] and "Python" in nurse["asked_instead"], nurse)
check("D5 every question can be answered", all(
    len(set(q["options"])) == 4 and 0 <= q["correct_index"] < 4 and q["skill"] == skill
    for skill, asked in bank.QUESTION_BANK.items() for q in asked))
asked = [a[0] for a in bank.QUESTION_BANK.values()]  # the first is the one applicants get


def guessing(pick):
    """The share someone gets right by option length alone."""
    return sum(pick(range(4), key=lambda i: len(q["options"][i])) == q["correct_index"] for q in asked) / len(asked)


check("D7 always picking the longest answer scores no better than chance", guessing(max) <= 0.3, guessing(max))
check("D8 nor does always picking the shortest", guessing(min) <= 0.3, guessing(min))
check("D9 no answer stands out by its length", all(
    max(map(len, q["options"])) <= 1.35 * min(map(len, q["options"])) for q in asked),
    [q["id"] for q in asked if max(map(len, q["options"])) > 1.35 * min(map(len, q["options"]))])
check("D6 no two questions share an id", len({q["id"] for a in bank.QUESTION_BANK.values() for q in a})
      == sum(len(a) for a in bank.QUESTION_BANK.values()))

print("\n%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
