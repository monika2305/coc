"""Hiring decision (candidate_selection) reads, scoped to one organization."""
from .base import require_org


def list_selections(conn, ctx, job_id=None):
    org_id = require_org(ctx)
    if job_id:
        return conn.execute(
            """SELECT * FROM candidate_selection
               WHERE organization_id = ? AND job_id = ?
               ORDER BY selected_at DESC, id DESC""",
            (org_id, job_id),
        ).fetchall()
    return conn.execute(
        """SELECT * FROM candidate_selection
           WHERE organization_id = ?
           ORDER BY selected_at DESC, id DESC""",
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


def list_override_events(conn, ctx, job_id=None):
    """Recruiter override audit events for this organization."""
    org_id = require_org(ctx)
    if job_id:
        return conn.execute(
            "SELECT * FROM override_events WHERE organization_id = ? AND job_id = ? ORDER BY row_id ASC",
            (org_id, job_id),
        ).fetchall()
    return conn.execute(
        "SELECT * FROM override_events WHERE organization_id = ? ORDER BY row_id ASC",
        (org_id,),
    ).fetchall()
