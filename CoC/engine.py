"""
Glass Box — Multi-Source Decision Engine & Audit Layer
Deterministic, explainable candidate scoring and statistical auditing layer.

Core Architecture:
1. Decision Features (skills match, technical assessment evidence, experience) -> Deterministic Multi-Source Scorer
2. Audit Attributes (college_tier, employment_gap_months, zip_code) -> Excluded from ranking, tested via Decision X-Ray
3. Evidence Consistency Evaluator -> Compares resume claims vs assessment evidence
4. Close Match Detector -> Flags decisions within <= 2% margin for human review
5. Decision X-Ray -> Counterfactual proxy-sensitivity testing per candidate
6. Override Auditor -> Statistical auditing of recruiter override patterns via Fisher's exact test

Zero external APIs. Zero paid dependencies. 100% offline local execution.
"""

from dataclasses import dataclass, field
from typing import List, Dict, Optional, Any
import copy
from scipy.stats import fisher_exact


# ---------------------------------------------------------------------------
# 1. DATA MODEL (Separating Decision Features from Audit-Only Attributes)
# ---------------------------------------------------------------------------

@dataclass
class Candidate:
    id: str
    name: str  # Display identifier only; masked during blind screening

    # DECISION FEATURES (Used exclusively by the Multi-Source Scorer)
    skills: List[str]
    years_experience: float
    assessment_score: float = 0.85                      # 0.0 - 1.0 from role-specific assessment
    assessment_skill_evidence: Dict[str, float] = field(default_factory=dict) # Skill-level results

    # AUDIT-ONLY ATTRIBUTES (Excluded from ranking; used exclusively by Audit Layer)
    college: str = "State University"
    college_tier: str = "tier2"                         # Potential proxy attribute ("tier1", "tier2", "tier3")
    employment_gap_months: int = 0                       # Potential proxy attribute (e.g. 0, 6, 12, 24)
    zip_code: str = "zip_94103"                         # Potential proxy attribute (e.g. "zip_94103")


@dataclass
class JobDescription:
    required_skills: List[str]
    min_experience: float
    title: str = "Software Engineer"


@dataclass
class EvaluationCriteria:
    weight_resume: float = 0.50       # 50% Resume / Skills Match
    weight_assessment: float = 0.30   # 30% Role-Specific Assessment Evidence
    weight_experience: float = 0.20   # 20% Experience Fulfillment
    is_locked: bool = True            # Pre-screening lock


# ---------------------------------------------------------------------------
# 2. DETERMINISTIC, EXPLAINABLE MULTI-SOURCE SCORER
#    Explicit, reproducible, and inspectable scoring logic.
#    Only consumes Decision Features (skills, assessment, experience).
# ---------------------------------------------------------------------------

def score_candidate(
    candidate: Candidate,
    jd: JobDescription,
    criteria: Optional[EvaluationCriteria] = None
) -> Dict[str, Any]:
    if criteria is None:
        criteria = EvaluationCriteria()

    required = set(s.strip().lower() for s in jd.required_skills if s.strip())
    have = set(s.strip().lower() for s in candidate.skills if s.strip())
    matched = required & have
    missing = required - have

    # 1. Resume Skills Match (0.0 - 1.0)
    skill_score = len(matched) / len(required) if required else 0.0

    # 2. Experience Match (0.0 - 1.0)
    exp_score = min(candidate.years_experience / jd.min_experience, 1.0) if jd.min_experience > 0 else 1.0

    # 3. Assessment Evidence (0.0 - 1.0)
    ass_score = max(0.0, min(float(candidate.assessment_score), 1.0))

    # Explicit, weighted combination
    w_res = criteria.weight_resume
    w_ass = criteria.weight_assessment
    w_exp = criteria.weight_experience
    total_w = w_res + w_ass + w_exp or 1.0

    final_score = round(
        (w_res * skill_score + w_ass * ass_score + w_exp * exp_score) / total_w, 4
    )

    # Evaluate Evidence Consistency
    consistency = evaluate_evidence_consistency(candidate, jd)

    return {
        "candidate_id": candidate.id,
        "final_score": final_score,
        "skill_score": round(skill_score, 4),
        "assessment_score": round(ass_score, 4),
        "exp_score": round(exp_score, 4),
        "matched_skills": sorted(matched),
        "missing_skills": sorted(missing),
        "assessment_skill_evidence": candidate.assessment_skill_evidence,
        "consistency": consistency,
        "weights": {
            "resume": w_res,
            "assessment": w_ass,
            "experience": w_exp,
        }
    }


def evaluate_evidence_consistency(candidate: Candidate, jd: JobDescription) -> Dict[str, Any]:
    """
    Compares what the candidate resume claims with what the role-specific assessment demonstrates.
    Never claims 'candidate lied' or 'fraudulent'.
    Uses 'CONSISTENT EVIDENCE' or 'EVIDENCE MISMATCH DETECTED (Review Recommended)'.
    """
    have_skills = set(s.strip().lower() for s in candidate.skills)
    skill_evidence = candidate.assessment_skill_evidence or {}

    mismatches = []
    consistent = []

    for skill_name, test_score in skill_evidence.items():
        claimed = any(skill_name.lower() in s or s in skill_name.lower() for s in have_skills)
        if claimed and test_score >= 0.70:
            consistent.append({
                "skill": skill_name,
                "resume_claim": "Claimed on Resume",
                "assessment_score": f"{int(test_score * 100)}%",
                "status": "CONSISTENT"
            })
        elif claimed and test_score < 0.50:
            mismatches.append({
                "skill": skill_name,
                "resume_claim": "Claimed on Resume",
                "assessment_score": f"{int(test_score * 100)}%",
                "status": "MISMATCH",
                "note": "Assessment evidence lower than resume claim. Human review recommended."
            })

    has_mismatch = len(mismatches) > 0
    return {
        "status": "MISMATCH_DETECTED" if has_mismatch else "CONSISTENT",
        "badge_label": "Evidence Mismatch" if has_mismatch else "Consistent Evidence",
        "is_consistent": not has_mismatch,
        "consistent_skills": consistent,
        "mismatches": mismatches,
        "interpretation": "Observed difference between resume claims and assessment performance. Discrepancy is an evidence signal for human review, not proof of misrepresentation."
    }


def rank_candidates(
    candidates: List[Candidate],
    jd: JobDescription,
    criteria: Optional[EvaluationCriteria] = None
) -> List[Dict[str, Any]]:
    results = [score_candidate(c, jd, criteria) for c in candidates]
    # Stable sort by final_score descending, then skill_score, assessment_score, exp_score
    results.sort(
        key=lambda r: (r["final_score"], r["skill_score"], r["assessment_score"], r["exp_score"]),
        reverse=True
    )
    for i, r in enumerate(results, start=1):
        r["rank"] = i

    # Detect Close Matches (within <= 2% score delta)
    detect_close_matches(results)

    return results


def detect_close_matches(ranked_results: List[Dict[str, Any]]) -> None:
    """
    Flags adjacent candidates with <= 2% score differences as 'CLOSE MATCH'.
    Reminds recruiters that minor numerical differences should not replace holistic evaluation.
    """
    for i in range(len(ranked_results)):
        ranked_results[i]["is_close_match"] = False
        ranked_results[i]["close_match_with"] = None

    for i in range(len(ranked_results) - 1):
        delta = abs(ranked_results[i]["final_score"] - ranked_results[i + 1]["final_score"])
        if delta <= 0.025:
            ranked_results[i]["is_close_match"] = True
            ranked_results[i + 1]["is_close_match"] = True
            ranked_results[i]["close_match_with"] = ranked_results[i + 1]["candidate_id"]
            ranked_results[i + 1]["close_match_with"] = ranked_results[i]["candidate_id"]


# ---------------------------------------------------------------------------
# 3. DECISION X-RAY — Counterfactual Proxy-Sensitivity Testing
# ---------------------------------------------------------------------------

PROXY_PERTURBATIONS = {
    "college_tier": ["tier1", "tier2", "tier3"],
    "employment_gap_months": [0, 6, 12, 24],
    "zip_code": ["zip_94103", "zip_48201", "zip_75001"],
}


def decision_xray(
    target_candidate: Candidate,
    jd: JobDescription,
    all_candidates: List[Candidate],
    criteria: Optional[EvaluationCriteria] = None
) -> Dict[str, Any]:
    """
    Performs counterfactual perturbations on audit-only attributes.
    Returns:
      verdict: "✓ PROXY-STABLE" or "⚠ POTENTIAL PROXY SENSITIVITY"
      perturbations: Detailed delta analysis for each counterfactual
    """
    baseline_rank_list = rank_candidates(all_candidates, jd, criteria)
    baseline_entry = next(r for r in baseline_rank_list if r["candidate_id"] == target_candidate.id)
    baseline_score = baseline_entry["final_score"]
    baseline_rank = baseline_entry["rank"]

    perturbations = []
    any_score_changed = False
    any_rank_changed = False

    for field_name, possible_values in PROXY_PERTURBATIONS.items():
        orig_val = getattr(target_candidate, field_name)
        for alt_val in possible_values:
            if alt_val == orig_val:
                continue

            # Clone pool and perturb the single target candidate
            cloned_pool = copy.deepcopy(all_candidates)
            c_clone = next(c for c in cloned_pool if c.id == target_candidate.id)
            setattr(c_clone, field_name, alt_val)

            perturbed_rank_list = rank_candidates(cloned_pool, jd, criteria)
            p_entry = next(r for r in perturbed_rank_list if r["candidate_id"] == target_candidate.id)
            p_score = p_entry["final_score"]
            p_rank = p_entry["rank"]

            score_delta = round(p_score - baseline_score, 4)
            rank_delta = p_rank - baseline_rank

            if score_delta != 0:
                any_score_changed = True
            if rank_delta != 0:
                any_rank_changed = True

            dimension_labels = {
                "college_tier": "College Tier",
                "employment_gap_months": "Employment Gap",
                "zip_code": "Geographic Region"
            }
            
            def fmt_proxy(f_name, v):
                if f_name == "college_tier":
                    return str(v).replace("tier", "Tier ").capitalize()
                if f_name == "employment_gap_months":
                    return f"{v} months" if int(v) > 0 else "0 months"
                if f_name == "zip_code":
                    z_map = {"zip_94103": "Region A", "zip_48201": "Region B", "zip_75001": "Region C"}
                    return z_map.get(str(v), "Region A")
                return str(v)

            perturbations.append({
                "dimension": dimension_labels.get(field_name, field_name),
                "field": dimension_labels.get(field_name, field_name),
                "original_value": fmt_proxy(field_name, orig_val),
                "perturbed_value": fmt_proxy(field_name, alt_val),
                "score_before": baseline_score,
                "score_after": p_score,
                "score_delta": score_delta,
                "rank_before": baseline_rank,
                "rank_after": p_rank,
                "rank_delta": rank_delta,
                "is_stable": (score_delta == 0 and rank_delta == 0),
            })

    is_stable = not (any_score_changed or any_rank_changed)

    verdict = "✓ PROXY-STABLE" if is_stable else "⚠ POTENTIAL PROXY SENSITIVITY"
    interpretation = (
        "Changing tested audit attributes did not change this recommendation."
        if is_stable else
        "Controlled testing changed the recommendation. Human review required."
    )

    return {
        "candidate_id": target_candidate.id,
        "baseline_score": baseline_score,
        "baseline_rank": baseline_rank,
        "verdict": verdict,
        "is_stable": is_stable,
        "interpretation": interpretation,
        "disclaimer": "Test result is an audit signal, not proof of discrimination.",
        "perturbations": perturbations,
    }


# ---------------------------------------------------------------------------
# 4. OVERRIDE AUDITOR — Fisher's Exact Test
# ---------------------------------------------------------------------------

@dataclass
class OverrideEvent:
    candidate_id: str
    ai_rank: int
    ai_recommended: bool
    recruiter_decision: bool
    proxy_group: str
    reason: str = ""
    revealed_at_decision: bool = False


def override_bias_test(
    override_events: List[OverrideEvent],
    proxy_group_a: str,
    proxy_group_b: str
) -> Dict[str, Any]:
    """
    Runs Fisher's exact test on a 2x2 contingency table of Recruiter Override events.
    """
    group_a_events = [e for e in override_events if e.proxy_group == proxy_group_a]
    group_b_events = [e for e in override_events if e.proxy_group == proxy_group_b]

    a_overridden = sum(1 for e in group_a_events if e.ai_recommended and not e.recruiter_decision)
    a_not_overridden = sum(1 for e in group_a_events if e.ai_recommended and e.recruiter_decision)

    b_overridden = sum(1 for e in group_b_events if e.ai_recommended and not e.recruiter_decision)
    b_not_overridden = sum(1 for e in group_b_events if e.ai_recommended and e.recruiter_decision)

    table = [
        [a_overridden, a_not_overridden],
        [b_overridden, b_not_overridden],
    ]

    total_a = a_overridden + a_not_overridden
    total_b = b_overridden + b_not_overridden

    # Minimum sample threshold: at least 2 events per comparison group and at least 4 events total
    if total_a < 2 or total_b < 2 or (total_a + total_b < 4):
        return {
            "group_a": proxy_group_a,
            "group_b": proxy_group_b,
            "group_a_count": total_a,
            "group_b_count": total_b,
            "p_value": None,
            "odds_ratio": None,
            "is_significant": False,
            "insufficient_data": True,
            "flag": "INSUFFICIENT DATA",
            "interpretation": (
                f"Insufficient real recruiter decision observations recorded ({proxy_group_a}: n={total_a}, {proxy_group_b}: n={total_b}). "
                f"A meaningful Fisher's Exact Test requires multiple recorded decisions across both comparison groups. "
                f"Never interpret the absence of data as evidence of fairness."
            ),
            "disclaimer": "Never interpret the absence of data as evidence of fairness.",
            "contingency_table": {
                "group_a_overridden": a_overridden,
                "group_a_concurred": a_not_overridden,
                "group_b_overridden": b_overridden,
                "group_b_concurred": b_not_overridden,
            },
        }

    try:
        odds_ratio, p_value = fisher_exact(table, alternative="two-sided")
    except Exception as exc:
        return {"error": f"Fisher exact calculation failed: {exc}", "contingency_table": table}

    import math
    if math.isinf(odds_ratio):
        odds_ratio_val = "Inf (> 99.0)"
    elif math.isnan(odds_ratio):
        odds_ratio_val = "Undefined"
    else:
        odds_ratio_val = round(float(odds_ratio), 4)

    is_significant = (p_value < 0.05)
    flag = (
        "STATISTICAL DISPARITY DETECTED — REVIEW REQUIRED"
        if is_significant else
        "NO STATISTICAL DISPARITY DETECTED"
    )

    a_rate = round(a_overridden / total_a, 4) if total_a > 0 else 0.0
    b_rate = round(b_overridden / total_b, 4) if total_b > 0 else 0.0
    rate_diff = round(abs(a_rate - b_rate), 4)

    interpretation = (
        f"Recruiters overrode recommendations away from candidates in {proxy_group_a} at a rate of {int(a_rate*100)}%, "
        f"compared to {int(b_rate*100)}% for {proxy_group_b} (delta: {int(rate_diff*100)}% percentage points, p = {round(p_value, 6)}). "
        f"This statistical difference meets the significance threshold for human review."
        if is_significant else
        f"Recruiter override rates for {proxy_group_a} ({int(a_rate*100)}%) and {proxy_group_b} ({int(b_rate*100)}%) "
        f"did not exhibit a statistically significant difference (p = {round(p_value, 4)})."
    )

    return {
        "group_a": proxy_group_a,
        "group_b": proxy_group_b,
        "group_a_count": total_a,
        "group_b_count": total_b,
        "group_a_override_rate": a_rate,
        "group_b_override_rate": b_rate,
        "rate_difference": rate_diff,
        "odds_ratio": odds_ratio_val,
        "p_value": round(float(p_value), 6),
        "is_significant": is_significant,
        "flag": flag,
        "interpretation": interpretation,
        "disclaimer": "Observed disparity is an audit signal requiring review, not proof of discrimination.",
        "contingency_table": {
            "group_a_overridden": a_overridden,
            "group_a_concurred": a_not_overridden,
            "group_b_overridden": b_overridden,
            "group_b_concurred": b_not_overridden,
        },
    }
