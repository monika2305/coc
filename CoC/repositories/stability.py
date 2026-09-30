"""Resume stability audit run storage, scoped to one organization.

This module stores and reads audit runs. It contains no part of the audit
methodology: the perturbations, the materiality threshold and the verdict rule
all stay in the top-level ``resume_stability`` module, and the re-evaluation
itself still happens in memory in the API layer.
"""
from .base import require_org


def insert_run(conn, ctx, *, candidate_id, job_id, baseline_score, baseline_rank,
               perturbation_count, max_score_delta, max_rank_delta, state_flip_count,
               verdict, pipeline_identity, model_identity) -> int:
    """Store a run header for this organization and return its run_id."""
    org_id = require_org(ctx)
    cursor = conn.cursor()
    cursor.execute(
        """INSERT INTO resume_stability_runs
           (organization_id, candidate_id, job_id, baseline_score, baseline_rank,
            perturbation_count, max_score_delta, max_rank_delta, state_flip_count,
            verdict, pipeline_identity, model_identity)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (org_id, candidate_id, job_id, baseline_score, baseline_rank, perturbation_count,
         max_score_delta, max_rank_delta, state_flip_count, verdict,
         pipeline_identity, model_identity),
    )
    return cursor.lastrowid


def latest_run(conn, ctx, candidate_id):
    org_id = require_org(ctx)
    return conn.execute(
        """SELECT * FROM resume_stability_runs
           WHERE organization_id = ? AND candidate_id = ?
           ORDER BY run_id DESC LIMIT 1""",
        (org_id, candidate_id),
    ).fetchone()


def run_history(conn, ctx, candidate_id, limit=10):
    org_id = require_org(ctx)
    return conn.execute(
        """SELECT run_id, verdict, max_score_delta, max_rank_delta, state_flip_count, created_at
           FROM resume_stability_runs
           WHERE organization_id = ? AND candidate_id = ?
           ORDER BY run_id DESC LIMIT ?""",
        (org_id, candidate_id, limit),
    ).fetchall()


def run_results(conn, ctx, run_id):
    """Per-perturbation rows for a run, but only if the run is in this organization.

    ``resume_stability_results`` has no organization_id of its own; it is scoped
    through its run, which is why this joins rather than querying by run_id
    alone. Querying by run_id alone is exactly the silent global lookup this
    layer exists to prevent.
    """
    org_id = require_org(ctx)
    return conn.execute(
        """SELECT r.* FROM resume_stability_results r
           JOIN resume_stability_runs runs ON runs.run_id = r.run_id
           WHERE runs.organization_id = ? AND r.run_id = ?
           ORDER BY r.id ASC""",
        (org_id, run_id),
    ).fetchall()


def count_runs(conn, ctx, candidate_id=None) -> int:
    org_id = require_org(ctx)
    if candidate_id:
        row = conn.execute(
            """SELECT COUNT(*) AS c FROM resume_stability_runs
               WHERE organization_id = ? AND candidate_id = ?""",
            (org_id, candidate_id),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM resume_stability_runs WHERE organization_id = ?",
            (org_id,),
        ).fetchone()
    return int(row["c"]) if row else 0
