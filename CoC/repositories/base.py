"""Tenancy primitives shared by every repository module.

GlassBox stores every organization's data in one SQLite database. The only
thing that keeps one organization's candidates out of another organization's
ranking is that every tenant-owned read and write carries an organization id.
This module holds that contract so it is stated once, in one place:

* ``OrgContext`` is the only accepted way to express "which organization".
* ``require_org`` is called at the top of every tenant-scoped repository
  function. A missing, empty or wrong-typed context raises ``TenantScopeError``
  instead of silently falling back to a global query.

There is deliberately no "current organization" global and no default argument
value for a context parameter. A caller that does not know which organization
it is acting for must not be able to read tenant data by accident.

Authentication is out of scope here (Phase 1A is data access only). Until real
sign-in exists, API handlers act for the single default organization and say so
explicitly by calling :func:`default_org_context`.

This module imports nothing from ``api``; the dependency runs one way only
(api -> repositories), so repositories stay importable and testable on their own.
"""
from dataclasses import dataclass

# The single organization that every pre-tenancy row is backfilled into, and the
# organization that unauthenticated API handlers act for until real sign-in
# exists. It is flagged is_demo so demo-only operations (reset / seed) can
# refuse to run against a real customer organization later.
DEFAULT_ORGANIZATION_ID = "org_default"
DEFAULT_ORGANIZATION_NAME = "GlassBox Demo Workspace"
DEFAULT_ORGANIZATION_IS_DEMO = 1


class TenantScopeError(RuntimeError):
    """Raised when a tenant-scoped repository call has no usable organization.

    This is a programming error, not a user error: it means a caller reached a
    tenant-owned table without saying which organization it was acting for.
    It is a hard failure precisely so that the unscoped query is never run.
    """


@dataclass(frozen=True)
class OrgContext:
    """Identifies the organization a repository call is acting for."""

    organization_id: str

    def __post_init__(self):
        if not isinstance(self.organization_id, str) or not self.organization_id.strip():
            raise TenantScopeError(
                "OrgContext requires a non-empty organization id, got %r" % (self.organization_id,)
            )


def default_org_context() -> OrgContext:
    """Context for the single default organization.

    Every call site that uses this is a place that will need a real
    authenticated organization once sign-in exists, so the calls are easy to
    find by searching for this function name.
    """
    return OrgContext(DEFAULT_ORGANIZATION_ID)


def require_org(ctx) -> str:
    """Return the organization id from ``ctx`` or raise ``TenantScopeError``.

    A bare string is rejected on purpose. Accepting one would make it easy to
    pass a candidate id or job id into the organization slot by mistake, which
    is exactly the class of bug tenancy scoping exists to prevent.
    """
    if ctx is None:
        raise TenantScopeError(
            "A tenant-scoped repository call requires an OrgContext; got None. "
            "Pass repositories.default_org_context() if you mean the default organization."
        )
    if not isinstance(ctx, OrgContext):
        raise TenantScopeError(
            "A tenant-scoped repository call requires an OrgContext instance, got %s. "
            "Bare ids are rejected so an entity id cannot be passed as an organization."
            % type(ctx).__name__
        )
    return ctx.organization_id
