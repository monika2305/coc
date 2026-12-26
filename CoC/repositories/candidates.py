"""Candidate reads and writes, always scoped to one organization.

Every function here that touches a tenant-owned table takes ``ctx`` as its
first argument after the connection and resolves it through ``require_org``.
None of them has a code path that omits the organization filter.
"""
import re

from . import ledger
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
    # An erased application's number is never given to someone else: the log and
    # the decisions kept about it would seem to be about the new person.
    for entry in ledger.list_since_clear(conn, ctx, ledger.EVENT_ERASED):
        m = re.fullmatch(r"C(\d+)", entry["subject"])
        if m:
            highest = max(highest, int(m.group(1)))
    return highest + 1


def count_revealed_identities(conn, ctx) -> int:
    """How many identities this organization has explicitly revealed."""
    org_id = require_org(ctx)
    row = conn.execute(
        """SELECT COUNT(*) AS c FROM candidate_audit
           WHERE organization_id = ? AND identity_revealed = 1""",
        (org_id,),
    ).fetchone()
    return int(row["c"]) if row else 0


def reveal_identity(conn, ctx, candidate_id) -> int:
    """Mark one candidate's identity as revealed, within this organization."""
    org_id = require_org(ctx)
    cursor = conn.cursor()
    cursor.execute(
        """UPDATE candidate_audit SET identity_revealed = 1
           WHERE organization_id = ? AND candidate_id = ?""",
        (org_id, candidate_id),
    )
    return cursor.rowcount


def unreveal_all_identities(conn, ctx) -> int:
    """Reset identity reveal state for this organization only.

    Paired with clearing override history for a clean demo session; scoping it
    stops one organization's demo reset from un-revealing another's decisions.
    """
    org_id = require_org(ctx)
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE candidate_audit SET identity_revealed = 0 WHERE organization_id = ?",
        (org_id,),
    )
    return cursor.rowcount


def update_extracted_profile(conn, ctx, candidate_id, *, skills, years_experience,
                             evidence_snippets, evidence_sources="{}") -> int:
    """Replace the parsed merit fields for a candidate in this organization.

    Used by re-analysis and by AI resume analysis. The values are produced by
    the existing extraction pipeline and passed straight through -- no scoring,
    weighting or ranking decision is made here. Replacing the evidence without
    saying where it came from leaves its source unrecorded.
    """
    org_id = require_org(ctx)
    cursor = conn.cursor()
    cursor.execute(
        """UPDATE candidate_core
           SET skills = ?, years_experience = ?, evidence_snippets = ?, evidence_sources = ?
           WHERE organization_id = ? AND id = ?""",
        (skills, years_experience, evidence_snippets, evidence_sources, org_id, candidate_id),
    )
    return cursor.rowcount


def correct_application(conn, ctx, candidate_id, core, identity) -> None:
    """Replace what an applicant sent, keeping their id, link and reveal state."""
    org_id = require_org(ctx)
    for table, key, values in (("candidate_core", "id", core), ("candidate_audit", "candidate_id", identity)):
        conn.execute(
            "UPDATE %s SET %s WHERE organization_id = ? AND %s = ?"
            % (table, ", ".join("%s = ?" % column for column in values), key),
            (*values.values(), org_id, candidate_id))


def update_assessment(conn, ctx, candidate_id, *, assessment_score,
                      assessment_skill_evidence) -> int:
    """Store an assessment result for a candidate in this organization.

    The score itself is computed by the assessment scorer; this only persists it.
    """
    org_id = require_org(ctx)
    cursor = conn.cursor()
    cursor.execute(
        """UPDATE candidate_core
           SET assessment_score = ?, assessment_skill_evidence = ?
           WHERE organization_id = ? AND id = ?""",
        (assessment_score, assessment_skill_evidence, org_id, candidate_id),
    )
    return cursor.rowcount


def list_identities(conn, ctx):
    """Every identity-vault row for this organization (audit report use)."""
    org_id = require_org(ctx)
    return conn.execute(
        "SELECT * FROM candidate_audit WHERE organization_id = ?", (org_id,)
    ).fetchall()


def count_revealed_for_job(conn, ctx, job_id) -> int:
    """Revealed identities among this organization's selections for one job."""
    org_id = require_org(ctx)
    row = conn.execute(
        """SELECT COUNT(*) AS c FROM candidate_audit
           WHERE organization_id = ? AND identity_revealed = 1
             AND candidate_id IN (
                 SELECT candidate_id FROM candidate_selection
                 WHERE organization_id = ? AND job_id = ?)""",
        (org_id, org_id, job_id),
    ).fetchone()
    return int(row["c"]) if row else 0


def list_merit_rows(conn, ctx, columns="*"):
    """Raw merit rows for this organization.

    ``columns`` is supplied by this codebase only, never by a request. Used by
    the heatmap and the system evaluation, which need many candidates at once
    and do their own projection.
    """
    org_id = require_org(ctx)
    return conn.execute(
        "SELECT %s FROM candidate_core WHERE organization_id = ? ORDER BY id" % columns,
        (org_id,),
    ).fetchall()


# Sentinel meaning "do not name this column at all", so the table's own default
# applies. Bulk upload relies on that: it has never set job_id, and naming the
# column here would change which job a bulk-uploaded candidate belongs to, and
# therefore which ranking they appear in.
UNSET = object()


def create_candidate(conn, ctx, candidate_id, *, skills, years_experience, evidence_snippets,
                     assessment_score, assessment_skill_evidence, raw_resume_text=UNSET,
                     parsing_integrity_status=UNSET, parsing_integrity_reasons=UNSET,
                     job_id=UNSET, evidence_sources=UNSET, replace=False):
    """Insert a candidate's merit row for this organization.

    ``replace=True`` maps to INSERT OR REPLACE, which the JSON bulk path uses so
    a re-upload of the same id overwrites rather than failing.
    """
    org_id = require_org(ctx)
    cols = ["organization_id", "id", "skills", "years_experience", "evidence_snippets",
            "assessment_score", "assessment_skill_evidence"]
    vals = [org_id, candidate_id, skills, years_experience, evidence_snippets,
            assessment_score, assessment_skill_evidence]
    for name, value in (("raw_resume_text", raw_resume_text),
                        ("parsing_integrity_status", parsing_integrity_status),
                        ("parsing_integrity_reasons", parsing_integrity_reasons),
                        ("job_id", job_id), ("evidence_sources", evidence_sources)):
        if value is not UNSET:
            cols.append(name)
            vals.append(value)
    verb = "INSERT OR REPLACE INTO" if replace else "INSERT INTO"
    conn.execute(
        "%s candidate_core (%s) VALUES (%s)"
        % (verb, ", ".join(cols), ", ".join("?" for _ in cols)),
        tuple(vals),
    )


def create_identity(conn, ctx, candidate_id, *, name, email, phone, location, college,
                    college_tier, employment_gap_months, zip_code, identity_revealed=0,
                    job_id=UNSET, replace=False):
    """Insert a candidate's identity-vault row for this organization."""
    org_id = require_org(ctx)
    cols = ["organization_id", "candidate_id", "name", "email", "phone", "location", "college",
            "college_tier", "employment_gap_months", "zip_code", "identity_revealed"]
    vals = [org_id, candidate_id, name, email, phone, location, college,
            college_tier, employment_gap_months, zip_code, identity_revealed]
    if job_id is not UNSET:
        cols.append("job_id")
        vals.append(job_id)
    verb = "INSERT OR REPLACE INTO" if replace else "INSERT INTO"
    conn.execute(
        "%s candidate_audit (%s) VALUES (%s)"
        % (verb, ", ".join(cols), ", ".join("?" for _ in cols)),
        tuple(vals),
    )


def get_assessment_submission(conn, ctx, candidate_id, columns="*"):
    """A candidate's assessment submission within this organization.

    Filtered on the table's own organization_id. It used to be reached through a
    subquery on candidate_core, which was sound only while candidate ids were
    globally unique -- once two organizations can both hold C01, a subquery on
    the candidate no longer identifies a single submission row.
    """
    org_id = require_org(ctx)
    return conn.execute(
        """SELECT %s FROM assessment_submissions
           WHERE organization_id = ? AND candidate_id = ?""" % columns,
        (org_id, candidate_id),
    ).fetchone()


def count_assessment_submissions(conn, ctx) -> int:
    org_id = require_org(ctx)
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM assessment_submissions WHERE organization_id = ?",
        (org_id,),
    ).fetchone()
    return int(row["c"]) if row else 0


def save_assessment_submission(conn, ctx, candidate_id, *, answers, overall_score,
                               skill_scores, breakdown) -> None:
    """Store a candidate's assessment submission for this organization.

    The conflict key is (organization_id, candidate_id), the table's primary key
    since the identity migration, so re-submitting replaces this organization's
    row and never another organization's. The scores themselves are computed by
    the assessment scorer; this only persists them.
    """
    org_id = require_org(ctx)
    conn.execute(
        """INSERT INTO assessment_submissions
           (organization_id, candidate_id, answers, overall_score, skill_scores, breakdown)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(organization_id, candidate_id) DO UPDATE SET
               answers = excluded.answers,
               overall_score = excluded.overall_score,
               skill_scores = excluded.skill_scores,
               breakdown = excluded.breakdown,
               submitted_at = CURRENT_TIMESTAMP""",
        (org_id, candidate_id, answers, overall_score, skill_scores, breakdown),
    )
