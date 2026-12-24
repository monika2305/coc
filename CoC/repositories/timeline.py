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
import actors

from . import ledger
from .base import require_org

# Steps that record a decision rather than a process milestone. Kept here so the
# audit report and the candidate view agree on what counts as a decision event.
DECISION_STEPS = (
    "Identity Revealed",
    "Recruiter Override",
    "Selected for Review",
    "Removed from Review",
)


def log_event(conn, ctx, candidate_id, step_name, status, description, job_id=None, actor=None):
    """Append one timeline event and seal it in the audit ledger.

    The actor defaults to whoever made the current request. Pass one explicitly
    only for steps taken by the candidate or by GlassBox itself.
    """
    org_id = require_org(ctx)
    actor = actor or actors.current()
    columns = ["organization_id", "candidate_id", "step_name", "status", "description", "actor"]
    values = [org_id, candidate_id, step_name, status, description, actor.label]
    if job_id is not None:
        columns.append("job_id")
        values.append(job_id)
    event_id = conn.execute(
        "INSERT INTO candidate_timeline (%s) VALUES (%s)"
        % (", ".join(columns), ", ".join("?" * len(values))), values).lastrowid
    ledger.append(conn, ctx, ledger.EVENT_TIMELINE, candidate_id, {"step": step_name},
                  actor=actor, timeline_id=event_id)


def list_by_steps(conn, ctx, steps):
    """Events with any of these step names, oldest first."""
    org_id = require_org(ctx)
    return conn.execute(
        "SELECT * FROM candidate_timeline WHERE organization_id = ? AND step_name IN (%s) ORDER BY id"
        % ",".join("?" * len(steps)), (org_id,) + tuple(steps)).fetchall()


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
