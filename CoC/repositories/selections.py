"""Hiring decision (candidate_selection) reads and writes, scoped to one organization.

Override events used to be read through here as well. They now have their own
module (``repositories.overrides``) so there is exactly one data-access path per
table rather than two that could drift apart.
"""
import actors

from .base import require_org


# Callers differ in the order they expect, and changing a caller's order would
# change what the UI shows, so the order is an explicit argument rather than a
# single opinion baked in here.
_ORDERS = {
    "recent": "selected_at DESC, id DESC",
    "oldest": "selected_at ASC, id ASC",
    "natural": "id ASC",
}


def list_selections(conn, ctx, job_id=None, order="recent"):
    """Selections for this organization, optionally for one job."""
    org_id = require_org(ctx)
    order_sql = _ORDERS[order]
    if job_id:
        return conn.execute(
            """SELECT * FROM candidate_selection
               WHERE organization_id = ? AND job_id = ?
               ORDER BY %s""" % order_sql,
            (org_id, job_id),
        ).fetchall()
    return conn.execute(
        "SELECT * FROM candidate_selection WHERE organization_id = ? ORDER BY %s" % order_sql,
        (org_id,),
    ).fetchall()


def get_selection(conn, ctx, job_id, candidate_id):
    org_id = require_org(ctx)
    return conn.execute(
        """SELECT * FROM candidate_selection
           WHERE organization_id = ? AND job_id = ? AND candidate_id = ?""",
        (org_id, job_id, candidate_id),
    ).fetchone()


def selected_candidate_ids(conn, ctx, job_id):
    org_id = require_org(ctx)
    return [
        r["candidate_id"]
        for r in conn.execute(
            "SELECT candidate_id FROM candidate_selection WHERE organization_id = ? AND job_id = ?",
            (org_id, job_id),
        ).fetchall()
    ]


def count_selections(conn, ctx, job_id=None) -> int:
    return len(list_selections(conn, ctx, job_id))


def find_for_candidate(conn, ctx, candidate_id, *job_refs):
    """A selection row for a candidate under any of the given job references.

    Several job references are accepted because a selection may have been
    written under the canonical job id or, historically, under a job code. The
    organization filter applies to all of them.
    """
    org_id = require_org(ctx)
    refs = [r for r in job_refs if r]
    if not refs:
        return None
    placeholders = ",".join("?" for _ in refs)
    return conn.execute(
        """SELECT * FROM candidate_selection
           WHERE organization_id = ? AND candidate_id = ? AND job_id IN (%s)""" % placeholders,
        (org_id, candidate_id) + tuple(refs),
    ).fetchone()


def upsert_decision(conn, ctx, job_id, candidate_id, status, final_decision) -> None:
    """Record or update a recruiter decision for this organization.

    The decision semantics are unchanged: one row per (job, candidate), the
    latest decision wins, and the decision timestamp moves with it.
    """
    org_id = require_org(ctx)
    # The conflict target is (organization_id, job_id, candidate_id), which is the
    # table's unique key since the tenant identity migration. Another
    # organization's decision for the same (job, candidate) pair is a different
    # row, so each organization keeps its own decision and neither can overwrite
    # the other by upserting.
    conn.execute(
        """INSERT INTO candidate_selection
           (organization_id, job_id, candidate_id, status, final_decision, selected_by, final_decision_at)
           VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
           ON CONFLICT(organization_id, job_id, candidate_id) DO UPDATE SET
               status = excluded.status,
               final_decision = excluded.final_decision,
               selected_by = excluded.selected_by,
               final_decision_at = CURRENT_TIMESTAMP""",
        (org_id, job_id, candidate_id, status, final_decision, actors.current().label),
    )


def delete_selection(conn, ctx, selection_id) -> int:
    """Remove one selection row, but only from this organization."""
    org_id = require_org(ctx)
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM candidate_selection WHERE organization_id = ? AND id = ?",
        (org_id, selection_id),
    )
    return cursor.rowcount


def count_by_status(conn, ctx, job_id, statuses, negate=False) -> int:
    """Count this organization's selections for a job, filtered by status."""
    org_id = require_org(ctx)
    placeholders = ",".join("?" for _ in statuses)
    op = "NOT IN" if negate else "IN"
    row = conn.execute(
        """SELECT COUNT(*) AS c FROM candidate_selection
           WHERE organization_id = ? AND job_id = ? AND status %s (%s)""" % (op, placeholders),
        (org_id, job_id) + tuple(statuses),
    ).fetchone()
    return int(row["c"]) if row else 0
