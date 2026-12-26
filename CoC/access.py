"""Who may call what. One table, enforced before any endpoint runs.

Every route is listed below as public or with the permission it needs. A route
missing from the table is refused, so a new endpoint cannot be exposed by
forgetting to think about it (and test_roles.py fails until it is listed).

Until the first account is created there is nobody to sign in, so GlassBox runs
as the local demo it always was, limited by security.py. Creating an account ends
that for good: suspending every account does not reopen the workspace.
"""
from contextvars import ContextVar

from fastapi import HTTPException, Request

import passwords
import repositories

VIEW = "view"            # blind rankings, evidence and the audit trail
HIRE = "hire"            # change roles and candidates, record decisions
IDENTITY = "identity"    # reveal candidates and see who they are
REVIEW = "review"        # answer review requests, approve suggested AI improvements
IMPACT = "impact"        # selection rates by group, small groups hidden
PROTECTED = "protected"  # one person's declared community or disability
ADMIN = "admin"          # scoring formula, demo data, wiping history
CANDIDATE = "candidate"  # the applicant, proven by their private link, not a role
PUBLIC = None

# Duties are split on purpose. The recruiter whose decision is questioned cannot
# close that question, and nobody who makes hiring decisions, the admin included,
# can read an individual's protected declaration.
ROLES = {
    "admin": {VIEW, HIRE, IDENTITY, REVIEW, IMPACT, ADMIN},
    "recruiter": {VIEW, HIRE, IDENTITY},
    "reviewer": {VIEW, REVIEW, IMPACT},
    "compliance": {VIEW, IMPACT, PROTECTED},
}

_TABLE = {
    PUBLIC: """
        GET  /health
        POST /auth/sign-in
        POST /auth/demo
        POST /auth/sign-out
        GET  /auth/me
        GET  /auth/linkedin/callback
        GET  /job/{job_id}
        GET  /job/{job_id}/assessment
        POST /candidate/apply
        GET  /candidate/assessment
        GET  /protected-attributes/allowed-values
    """,
    CANDIDATE: """
        GET  /application
        DELETE /application
        POST /candidate/assessment/submit
        GET  /candidate/status/{candidate_id}
        GET  /candidate/{candidate_id}/explanation
        POST /candidate/{candidate_id}/review-request
        POST /candidate/{candidate_id}/protected-attributes
    """,
    VIEW: """
        GET  /jobs
        GET  /evaluation-criteria
        GET  /rank
        POST /rank
        GET  /rank/{job_id}
        GET  /xray/{candidate_id}
        POST /xray/{candidate_id}
        GET  /candidate/{candidate_id}/evidence
        GET  /candidate/{candidate_id}/evidence-sources
        GET  /candidate/{candidate_id}/timeline
        GET  /candidate/{candidate_id}/conflicts
        GET  /candidate/{candidate_id}/stability-audit
        GET  /candidate/{candidate_id}/reanalysis-history
        GET  /candidates/compare
        GET  /job/{job_id}/selections
        GET  /job/{job_id}/semantic-heatmap
        GET  /job/{job_id}/audit-report
        GET  /job/{job_id}/audit-report/preview
        GET  /overrides
        POST /override-audit
        GET  /override-audit/summary
        GET  /identity-audit
        GET  /audit-ledger
        GET  /audit-ledger/verify
        GET  /audit-ledger/export
        GET  /review-requests
        GET  /job/{job_id}/decide-first
        GET  /ai/feedback
        POST /ai/learning-analysis
        POST /ai/evaluate-system
    """,
    HIRE: """
        POST /job/create
        PUT  /job/{job_id}
        POST /job/{job_id}/update
        POST /candidates/bulk
        POST /ai/analyze-jd
        POST /ai/analyze-resume
        POST /ai/match-candidate
        POST /ai/skill-intelligence
        POST /ai/feedback
        POST /candidate/{candidate_id}/reanalyze
        POST /candidate/{candidate_id}/stability-audit
        POST /candidate/selection/toggle
        POST /candidate/selection/update-status
        POST /override
        POST /job/{job_id}/decide-first
        POST /decide-first/{case_id}/choice
        POST /decide-first/{case_id}/outcome
        POST /conflict/{conflict_id}/review
    """,
    IDENTITY: """
        GET  /candidate/{candidate_id}/identity
        POST /candidate/{candidate_id}/reveal
        POST /candidate/{candidate_id}/private-link
        POST /verification/request
        POST /verification/{req_id}/consent
        POST /verification/{req_id}/linkedin/connect
        POST /verification/{req_id}/document
        POST /verification/{req_id}/analyze
        POST /verification/{req_id}/review
        GET  /verification/{candidate_id}
        GET  /verification/by-request/{req_id}
        GET  /verification/{req_id}/timeline
        GET  /auth/linkedin/login
    """,
    REVIEW: """
        POST /candidate/{candidate_id}/review-request/resolve
        POST /ai/improvements/approve
    """,
    IMPACT: "GET /job/{job_id}/impact-ratios",
    PROTECTED: "GET /candidate/{candidate_id}/protected-attributes",
    ADMIN: """
        POST   /evaluation-criteria
        POST   /seed-sample
        POST   /reset
        DELETE /overrides
    """,
}
POLICY = {tuple(line.split()): permission
          for permission, lines in _TABLE.items() for line in lines.strip().splitlines()}

# The signed-in person for this request, set by actors.ActorMiddleware.
current_user = ContextVar("glassbox_user", default=None)


def allowed(permission) -> bool:
    """Whether the signed-in person has a permission. Before any account exists
    there is no signed-in person, and security.py decides instead."""
    user = current_user.get()
    return user is None or permission in ROLES.get(user["role"], ())


def require(permission) -> None:
    if not allowed(permission):
        raise HTTPException(403, "Your role (%s) does not allow this." % current_user.get()["role"])


APPLICATION_HEADER = "X-Application-Token"


def require_applicant(request: Request, get_conn, organization, candidate_id=None):
    """Return whose application this is, or refuse.

    ``candidate_id`` is the one the request names; it must be the link's own. A
    signed-in recruiter does not pass: acting as a candidate is not a hiring right.
    Before any account exists the local operator may act for demo candidates.
    """
    import security  # it depends on this module

    token = request.headers.get(APPLICATION_HEADER, "")
    if token:
        conn = get_conn()
        try:
            owner = repositories.applicants.find_by_link(conn, organization(), passwords.token_id(token))
        finally:
            conn.close()
        if owner and candidate_id in (None, owner):
            return owner
    elif (candidate_id and security.preauth_allows(request, security.OP_ACT_FOR_CANDIDATE)
          and not sign_in_required(get_conn, organization)):
        return candidate_id
    raise HTTPException(401, "Open this page with your private application link.")


def sign_in_required(get_conn, organization) -> bool:
    conn = get_conn()
    try:
        return repositories.accounts.any_exist(conn, organization())
    finally:
        conn.close()


def build_guard(get_conn, organization):
    def guard(request: Request):
        path = request.scope["route"].path
        try:
            permission = POLICY[(request.method, path)]
        except KeyError:
            raise HTTPException(403, "This endpoint has no access rule, so it is closed.") from None
        if permission is PUBLIC:
            return
        if permission == CANDIDATE:
            # The submission names its candidate in the body, so its handler checks.
            if path != "/candidate/assessment/submit":
                request.state.applicant = require_applicant(
                    request, get_conn, organization, request.path_params.get("candidate_id"))
            return
        if current_user.get() is None and sign_in_required(get_conn, organization):
            raise HTTPException(401, "Sign in to continue.")
        require(permission)
    return guard
