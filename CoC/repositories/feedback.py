"""Recruiter feedback on AI output, and AI re-analysis history, per organization.

Two tables share this module because they are the same domain: what the system
claimed, and what a human said about it.

``ai_feedback`` feeds the learning-analysis view and carries the proxy-bias
Safety Gate's quarantine flag. Neither the Safety Gate nor the learning logic is
touched here -- the flag and the reason are passed through exactly as the caller
computed them. The only thing this module adds is that one organization's
feedback can never be counted into another organization's analysis.

``ai_reanalysis_audit`` is the record of a candidate being re-scored. It is read
back per candidate, so it carries its own ``organization_id`` rather than
relying on the candidate lookup that preceded it.
"""
from .base import require_org


def insert_feedback(conn, ctx, *, candidate_id, job_id, feedback_type, ai_feature, target,
                    rating, comment, corrected_value, status, bias_flag_reason) -> int:
    """Store one feedback item for this organization.

    ``status`` and ``bias_flag_reason`` arrive already decided by the proxy-bias
    Safety Gate; this does not re-evaluate them.
    """
    org_id = require_org(ctx)
    cursor = conn.cursor()
    cursor.execute(
        """INSERT INTO ai_feedback
           (organization_id, candidate_id, job_id, feedback_type, ai_feature, target, rating,
            comment, corrected_value, status, bias_flag_reason)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (org_id, candidate_id, job_id, feedback_type, ai_feature, target, rating,
         comment, corrected_value, status, bias_flag_reason),
    )
    return cursor.lastrowid


def list_feedback(conn, ctx, newest_first=True):
    org_id = require_org(ctx)
    order = "id DESC" if newest_first else "id ASC"
    return conn.execute(
        "SELECT * FROM ai_feedback WHERE organization_id = ? ORDER BY %s" % order,
        (org_id,),
    ).fetchall()


def count_feedback(conn, ctx) -> int:
    org_id = require_org(ctx)
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM ai_feedback WHERE organization_id = ?", (org_id,)
    ).fetchone()
    return int(row["c"]) if row else 0


def insert_reanalysis(conn, ctx, *, candidate_id, job_id, previous_score, new_score, score_delta,
                      previous_skills, new_skills, added_skills, missing_requirements,
                      material_changes, model_used) -> int:
    """Record one AI re-analysis of a candidate in this organization."""
    org_id = require_org(ctx)
    cursor = conn.cursor()
    cursor.execute(
        """INSERT INTO ai_reanalysis_audit
           (organization_id, candidate_id, job_id, previous_score, new_score, score_delta,
            previous_skills, new_skills, added_skills, missing_requirements,
            material_changes, model_used)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (org_id, candidate_id, job_id, previous_score, new_score, score_delta,
         previous_skills, new_skills, added_skills, missing_requirements,
         material_changes, model_used),
    )
    return cursor.lastrowid


def list_reanalysis(conn, ctx, candidate_id, limit=None):
    """Re-analysis history for one candidate in this organization, newest first."""
    org_id = require_org(ctx)
    sql = """SELECT * FROM ai_reanalysis_audit
             WHERE organization_id = ? AND candidate_id = ?
             ORDER BY created_at DESC, id"""
    params = (org_id, candidate_id)
    if limit:
        sql += " LIMIT ?"
        params = params + (limit,)
    return conn.execute(sql, params).fetchall()
