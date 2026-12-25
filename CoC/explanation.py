"""A plain-language account of a result, written for the person it is about.

Everything here is computed by the same engine that ranks candidates: each "what
would change it" line re-scores the candidate with one thing changed and reports
the actual difference. No language model is involved, no other candidate is
described, and only things a person can act on are suggested.
"""
from dataclasses import replace
from typing import Any, Dict, List

from engine import Candidate, EvaluationCriteria, JobDescription, score_candidate

NOT_USED = [
    "Name, email, phone number and address",
    "College or university",
    "Gaps in employment",
    "Community, disability or accommodation details",
]


def _total(candidate, jd, criteria) -> float:
    return score_candidate(candidate, jd, criteria)["final_score"]


def explain(candidate: Candidate, jd: JobDescription, criteria: EvaluationCriteria,
            assessment_done: bool = True) -> Dict[str, Any]:
    result = score_candidate(candidate, jd, criteria)
    weights = (criteria.weight_resume, criteria.weight_assessment, criteria.weight_experience)
    total_weight = sum(weights) or 1.0
    names = {s.strip().lower(): s.strip() for s in jd.required_skills}

    def component(key, label, weight, value, detail):
        return {"key": key, "label": label, "weight": round(weight / total_weight, 4),
                "value": value, "points": round(100 * weight * value / total_weight, 1),
                "detail": detail}

    components = [
        component("skills", "Required skills found in your resume", weights[0], result["skill_score"],
                  "%d of %d required skills" % (len(result["matched_skills"]), len(names))),
        component("assessment", "Your assessment result", weights[1], result["assessment_score"],
                  "%d%%" % round(result["assessment_score"] * 100) if assessment_done
                  else "Not completed yet"),
        component("experience", "Years of experience", weights[2], result["exp_score"],
                  "%g years read from your resume; the role asks for %g"
                  % (candidate.years_experience, jd.min_experience)),
    ]

    changes: List[Dict[str, Any]] = []

    def consider(text, changed):
        gain = round(100 * (_total(changed, jd, criteria) - result["final_score"]), 1)
        if gain > 0:
            changes.append({"change": text, "points": gain})

    for skill in result["missing_skills"]:
        consider("Show evidence of %s, if you have it" % names[skill],
                 replace(candidate, skills=list(candidate.skills) + [skill]))
    if not assessment_done:
        consider("Complete the assessment (up to)", replace(candidate, assessment_score=1.0))
    if candidate.years_experience < jd.min_experience:
        consider("Check that all your work dates are on your resume (up to)",
                 replace(candidate, years_experience=jd.min_experience))
    changes.sort(key=lambda c: (-c["points"], c["change"]))

    return {
        "score": round(result["final_score"] * 100, 1),
        "components": components,
        "skills_found": [names[s] for s in result["matched_skills"]],
        "skills_not_found": [names[s] for s in result["missing_skills"]],
        "what_would_change_it": changes,
        "not_used": NOT_USED,
    }
