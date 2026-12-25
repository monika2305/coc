"""Choices recruiters made before they saw a score, scoped to one organization.

Each row is one candidate in one round. The recommendation is fixed when the
round starts, so nothing decided later can change what a choice is compared with.
"""
from . import ledger
from .base import require_org

ADVANCE, DECLINE = "ADVANCE", "DECLINE"

AGREED = "AGREED"                  # the first choice already matched the recommendation
KEPT = "KEPT"                      # disagreed, and stayed with the first choice
MISSED_EVIDENCE = "MISSED_EVIDENCE"  # switched after finding something in the evidence
TRUSTED_SCORE = "TRUSTED_SCORE"    # switched because of the score itself


def _apply_schema(cursor):
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS decide_first_cases (
            organization_id TEXT NOT NULL,
            case_id TEXT NOT NULL,
            job_id TEXT NOT NULL,
            candidate_id TEXT NOT NULL,
            ai_rank INTEGER NOT NULL,
            ai_score REAL NOT NULL,
            ai_recommended INTEGER NOT NULL,
            close_call INTEGER NOT NULL DEFAULT 0,
            first_choice TEXT CHECK (first_choice IN ('ADVANCE', 'DECLINE')),
            outcome TEXT CHECK (outcome IN ('AGREED', 'KEPT', 'MISSED_EVIDENCE', 'TRUSTED_SCORE')),
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (organization_id, case_id),
            FOREIGN KEY (organization_id, candidate_id)
                REFERENCES candidate_core (organization_id, id)
        )""")
    if "close_call" not in {r[1] for r in cursor.execute("PRAGMA table_info(decide_first_cases)")}:
        cursor.execute("ALTER TABLE decide_first_cases ADD COLUMN close_call INTEGER NOT NULL DEFAULT 0")


def add_case(conn, ctx, case_id, job_id, candidate_id, ai_rank, ai_score, ai_recommended,
             close_call=False):
    org_id = require_org(ctx)
    conn.execute(
        """INSERT INTO decide_first_cases
           (organization_id, case_id, job_id, candidate_id, ai_rank, ai_score, ai_recommended,
            close_call)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (org_id, case_id, job_id, candidate_id, ai_rank, ai_score, int(ai_recommended), int(close_call)))


def get_case(conn, ctx, case_id):
    org_id = require_org(ctx)
    return conn.execute(
        "SELECT * FROM decide_first_cases WHERE organization_id = ? AND case_id = ?",
        (org_id, case_id)).fetchone()


def record_first_choice(conn, ctx, case_id, choice) -> bool:
    """Seal the first choice. False if there was one already: it cannot be changed.

    A close call has no recommendation to agree or disagree with, so it gets no outcome.
    """
    org_id = require_org(ctx)
    recommended = "CASE WHEN ai_recommended = 1 THEN 'ADVANCE' ELSE 'DECLINE' END"
    changed = conn.execute(
        """UPDATE decide_first_cases
           SET first_choice = ?, outcome = CASE WHEN close_call = 0 AND ? = %s THEN 'AGREED' END
           WHERE organization_id = ? AND case_id = ? AND first_choice IS NULL""" % recommended,
        (choice, choice, org_id, case_id)).rowcount
    if changed:
        case = get_case(conn, ctx, case_id)
        ledger.append(conn, ctx, "DECIDED_BEFORE_SCORE", case["candidate_id"],
                      {"case": case_id, "choice": choice, "too_close_to_call": bool(case["close_call"])})
    return bool(changed)


def record_outcome(conn, ctx, case_id, outcome) -> bool:
    """Record what someone did on learning the score disagreed with them. Once only."""
    org_id = require_org(ctx)
    changed = conn.execute(
        """UPDATE decide_first_cases SET outcome = ?
           WHERE organization_id = ? AND case_id = ? AND first_choice IS NOT NULL AND outcome IS NULL
             AND close_call = 0""",
        (outcome, org_id, case_id)).rowcount
    if changed:
        case = get_case(conn, ctx, case_id)
        ledger.append(conn, ctx, "DECIDED_AFTER_SCORE", case["candidate_id"],
                      {"case": case_id, "outcome": outcome})
    return bool(changed)


def count_outcomes(conn, ctx, job_id):
    """How many finished cases ended each way, for one job."""
    org_id = require_org(ctx)
    return {r["outcome"]: r["n"] for r in conn.execute(
        """SELECT outcome, COUNT(*) AS n FROM decide_first_cases
           WHERE organization_id = ? AND job_id = ? AND outcome IS NOT NULL GROUP BY outcome""",
        (org_id, job_id))}


def count_close_calls(conn, ctx, job_id):
    """How many decided cases were too close to the cut-off to count either way."""
    org_id = require_org(ctx)
    return conn.execute(
        """SELECT COUNT(*) FROM decide_first_cases
           WHERE organization_id = ? AND job_id = ? AND close_call = 1 AND first_choice IS NOT NULL""",
        (org_id, job_id)).fetchone()[0]
