"""
GlassBox Protected Attribute Firewall.

Candidate-declared community and disability information is handled by a pipeline
that is deliberately separate from merit evaluation:

    Candidate Declaration -> Protected Attribute Storage -> Compliance / Accommodation / Audit

Nothing in this module feeds the merit pipeline (AI evidence extraction, semantic
matching, assessment, experience, the deterministic 50/30/20 score, or ranking).

Two mechanisms enforce that separation:

1. build_ai_candidate_payload() constructs the candidate payload for the merit
   pipeline from an explicit ALLOWLIST. It never copies a candidate record and
   deletes fields afterwards, so a newly added protected column cannot leak by
   being forgotten.
2. assert_merit_only() is a runtime guard used at the boundaries (in particular
   immediately before anything is sent to Gemini). It raises rather than
   silently stripping, so a leak is a loud failure instead of a quiet one.

These attributes are only ever populated from what a candidate declares. Nothing
here infers community or disability from names, addresses, pincodes, colleges,
photos, resume language, email, phone, Gemini output, or semantic similarity.
"""

from typing import Any, Dict, Iterable, List, Mapping, Optional

from pydantic import BaseModel, Field, field_validator


# ---------------------------------------------------------------------------
# The protected set
# ---------------------------------------------------------------------------

PROTECTED_FIELDS = frozenset({
    "community_category",
    "community_certificate_ref",
    "disability_status",
    "disability_category",
    "disability_percentage",
    "udid_certificate_ref",
    "accommodation_request",
    "consent_given",
    "verification_status",
})

# Merit-only fields the existing pipeline actually consumes. This is an
# allowlist: anything not named here never reaches AI, matching or scoring.
AI_CANDIDATE_FIELDS = (
    "candidate_id",
    "resume_text",
    "skills",
    "experience",
    "projects",
    "assessment_answers",
    "assessment_score",
)

COMMUNITY_CATEGORIES = ("BC", "BCM", "MBC_DNC", "SC", "ST", "Other", "Prefer not to disclose")
DISABILITY_STATUSES = ("Yes", "No", "Prefer not to disclose")
VERIFICATION_STATUSES = ("Not provided", "Pending", "Verified", "Needs review")

# Values a candidate may choose that mean "no disclosure". Kept here so the
# storage layer and the API agree on what counts as an actual declaration.
NON_DISCLOSURE_VALUES = frozenset({None, "", "Prefer not to disclose"})


class ProtectedAttributeLeak(RuntimeError):
    """Raised when protected data reaches a merit-pipeline boundary."""


# ---------------------------------------------------------------------------
# Storage model
# ---------------------------------------------------------------------------

class CandidateProtectedAttributes(BaseModel):
    """Candidate-declared protected attributes, stored apart from merit data."""

    candidate_id: str = Field(..., description="Candidate this declaration belongs to")

    community_category: Optional[str] = Field(
        None, description="One of: " + ", ".join(COMMUNITY_CATEGORIES))
    community_certificate_ref: Optional[str] = Field(
        None, description="Reference to a community certificate; not verified by this system")

    disability_status: Optional[str] = Field(
        None, description="One of: " + ", ".join(DISABILITY_STATUSES))
    disability_category: Optional[str] = Field(
        None, description="Candidate-declared disability category, e.g. Locomotor")
    disability_percentage: Optional[float] = Field(
        None, ge=0, le=100, description="Candidate-declared percentage, 0-100")
    udid_certificate_ref: Optional[str] = Field(
        None, description="Reference to a UDID certificate; not verified by this system")

    accommodation_request: Optional[str] = Field(
        None, description="Accommodation the candidate asks for during the process")

    consent_given: bool = Field(
        False, description="Candidate consent to store and use this information for compliance")
    verification_status: str = Field(
        "Not provided", description="System-controlled: " + ", ".join(VERIFICATION_STATUSES))

    @field_validator("community_category")
    @classmethod
    def _valid_community(cls, v: Optional[str]) -> Optional[str]:
        if v not in (None, "") and v not in COMMUNITY_CATEGORIES:
            raise ValueError(f"community_category must be one of {COMMUNITY_CATEGORIES}")
        return v or None

    @field_validator("disability_status")
    @classmethod
    def _valid_disability_status(cls, v: Optional[str]) -> Optional[str]:
        if v not in (None, "") and v not in DISABILITY_STATUSES:
            raise ValueError(f"disability_status must be one of {DISABILITY_STATUSES}")
        return v or None

    @field_validator("verification_status")
    @classmethod
    def _valid_verification(cls, v: str) -> str:
        if v not in VERIFICATION_STATUSES:
            raise ValueError(f"verification_status must be one of {VERIFICATION_STATUSES}")
        return v

    def has_declaration(self) -> bool:
        """True when the candidate actually declared something (not just blanks)."""
        declared = (
            self.community_category,
            self.community_certificate_ref,
            self.disability_status,
            self.disability_category,
            self.udid_certificate_ref,
            self.accommodation_request,
        )
        if any(value not in NON_DISCLOSURE_VALUES for value in declared):
            return True
        return self.disability_percentage is not None


def resolve_verification_status(
    community_certificate_ref: Optional[str],
    udid_certificate_ref: Optional[str],
) -> str:
    """System-controlled verification status.

    A supplied certificate reference means the declaration is awaiting review
    ("Pending"). No certificate reference means "Not provided". Actual
    certificate verification is deliberately out of scope here, so this never
    returns "Verified" -- only an authorised workflow may set that.
    """
    if (community_certificate_ref or "").strip() or (udid_certificate_ref or "").strip():
        return "Pending"
    return "Not provided"


# ---------------------------------------------------------------------------
# The firewall
# ---------------------------------------------------------------------------

def _read(record: Any, *names: str, default: Any = None) -> Any:
    """Read the first present key/attribute from a dict, sqlite3.Row or object."""
    for name in names:
        if isinstance(record, Mapping):
            if name in record:
                return record[name]
            continue
        keys = getattr(record, "keys", None)
        if callable(keys):
            try:
                if name in record.keys():
                    return record[name]
                continue
            except Exception:
                pass
        if hasattr(record, name):
            return getattr(record, name)
    return default


def _coerce_experience(value: Any) -> float:
    """Years of experience as a number.

    Stored candidates hold a numeric value; callers passing a plain dict may use
    a human phrase such as "3 years", so the leading number is taken from text.
    """
    if value is None or value == "":
        return 0.0
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    import re as _re
    match = _re.search(r"\d+(?:\.\d+)?", str(value))
    return float(match.group(0)) if match else 0.0


def build_ai_candidate_payload(
    candidate: Any,
    *,
    resume_text: Optional[str] = None,
    skills: Optional[List[str]] = None,
    projects: Optional[List[str]] = None,
    assessment_answers: Optional[Any] = None,
    assessment_score: Optional[float] = None,
) -> Dict[str, Any]:
    """Build the merit-only candidate payload for AI, matching and scoring.

    Every field is named explicitly. There is intentionally no
    ``{**candidate}``-then-delete step: fields are copied in one at a time, so a
    protected column added later cannot ride along.

    Keyword arguments let a caller supply values held outside candidate_core
    (for example assessment answers), still through the allowlist.
    """
    candidate_id = _read(candidate, "candidate_id", "id", default="") or ""

    payload: Dict[str, Any] = {
        "candidate_id": str(candidate_id),
        "resume_text": resume_text if resume_text is not None else (_read(candidate, "resume_text", "raw_resume_text") or ""),
        "skills": list(skills if skills is not None else (_read(candidate, "skills", default=[]) or [])),
        "experience": _coerce_experience(_read(candidate, "experience", "years_experience", default=0.0)),
        "projects": list(projects if projects is not None else (_read(candidate, "projects", "evidence_snippets", default=[]) or [])),
        "assessment_answers": assessment_answers if assessment_answers is not None else (_read(candidate, "assessment_answers", default=None)),
        "assessment_score": float(
            assessment_score if assessment_score is not None
            else (_read(candidate, "assessment_score", default=0.0) or 0.0)
        ),
    }

    # Cheap self-check: the builder's own output must satisfy the guard.
    assert_merit_only(payload, context="build_ai_candidate_payload")
    return payload


def _scan(value: Any, context: str, path: str = "") -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if isinstance(key, str) and key in PROTECTED_FIELDS:
                raise ProtectedAttributeLeak(
                    f"Protected field '{key}' reached {context}"
                    + (f" at {path}" if path else "")
                )
            _scan(item, context, f"{path}.{key}" if path else str(key))
    elif isinstance(value, (list, tuple, set)):
        for index, item in enumerate(value):
            _scan(item, context, f"{path}[{index}]")
    elif isinstance(value, str):
        for field in PROTECTED_FIELDS:
            if field in value:
                raise ProtectedAttributeLeak(
                    f"Protected field name '{field}' appears in text sent to {context}"
                    + (f" at {path}" if path else "")
                )


def assert_merit_only(payload: Any, context: str = "the merit pipeline") -> Any:
    """Raise ProtectedAttributeLeak if protected data appears in `payload`.

    Checks dictionary keys at any depth, and scans strings for protected field
    names (used on fully rendered prompts just before they reach Gemini). It
    raises instead of stripping: a leak should fail loudly, not be papered over.
    """
    _scan(payload, context)
    return payload


def merit_field_names() -> Iterable[str]:
    return AI_CANDIDATE_FIELDS
