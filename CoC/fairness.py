"""Impact ratios: does any group advance, or score well, much less often?

Follows the arithmetic published for New York City's Local Law 144 bias audits:

    selection rate  = selected in group / applicants in group
    scoring rate    = applicants in group above the median score / applicants in group
    impact ratio    = the group's rate / the highest group's rate

A ratio under 0.80 is flagged for human review, after the "four-fifths rule". That
rule is a screening convention, not a legal finding, and passing it is not proof
of fairness. This is an internal check and not an independent bias audit.

Groups smaller than MIN_GROUP_SIZE are withheld, both because a rate over three
people means nothing and because it could reveal one person's declaration.
Nothing here feeds back into scoring; it only reads results after the fact.
"""
from statistics import median
from typing import Any, Dict, List

MIN_GROUP_SIZE = 5
FOUR_FIFTHS = 0.80


def _fisher_p(a_yes, a_n, b_yes, b_n):
    from scipy.stats import fisher_exact
    return round(float(fisher_exact([[a_yes, a_n - a_yes], [b_yes, b_n - b_yes]])[1]), 4)


def impact_table(records: List[Dict[str, Any]], attribute: str, outcome: str) -> Dict[str, Any]:
    """Rates and impact ratios for one attribute. `outcome` is a boolean key."""
    groups: Dict[str, List[bool]] = {}
    for r in records:
        if r.get(attribute):
            groups.setdefault(r[attribute], []).append(bool(r[outcome]))
    shown = {g: v for g, v in groups.items() if len(v) >= MIN_GROUP_SIZE}
    result = {"rows": [], "groups_withheld": len(groups) - len(shown), "status": "OK"}

    if len(shown) < 2:
        result["status"] = "INSUFFICIENT_DATA"
        return result
    rates = {g: sum(v) / len(v) for g, v in shown.items()}
    best = max(rates, key=lambda g: (rates[g], len(shown[g]), g))
    if rates[best] == 0:
        result["status"] = "NO_POSITIVE_OUTCOMES"
        return result

    for g in sorted(shown, key=lambda g: (-rates[g], g)):
        ratio = rates[g] / rates[best]
        result["rows"].append({
            "group": g, "applicants": len(shown[g]), "positive": sum(shown[g]),
            "rate": round(rates[g], 4), "impact_ratio": round(ratio, 4),
            "is_reference": g == best,
            "below_four_fifths": ratio < FOUR_FIFTHS,
            "p_value": None if g == best else _fisher_p(
                sum(shown[g]), len(shown[g]), sum(shown[best]), len(shown[best])),
        })
    if any(r["below_four_fifths"] for r in result["rows"]):
        result["status"] = "REVIEW"
    return result


def tied_at_median(records: List[Dict[str, Any]]) -> int:
    """People scoring exactly the median, who by definition are not above it."""
    if not records:
        return 0
    middle = median(r["score"] for r in records)
    return sum(r["score"] == middle for r in records)


def analyse(records: List[Dict[str, Any]], attributes: Dict[str, str]) -> List[Dict[str, Any]]:
    """Selection-rate and scoring-rate tables for each {key: label} attribute."""
    if not records:
        return []
    middle = median(r["score"] for r in records)
    enriched = [dict(r, above_median=r["score"] > middle) for r in records]
    return [{
        "attribute": key, "label": label,
        "selection": impact_table(enriched, key, "selected"),
        "scoring": impact_table(enriched, key, "above_median"),
    } for key, label in attributes.items()]
