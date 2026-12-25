"""Evidence conflicts (cross-source corroboration), scoped to one organization.

``evidence_conflicts`` gets an explicit ``organization_id`` rather than
inheriting from its candidate, because the review endpoint addresses a conflict
by a bare numeric id supplied by the client. A row addressed by a guessable
external identifier has to prove ownership on its own; deriving it from
whichever candidate the row happens to name would mean trusting the row to
describe its own tenancy after the lookup had already succeeded.

Conflict detection itself is unchanged and still lives in ``conflict_detector``.
"""
from .base import require_org


def get_conflict(conn, ctx, conflict_id):
    """One conflict, or None if it is not this organization's."""
    org_id = require_org(ctx)
    return conn.execute(
        "SELECT * FROM evidence_conflicts WHERE organization_id = ? AND id = ?",
        (org_id, conflict_id),
    ).fetchone()


def record_review(conn, ctx, conflict_id, status, reviewer_notes, reviewer_id) -> int:
    """Store a recruiter's review decision on a conflict in this organization."""
    org_id = require_org(ctx)
    cursor = conn.cursor()
    cursor.execute(
        """UPDATE evidence_conflicts
           SET status = ?, reviewer_notes = ?, reviewed_by = ?, reviewed_at = CURRENT_TIMESTAMP
           WHERE organization_id = ? AND id = ?""",
        (status, reviewer_notes, reviewer_id, org_id, conflict_id),
    )
    return cursor.rowcount


def count_conflicts(conn, ctx) -> int:
    org_id = require_org(ctx)
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM evidence_conflicts WHERE organization_id = ?", (org_id,)
    ).fetchone()
    return int(row["c"]) if row else 0
