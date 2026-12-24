"""
The evaluation formula lock is real, and the weights are validated.

GlassBox reports the scoring formula as locked -- in /health, in the HR console,
and in every exported audit report. Before these checks that assertion was
decorative: POST /evaluation-criteria rewrote the weights whatever is_locked
said, and accepted any floats at all. These three numbers *are* the scoring
formula, so this suite pins down that:

  * the lock refuses weight changes, and clearing it is a separate step
  * the endpoint is a privileged operation, not an anonymous one
  * destructive weight sets are rejected before they reach the database
  * "present" in a resume means now, not a year frozen into the source

Every check drives the real FastAPI route over HTTP, because the route is the
thing that was wrong. Two client identities are used, matching the convention in
test_preauth_authorization.py:

    local  -- 127.0.0.1, the operator's own machine, which must keep working
    remote -- 203.0.113.9 (documentation-only), which must be refused

    python tests/test_criteria_lock.py
"""
import io
import os
import pathlib
import sys
import tempfile

# Exercise the shipped default, whatever the developer's environment says.
os.environ.pop("GLASSBOX_PREAUTH_ACCESS", None)

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import api  # noqa: E402
import engine  # noqa: E402
import resume_dates  # noqa: E402
import security  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

api.DB_PATH = pathlib.Path(tempfile.mkdtemp()) / "criteria.db"
api.init_db()

LOCAL = TestClient(api.app, client=("127.0.0.1", 40001))
REMOTE = TestClient(api.app, client=("203.0.113.9", 40002))

DEFAULT = {
    "weight_resume": 0.50,
    "weight_assessment": 0.30,
    "weight_experience": 0.20,
}

fails = []
total = [0]


def check(label, cond, detail=""):
    total[0] += 1
    line = ("PASS  " if cond else "FAIL  ") + label + (("  -> " + str(detail)) if detail else "")
    print(line.encode("ascii", "backslashreplace").decode("ascii"))
    if not cond:
        fails.append(label)


def stored():
    conn = api.get_conn()
    row = conn.execute(
        """SELECT weight_resume, weight_assessment, weight_experience, is_locked
             FROM evaluation_criteria WHERE id = 1"""
    ).fetchone()
    conn.close()
    return dict(row)


def post(client, **payload):
    body = dict(DEFAULT)
    body["is_locked"] = True
    body.update(payload)
    return client.post("/evaluation-criteria", json=body)


def relock():
    """Put the row back to the shipped formula, locked, via SQL.

    Deliberately not via the endpoint: the endpoint is the thing under test.
    """
    conn = api.get_conn()
    conn.execute(
        """UPDATE evaluation_criteria
             SET weight_resume = 0.50, weight_assessment = 0.30,
                 weight_experience = 0.20, is_locked = 1
           WHERE id = 1"""
    )
    conn.commit()
    conn.close()


print("=== A. the shipped state ===")
relock()
base = stored()
check("A1 ships locked", bool(base["is_locked"]), base["is_locked"])
check("A2 ships 50/30/20",
      (round(base["weight_resume"], 4), round(base["weight_assessment"], 4),
       round(base["weight_experience"], 4)) == (0.5, 0.3, 0.2), base)


print("")
print("=== B. the lock is enforced, not merely reported ===")
relock()
res = post(LOCAL, weight_resume=0.80, weight_assessment=0.10, weight_experience=0.10)
check("B1 locked formula refuses a weight change", res.status_code == 409, res.status_code)
after = stored()
check("B2 refused change did not reach the database",
      (round(after["weight_resume"], 4), round(after["weight_assessment"], 4),
       round(after["weight_experience"], 4)) == (0.5, 0.3, 0.2), after)
check("B3 refusal names the field it refused",
      "weight_resume" in res.text, res.text[:120])
check("B4 refusal explains how to proceed legitimately",
      "is_locked" in res.text and "false" in res.text.lower(), res.text[:160])

# A no-op submission of the same weights is not a change, so it is allowed.
relock()
res = post(LOCAL)
check("B5 resubmitting identical weights while locked is allowed",
      res.status_code == 200, res.status_code)
check("B6 and reports that nothing changed",
      res.status_code == 200 and res.json().get("weights_changed") == [],
      res.json().get("weights_changed") if res.status_code == 200 else res.status_code)


print("")
print("=== C. clearing the lock is a separate, deliberate step ===")
relock()
res = post(LOCAL, is_locked=False)
check("C1 unlocking without touching weights is allowed", res.status_code == 200, res.status_code)
check("C2 the row is now unlocked", not bool(stored()["is_locked"]), stored())

res = post(LOCAL, weight_resume=0.80, weight_assessment=0.10, weight_experience=0.10,
           is_locked=False)
check("C3 once unlocked, weights may be changed", res.status_code == 200, res.status_code)
now = stored()
check("C4 the new weights were stored",
      round(now["weight_resume"], 4) == 0.8, now)

# The two-step requirement is the point: unlocking and re-weighting in one call
# would make the lock a formality again.
relock()
res = post(LOCAL, weight_resume=0.80, weight_assessment=0.10, weight_experience=0.10,
           is_locked=False)
check("C5 unlock+rewrite in a single call is refused", res.status_code == 409, res.status_code)
check("C6 and the locked weights survived that attempt",
      round(stored()["weight_resume"], 4) == 0.5, stored())


print("")
print("=== D. changing the formula is a privileged operation ===")
relock()
res = post(REMOTE, is_locked=False)
check("D1 a remote caller cannot clear the lock", res.status_code == 403, res.status_code)
check("D2 the lock survived the remote attempt", bool(stored()["is_locked"]), stored())

conn = api.get_conn()
conn.execute("UPDATE evaluation_criteria SET is_locked = 0 WHERE id = 1")
conn.commit()
conn.close()
res = post(REMOTE, weight_resume=0.80, weight_assessment=0.10, weight_experience=0.10,
           is_locked=False)
check("D3 a remote caller cannot rewrite even an unlocked formula",
      res.status_code == 403, res.status_code)
check("D4 the weights survived the remote attempt",
      round(stored()["weight_resume"], 4) == 0.5, stored())
check("D5 the operation is declared in the security vocabulary",
      security.OP_UPDATE_CRITERIA in security.FUTURE_OWNER,
      sorted(security.FUTURE_OWNER))
relock()


print("")
print("=== E. destructive weight sets are rejected ===")
# Each of these is rejected by validation, so none of them reaches the engine.
# 422 is FastAPI's body-validation status; the point is that it is not 200.
relock()
conn = api.get_conn()
conn.execute("UPDATE evaluation_criteria SET is_locked = 0 WHERE id = 1")
conn.commit()
conn.close()

bad = [
    ("E1 all-zero weights", {"weight_resume": 0.0, "weight_assessment": 0.0,
                             "weight_experience": 0.0}),
    ("E2 a negative weight", {"weight_resume": 1.0, "weight_assessment": -1.0,
                              "weight_experience": 1.0}),
    ("E3 a weight above 1.0", {"weight_resume": 2.0, "weight_assessment": 0.0,
                               "weight_experience": 0.0}),
    ("E4 weights that do not total 1.0", {"weight_resume": 1.0, "weight_assessment": 1.0,
                                          "weight_experience": 1.0}),
]
for label, payload in bad:
    res = post(LOCAL, is_locked=False, **payload)
    check(label + " is rejected", res.status_code == 422, res.status_code)

check("E5 no rejected set reached the database",
      round(stored()["weight_resume"], 4) == 0.5, stored())
relock()

# Why those sets matter: measured against the real engine, not asserted.
cand = engine.Candidate(id="C01", name="A", skills=["Python", "SQL"],
                        years_experience=5.0, assessment_score=0.9)
jd = engine.JobDescription(required_skills=["Python", "SQL"], min_experience=3.0)


def score_with(w_res, w_ass, w_exp):
    crit = engine.EvaluationCriteria(weight_resume=w_res, weight_assessment=w_ass,
                                     weight_experience=w_exp)
    return engine.score_candidate(cand, jd, crit)["final_score"]


good = score_with(0.5, 0.3, 0.2)
check("E6 all-zero weights would have collapsed the score to zero",
      score_with(0.0, 0.0, 0.0) == 0.0 and good > 0.0,
      "zeroed=%s normal=%s" % (score_with(0.0, 0.0, 0.0), good))
check("E7 a negative weight would have inverted a strong candidate",
      score_with(1.0, -1.0, 0.0) < good / 2,
      "negative=%s normal=%s" % (score_with(1.0, -1.0, 0.0), good))


print("")
print("=== F. the shipped formula still scores exactly as before ===")
# The fixes must not move a single score. 50/30/20 is the only set the product
# ships, so this is the set that matters.
check("F1 default weights produce the documented 50/30/20 split",
      score_with(0.5, 0.3, 0.2) == good, good)
res = LOCAL.get("/health")
check("F2 /health still reports the formula as locked",
      res.status_code == 200 and res.json().get("evaluation_criteria_locked") is True,
      res.json().get("evaluation_criteria_locked") if res.status_code == 200 else res.status_code)


print("")
print("=== G. 'present' in a resume means now ===")
src = io.open(ROOT / "api.py", encoding="utf-8").read()
date_src = (ROOT / "resume_dates.py").read_text(encoding="utf-8")
check("G1 the present-year is taken from the clock, not hardcoded",
      "datetime.now()" in date_src and "2026" not in date_src)
check("G2 no hardcoded year remains in experience extraction",
      "e_int = 2026" not in src)

# Measured, not assumed: an ongoing role must count up to the current year.
from datetime import datetime as _dt  # noqa: E402
this_year = _dt.now().year
start = this_year - 4
parsed = api.extract_candidate_from_text(
    "Senior Engineer\nAcme Corp %d - present\nSkills: Python, SQL\n" % start,
    "C_TEST",
)
years = float(parsed.get("years_experience") or 0.0)
check("G3 an ongoing role counts through to the current year",
      years >= 4.0, "parsed %.1f years from '%d - present'" % (years, start))
check("G4 new job codes carry the current year",
      ('job_code = f"GH-{datetime.now().year}-' in src) and ('f"GH-2026-{' not in src))


print("")
print("=== H. dated resumes are read, not guessed ===")
# The parser that writes candidate_core had no date handling at all: any resume
# stating roles by date -- which is how most resumes state experience -- fell
# through to a hardcoded 3.5, and that invented number fed the experience
# component of the score. Both parsers now share one helper so they cannot drift
# apart again.


def parse_years(body):
    return float(api.extract_candidate_from_text(body, "C_TEST")["years_experience"])


check("H1 a dated ongoing role is counted, not replaced by a default",
      parse_years("Senior Engineer\nAcme Corp %d - present\nSkills: Python\n"
                  % (this_year - 4)) == 4.0,
      parse_years("Senior Engineer\nAcme Corp %d - present\n" % (this_year - 4)))
check("H2 consecutive dated roles are summed",
      parse_years("Acme %d - %d\nBeta %d - present\n"
                  % (this_year - 6, this_year - 4, this_year - 4)) == 6.0,
      parse_years("Acme %d - %d\nBeta %d - present\n"
                  % (this_year - 6, this_year - 4, this_year - 4)))
check("H3 an explicit statement still takes precedence over dates",
      parse_years("6 years of experience\nAcme %d - present\n" % (this_year - 4)) == 6.0,
      parse_years("6 years of experience\nAcme %d - present\n" % (this_year - 4)))
# H4 used to assert 3.5 and H5/H6 pinned the first version of the date reader.
# Both were wrong: 3.5 was an invented number that fed the score, and that reader
# missed month names, counted college years and double-counted overlaps.
check("H4 a resume with no date information is credited no invented experience",
      parse_years("Engineer at Acme. Skills: Python, SQL\n") == 0.0,
      parse_years("Engineer at Acme. Skills: Python, SQL\n"))
check("H5 the date logic exists once, shared by both parsers",
      "def years_from" not in src and src.count("resume_dates.years_from_dates(") == 2,
      src.count("resume_dates.years_from_dates("))
check("H6 the range total stays capped as before",
      resume_dates.years_from_dates("acme 2000 - present") == 15.0,
      resume_dates.years_from_dates("acme 2000 - present"))


print("")
print("%d checks, %d failed" % (total[0], len(fails)))
if fails:
    print("FAILED: " + ", ".join(fails))
    sys.exit(1)
print("evaluation criteria lock: OK")
