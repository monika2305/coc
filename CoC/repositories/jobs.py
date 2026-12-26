"""Job opening reads, always scoped to one organization.

``resolve_job_id`` is the important one: job references arrive from clients as
either the canonical id (``job_001``) or the human job code (``GH-2026-001``),
and rows must always be stored under the canonical id. Resolving through here
keeps the id/code ambiguity at the edge instead of inside stored data.
"""
from .base import require_org


def get_job(conn, ctx, job_ref):
    """A job in this organization, addressed by canonical id or job code."""
    org_id = require_org(ctx)
    return conn.execute(
        "SELECT * FROM job_openings WHERE organization_id = ? AND (id = ? OR job_code = ?)",
        (org_id, job_ref, job_ref),
    ).fetchone()


def resolve_job_id(conn, ctx, job_ref, default=None):
    """Canonical job id for a reference that may be an id or a job code.

    Returns ``default`` when the reference matches no job in this organization,
    so a caller writing a row for an unknown job behaves exactly as it did
    before tenancy existed rather than failing in a new way.
    """
    row = get_job(conn, ctx, job_ref)
    if row is None:
        return default
    return row["id"]


def list_jobs(conn, ctx, order_by_created_desc=True):
    org_id = require_org(ctx)
    order = "created_at DESC, id" if order_by_created_desc else "id ASC"
    return conn.execute(
        "SELECT * FROM job_openings WHERE organization_id = ? ORDER BY %s" % order,
        (org_id,),
    ).fetchall()


def list_job_ids(conn, ctx):
    org_id = require_org(ctx)
    return [
        r["id"]
        for r in conn.execute(
            "SELECT id FROM job_openings WHERE organization_id = ? ORDER BY id ASC",
            (org_id,),
        ).fetchall()
    ]


def count_jobs(conn, ctx) -> int:
    org_id = require_org(ctx)
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM job_openings WHERE organization_id = ?", (org_id,)
    ).fetchone()
    return int(row["c"]) if row else 0


def next_job_id(conn, ctx) -> str:
    """Next generated job id for this organization, keeping the job_NNN format.

    IDs stay human-readable (``job_001``) on purpose; migrating to UUID/ULID is
    a separate, breaking change and is not part of this phase.
    """
    return "job_%03d" % (count_jobs(conn, ctx) + 1)


def get_active_job_description(conn, ctx):
    """The organization's active job description row (the id = 1 singleton).

    The row is still keyed id = 1 because ``job_descriptions.id`` is a global
    primary key, so only one organization can hold the active-JD row at a time.
    That is a known limitation of the current identity scheme, not something
    this scoping hides: the filter is applied anyway, so an organization that
    does not own the row sees no JD rather than another organization's.
    """
    org_id = require_org(ctx)
    return conn.execute(
        "SELECT * FROM job_descriptions WHERE organization_id = ? AND id = 1",
        (org_id,),
    ).fetchone()


def first_job_id(conn, ctx, default="job_001"):
    """Fallback job for endpoints that accept an unknown job reference.

    Preserves the previous "pick whatever job exists" behaviour, but confined to
    this organization so a fallback can never land on another organization's job.
    """
    org_id = require_org(ctx)
    row = conn.execute(
        "SELECT id FROM job_openings WHERE organization_id = ? LIMIT 1", (org_id,)
    ).fetchone()
    return row["id"] if row else default
