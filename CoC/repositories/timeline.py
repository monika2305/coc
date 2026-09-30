"""Candidate timeline (decision history), scoped to one organization.

``candidate_timeline`` carries an explicit ``organization_id`` rather than
inheriting tenancy from ``candidate_core``. It is queried directly by
``candidate_id`` from several endpoints and it holds decision history -- who was
revealed, who was overridden, what a recruiter did and when -- so a scoping
mistake here would disclose another organization's hiring decisions, not just a
stale row. An explicit column makes every read and write filterable on its own.

Writes take the organization from the context, never from the caller's data, so
a timeline row cannot be attributed to an organization the caller is not acting
for.
"""
from .base import require_org

# Steps that record a decision rather than a process milestone. Kept here so the
# audit report and the candidate view agree on what counts as a decision event.
DECISION_STEPS = (
    "Identity Revealed",
    "Recruiter Override",
    "Selected for Review",
    "Removed from Review",
)


def log_event(conn, ctx, candidate_id, step_name, status, description, job_id=None):
    """Append one timeline event for a candidate in this organization."""
    org_id = require_org(ctx)
    if job_id is None:
        conn.execute(
            """INSERT INTO candidate_timeline
               (organization_id, candidate_id, step_name, status, description)
               VALUES (?, ?, ?, ?, ?)""",
            (org_id, candidate_id, step_name, status, description),
        )
    else:
        conn.execute(
            """INSERT INTO candidate_timeline
               (organization_id, candidate_id, job_id, step_name, status, description)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (org_id, candidate_id, job_id, step_name, status, description),
        )


def list_for_candidate(conn, ctx, candidate_id):
    """Chronological timeline for one candidate in this organization."""
    org_id = require_org(ctx)
    return conn.execute(
        """SELECT * FROM candidate_timeline
           WHERE organization_id = ? AND candidate_id = ?
           ORDER BY id ASC""",
        (org_id, candidate_id),
    ).fetchall()


def list_all(conn, ctx):
    """Every timeline row for this organization, oldest first.

    Used by the audit report, which needs the whole organization's history in
    one pass rather than per candidate.
    """
    org_id = require_org(ctx)
    return conn.execute(
        """SELECT * FROM candidate_timeline
           WHERE organization_id = ?
           ORDER BY datetime(created_at) ASC, id ASC""",
        (org_id,),
    ).fetchall()


def count_events(conn, ctx, candidate_id=None) -> int:
    org_id = require_org(ctx)
    if candidate_id:
        row = conn.execute(
            """SELECT COUNT(*) AS c FROM candidate_timeline
               WHERE organization_id = ? AND candidate_id = ?""",
            (org_id, candidate_id),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM candidate_timeline WHERE organization_id = ?",
            (org_id,),
        ).fetchone()
    return int(row["c"]) if row else 0
