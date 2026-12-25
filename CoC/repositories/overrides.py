"""Recruiter override events, scoped to one organization.

``override_events`` is the record of where a human disagreed with the system.
It feeds the Override Auditor's Fisher's exact test and the identity-reveal
audit, so a cross-tenant read would not merely leak rows -- it would silently
mix another organization's decisions into this organization's bias statistics.
Every read here is therefore filtered by organization, including the aggregate
counts.

The Fisher's exact analysis itself lives in ``engine.override_bias_test`` and is
untouched; this module only decides which events are eligible to be counted.

Note on ``job_id``: a caller that leaves it out gets the column default, as
before tenancy. ``POST /override`` always passes the job the candidate applied to.
"""
from . import ledger
from .base import require_org


# One person is one observation: deciding on them again replaces the earlier
# decision in every statistic. The earlier one stays in the table and the ledger.
_LATEST = ("row_id IN (SELECT MAX(row_id) FROM override_events"
           " GROUP BY organization_id, job_id, candidate_id)")


def insert_event(conn, ctx, *, candidate_id, ai_rank, ai_recommended, recruiter_decision,
                 proxy_group, reason, revealed_at_decision, close_call=False,
                 job_id="job_001"):
    """Record one recruiter decision for this organization."""
    org_id = require_org(ctx)
    cursor = conn.cursor()
    cursor.execute(
        """INSERT INTO override_events
           (organization_id, candidate_id, ai_rank, ai_recommended, recruiter_decision,
            proxy_group, reason, revealed_at_decision, close_call, job_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (org_id, candidate_id, ai_rank, int(ai_recommended), int(recruiter_decision),
         proxy_group, reason, int(revealed_at_decision or False), int(close_call), job_id),
    )
    return cursor.lastrowid


def list_events(conn, ctx, job_id=None, newest_first=False):
    """Override events for this organization, optionally for one job."""
    org_id = require_org(ctx)
    order = "row_id DESC" if newest_first else "row_id ASC"
    if job_id:
        return conn.execute(
            "SELECT * FROM override_events WHERE organization_id = ? AND job_id = ? ORDER BY %s" % order,
            (org_id, job_id),
        ).fetchall()
    return conn.execute(
        "SELECT * FROM override_events WHERE organization_id = ? ORDER BY %s" % order,
        (org_id,),
    ).fetchall()


def list_latest_decisions(conn, ctx):
    """The latest decision on each candidate for each job. This is what gets tested."""
    org_id = require_org(ctx)
    return conn.execute(
        "SELECT * FROM override_events WHERE organization_id = ? AND %s ORDER BY row_id ASC" % _LATEST,
        (org_id,)).fetchall()


def list_events_for_job_ordered_by_time(conn, ctx, job_id):
    """Override events for one job, oldest first, for the audit report."""
    org_id = require_org(ctx)
    return conn.execute(
        """SELECT * FROM override_events
           WHERE organization_id = ? AND job_id = ?
           ORDER BY datetime(created_at) ASC, row_id ASC""",
        (org_id, job_id),
    ).fetchall()


def count_events(conn, ctx, where_sql="", params=(), latest_only=False):
    """Count override events in this organization, with an optional extra filter.

    ``where_sql`` is a fragment supplied by this codebase only (never by a
    request) and is always ANDed onto the organization filter, so no caller can
    widen the scope past its own organization.
    """
    org_id = require_org(ctx)
    sql = "SELECT COUNT(*) AS c FROM override_events WHERE organization_id = ?"
    if latest_only:
        sql += " AND " + _LATEST
    if where_sql:
        sql += " AND " + where_sql
    row = conn.execute(sql, (org_id,) + tuple(params)).fetchone()
    return int(row["c"]) if row else 0


def delete_for_candidate_decision(conn, ctx, candidate_id, recruiter_decision):
    """Remove this organization's override rows for one candidate + decision value."""
    org_id = require_org(ctx)
    cursor = conn.cursor()
    cursor.execute(
        """DELETE FROM override_events
           WHERE organization_id = ? AND candidate_id = ? AND recruiter_decision = ?""",
        (org_id, candidate_id, recruiter_decision),
    )
    if cursor.rowcount:
        # Re-selecting someone drops the earlier rejection from the statistics.
        # The ledger keeps the fact that it existed.
        ledger.append(conn, ctx, "OVERRIDE_WITHDRAWN", candidate_id, {"events": cursor.rowcount})
    return cursor.rowcount


def clear_events(conn, ctx):
    """Clear this organization's override history. Never touches another organization."""
    org_id = require_org(ctx)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM override_events WHERE organization_id = ?", (org_id,))
    ledger.append(conn, ctx, "OVERRIDES_CLEARED", "", {"events": cursor.rowcount})
    return cursor.rowcount
