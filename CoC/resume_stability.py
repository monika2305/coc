"""
Resume Stability Audit: content-preserving perturbations and stability metrics.

Motivation: presentation and formatting of a resume carry no information about a
candidate's merit, so re-presenting the same information should not change what
the evaluation pipeline concludes. This module generates controlled perturbations
that keep the substantive content identical and only alter presentation, so the
existing pipeline can be re-run on each and compared.

Scope and honesty about it:
  * Perturbations only rearrange or renormalise presentation. They never add,
    remove or reword substantive content -- preserves_content() checks that.
  * Nothing here scores anything. Scoring stays in engine.py, extraction stays in
    api.extract_candidate_from_text, matching stays in nlp_matcher. This module
    supplies inputs and computes differences between outputs.
  * A result describes stability under the four perturbations tested here and
    nothing more. It is a review signal, not a finding about bias.
"""

import re
from typing import Any, Dict, List, Optional, Tuple

# The four perturbations in this scope, in the order they are reported.
PERTURBATION_TYPES = (
    "whitespace_normalization",
    "heading_case_normalization",
    "section_reordering",
    "pdf_round_trip",
)

PERTURBATION_LABELS = {
    "whitespace_normalization": "Whitespace normalization",
    "heading_case_normalization": "Heading-case normalization",
    "section_reordering": "Section reordering",
    "pdf_round_trip": "PDF round-trip",
}

# A score move below this is not material. Same threshold the existing
# re-analysis audit uses to decide whether a score change is worth reporting.
SCORE_MATERIALITY_THRESHOLD = 0.005


# ---------------------------------------------------------------------------
# Perturbations
# ---------------------------------------------------------------------------

def _looks_like_heading(line: str) -> bool:
    """Heading heuristic: a short line that is all caps or ends with a colon."""
    stripped = line.strip()
    if not stripped or len(stripped) > 60:
        return False
    if stripped.endswith(":"):
        return True
    letters = [ch for ch in stripped if ch.isalpha()]
    return bool(letters) and all(ch.isupper() for ch in letters)


def whitespace_normalization(text: str) -> str:
    """Collapse runs of spaces/tabs and blank lines; strip trailing spaces.

    Words, their order and their line membership are untouched.
    """
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in (text or "").splitlines()]
    out: List[str] = []
    for line in lines:
        if not line and out and not out[-1]:
            continue  # collapse consecutive blank lines
        out.append(line)
    return "\n".join(out).strip()


def heading_case_normalization(text: str) -> str:
    """Rewrite heading lines to Title Case.

    Only lines identified as headings change, and only their letter casing:
    no word is added, removed or reordered.
    """
    out = []
    for line in (text or "").splitlines():
        if _looks_like_heading(line):
            stripped = line.strip()
            trailing_colon = stripped.endswith(":")
            core = stripped[:-1] if trailing_colon else stripped
            retitled = " ".join(w.capitalize() if w.isalpha() or w.isupper() else w
                                for w in core.split(" "))
            out.append(retitled + (":" if trailing_colon else ""))
        else:
            out.append(line)
    return "\n".join(out)


def split_sections(text: str) -> List[Tuple[Optional[str], List[str]]]:
    """Split text into (heading, body lines) sections; a preamble has heading None."""
    sections: List[Tuple[Optional[str], List[str]]] = []
    current_heading: Optional[str] = None
    current: List[str] = []
    for line in (text or "").splitlines():
        if _looks_like_heading(line):
            if current_heading is not None or any(l.strip() for l in current):
                sections.append((current_heading, current))
            current_heading, current = line, []
        else:
            current.append(line)
    if current_heading is not None or any(l.strip() for l in current):
        sections.append((current_heading, current))
    return sections


def section_reordering(text: str) -> str:
    """Move the last titled section ahead of the first titled section.

    Sections keep their own contents verbatim; only their order changes, which
    is exactly the kind of presentation choice that should not matter. Text with
    fewer than two titled sections is returned unchanged (reported as such).
    """
    sections = split_sections(text)
    titled = [i for i, (heading, _) in enumerate(sections) if heading is not None]
    if len(titled) < 2:
        return text or ""
    first, last = titled[0], titled[-1]
    reordered = list(sections)
    moved = reordered.pop(last)
    reordered.insert(first, moved)
    lines: List[str] = []
    for heading, body in reordered:
        if heading is not None:
            lines.append(heading)
        lines.extend(body)
    return "\n".join(lines).strip()


def pdf_round_trip(text: str) -> str:
    """Render the text into a real PDF and extract it again with PyMuPDF.

    This exercises the actual parser the product uses on uploads, so it catches
    instability introduced by PDF text extraction itself (line breaks, spacing,
    ligatures) rather than by our own string handling. Uses the existing
    PyMuPDF dependency; no new library.
    """
    import pymupdf  # already a project dependency (resume parsing + audit report)

    source = text or ""
    doc = pymupdf.open()
    page = doc.new_page()
    # Generous margins and a plain font so wrapping stays predictable.
    rect = pymupdf.Rect(56, 56, page.rect.width - 56, page.rect.height - 56)
    remaining = source
    while True:
        overflow = page.insert_textbox(rect, remaining, fontname="helv", fontsize=10)
        if overflow >= 0:
            break
        # Negative return means it did not fit: continue on a new page.
        fitted_chars = len(remaining)
        while fitted_chars > 0:
            trial = pymupdf.open()
            trial_page = trial.new_page()
            if trial_page.insert_textbox(rect, remaining[:fitted_chars], fontname="helv", fontsize=10) >= 0:
                trial.close()
                break
            trial.close()
            fitted_chars = int(fitted_chars * 0.8)
        if fitted_chars <= 0:
            break
        page.insert_textbox(rect, remaining[:fitted_chars], fontname="helv", fontsize=10)
        remaining = remaining[fitted_chars:]
        if not remaining.strip():
            break
        page = doc.new_page()

    data = doc.tobytes()
    doc.close()

    reread = pymupdf.open(stream=data, filetype="pdf")
    extracted = "".join(p.get_text() + "\n" for p in reread)
    reread.close()
    return extracted.strip()


PERTURBATION_FUNCTIONS = {
    "whitespace_normalization": whitespace_normalization,
    "heading_case_normalization": heading_case_normalization,
    "section_reordering": section_reordering,
    "pdf_round_trip": pdf_round_trip,
}


def generate_perturbations(text: str) -> List[Dict[str, Any]]:
    """Build all four perturbations of `text`.

    A perturbation that fails (for example PDF rendering) is reported with its
    error rather than dropped, so an audit never silently tests fewer cases.
    """
    results = []
    for kind in PERTURBATION_TYPES:
        try:
            perturbed = PERTURBATION_FUNCTIONS[kind](text)
            results.append({
                "perturbation_type": kind,
                "label": PERTURBATION_LABELS[kind],
                "text": perturbed,
                "changed_text": perturbed != (text or ""),
                "error": None,
            })
        except Exception as e:
            results.append({
                "perturbation_type": kind,
                "label": PERTURBATION_LABELS[kind],
                "text": None,
                "changed_text": False,
                "error": f"{type(e).__name__}: {e}",
            })
    return results


# ---------------------------------------------------------------------------
# Content preservation
# ---------------------------------------------------------------------------

def content_tokens(text: str) -> List[str]:
    """Lowercased alphanumeric tokens: the substantive content of the resume."""
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def preserves_content(original: str, perturbed: str) -> bool:
    """True when both texts carry exactly the same multiset of content tokens.

    Presentation may change freely; words and numbers may not. PDF extraction
    can re-wrap lines, which this tolerates because tokens are compared without
    regard to line structure.
    """
    return sorted(content_tokens(original)) == sorted(content_tokens(perturbed))


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

def evidence_state_map(matches: List[Dict[str, Any]]) -> Dict[str, str]:
    return {m.get("requirement"): m.get("state") for m in (matches or [])}


def compare_states(baseline: Dict[str, str], perturbed: Dict[str, str]) -> List[Dict[str, str]]:
    """Requirements whose evidence state changed."""
    flips = []
    for requirement in baseline:
        before, after = baseline.get(requirement), perturbed.get(requirement)
        if before != after:
            flips.append({"requirement": requirement, "from": before, "to": after})
    return flips


def skills_delta(baseline: List[str], perturbed: List[str]) -> Dict[str, List[str]]:
    before, after = {s for s in baseline or []}, {s for s in perturbed or []}
    return {"added": sorted(after - before), "removed": sorted(before - after)}


def verdict_for(max_score_delta: float, max_rank_delta: int, state_flips: int) -> str:
    """PASS only when nothing moved materially under the tested perturbations."""
    stable = (
        abs(max_score_delta) < SCORE_MATERIALITY_THRESHOLD
        and max_rank_delta == 0
        and state_flips == 0
    )
    return "PASS" if stable else "REVIEW"


def verdict_interpretation(verdict: str, perturbation_count: int) -> str:
    if verdict == "PASS":
        return (
            f"Stability review signal: no material change across {perturbation_count} tested "
            "presentation perturbations. Score, rank and requirement evidence stayed the same. "
            "This covers the perturbations tested here and says nothing about untested ones."
        )
    return (
        f"Stability review signal: at least one of {perturbation_count} tested presentation "
        "perturbations changed the score, the rank or the requirement evidence, although the "
        "candidate's substantive content was unchanged. Worth a human look at the affected rows."
    )
