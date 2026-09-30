"""Candidate reads and writes, always scoped to one organization.

Every function here that touches a tenant-owned table takes ``ctx`` as its
first argument after the connection and resolves it through ``require_org``.
None of them has a code path that omits the organization filter.
"""
import re

from .base import require_org

CORE_TABLE = "candidate_core"
AUDIT_TABLE = "candidate_audit"


def get_candidate(conn, ctx, candidate_id):
    """One candidate's merit record, or None if it is not in this organization.

    A candidate that exists under a different organization is reported as
    absent, which is what makes a cross-organization lookup a 404 rather than a
    data leak.
    """
    org_id = require_org(ctx)
    return conn.execute(
        "SELECT * FROM candidate_core WHERE organization_id = ? AND id = ?",
        (org_id, candidate_id),
    ).fetchone()


def candidate_exists(conn, ctx, candidate_id) -> bool:
    org_id = require_org(ctx)
    row = conn.execute(
        "SELECT 1 FROM candidate_core WHERE organization_id = ? AND id = ?",
        (org_id, candidate_id),
    ).fetchone()
    return row is not None


def list_candidates(conn, ctx, job_id=None):
    """Candidate merit rows for this organization, optionally for one job.

    Ordering matches the pre-tenancy query (primary key order) so callers that
    rank the result see an unchanged input order.
    """
    org_id = require_org(ctx)
    if job_id:
        return conn.execute(
            "SELECT * FROM candidate_core WHERE organization_id = ? AND job_id = ? ORDER BY id",
            (org_id, job_id),
        ).fetchall()
    return conn.execute(
        "SELECT * FROM candidate_core WHERE organization_id = ? ORDER BY id",
        (org_id,),
    ).fetchall()


def count_candidates(conn, ctx, job_id=None) -> int:
    org_id = require_org(ctx)
    if job_id:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM candidate_core WHERE organization_id = ? AND job_id = ?",
            (org_id, job_id),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM candidate_core WHERE organization_id = ?",
            (org_id,),
        ).fetchone()
    return int(row["c"]) if row else 0


def get_candidate_identity(conn, ctx, candidate_id):
    """The PII vault row for a candidate in this organization."""
    org_id = require_org(ctx)
    return conn.execute(
        "SELECT * FROM candidate_audit WHERE organization_id = ? AND candidate_id = ?",
        (org_id, candidate_id),
    ).fetchone()


def next_candidate_index(conn, ctx) -> int:
    """Next free numeric suffix for a generated candidate ID within this organization.

    Uses the highest existing C<number> rather than a row count, so gaps or
    explicitly numbered imports cannot cause a generated ID to collide. Scoping
    it to the organization keeps IDs dense per organization; it does not change
    the sequence for a single-organization database.
    """
    org_id = require_org(ctx)
    highest = 0
    for row in conn.execute(
        "SELECT id FROM candidate_core WHERE organization_id = ?", (org_id,)
    ).fetchall():
        m = re.fullmatch(r"C(\d+)", row["id"] or "")
        if m:
            highest = max(highest, int(m.group(1)))
    return highest + 1
