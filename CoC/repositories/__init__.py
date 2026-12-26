"""Tenant-scoped data access for GlassBox.

Why this package exists
-----------------------
GlassBox keeps every organization's candidates, jobs, decisions, compliance
declarations and audit runs in one database. Before this layer, each API handler
wrote its own SQL, so "which organization am I allowed to see?" was answered
independently in more than a hundred places -- and in practice was not answered
at all. This package makes that question have exactly one answer.

The contract
------------
1. Every function that touches a tenant-owned table takes an ``OrgContext`` and
   resolves it through ``require_org``.
2. No tenant-scoped function has a branch that omits the organization filter. A
   missing context raises ``TenantScopeError``; it never degrades into a global
   query.
3. A row belonging to another organization is reported as absent, so a
   cross-organization request becomes a 404 rather than a leak.
4. Connections are owned by the caller and passed in, so this package never
   imports ``api`` and the dependency direction stays one-way.

What this layer is not
----------------------
It holds no scoring, ranking, matching, evidence or audit methodology. Scoring
weights stay in ``engine``, semantic matching in ``nlp_matcher``, the merit
allowlist in ``protected_attributes`` and the stability methodology in
``resume_stability``. Moving data in and out of tables is all that happens here.

Known limitation (documented, deliberately not fixed in this phase)
-------------------------------------------------------------------
``candidate_core.id`` is still a single-column primary key, so candidate ids are
unique across the whole database rather than per organization. Two organizations
therefore cannot both hold a candidate called ``C01`` yet. Scoping is enforced
in full; only physical id reuse is blocked, and lifting it means rebuilding the
primary key, which is a separate breaking migration.
"""
from . import (  # noqa: F401
    erasure,
    accounts,
    applicants,
    candidates,
    conflicts,
    decide_first,
    demo,
    feedback,
    identity_migration,
    identity_schema,
    jobs,
    ledger,
    organizations,
    overrides,
    protected_attributes,
    schema,
    selections,
    stability,
    timeline,
    verification,
)
from .base import (  # noqa: F401
    DEFAULT_ORGANIZATION_ID,
    DEFAULT_ORGANIZATION_NAME,
    OrgContext,
    TenantScopeError,
    default_org_context,
    require_org,
)
from .applicants import _apply_schema as apply_applicant_schema  # noqa: F401
from .decide_first import _apply_schema as apply_decide_first_schema  # noqa: F401
from .identity_migration import apply_identity_migration  # noqa: F401
from .identity_schema import apply_identity_schema  # noqa: F401
from .ledger import _apply_schema as apply_ledger_schema  # noqa: F401
from .schema import apply_tenancy_schema  # noqa: F401

__all__ = [
    "DEFAULT_ORGANIZATION_ID",
    "DEFAULT_ORGANIZATION_NAME",
    "OrgContext",
    "TenantScopeError",
    "apply_decide_first_schema",
    "apply_identity_migration",
    "apply_identity_schema",
    "apply_ledger_schema",
    "apply_tenancy_schema",
    "candidates",
    "conflicts",
    "decide_first",
    "default_org_context",
    "demo",
    "feedback",
    "identity_migration",
    "identity_schema",
    "jobs",
    "accounts",
    "applicants",
    "ledger",
    "organizations",
    "overrides",
    "protected_attributes",
    "require_org",
    "schema",
    "selections",
    "stability",
    "timeline",
    "verification",
]
