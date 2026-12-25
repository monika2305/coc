"""Protected attribute (compliance) records, scoped to one organization.

This module only moves rows in and out of ``candidate_protected_attributes``.
It does not decide what may be stored and it never derives a protected value:
the declaration rules and the verification-status rule stay in the top-level
``protected_attributes`` module, which the API calls before it gets here.

Nothing in this module is reachable from the merit pipeline. It exists so the
compliance table gets the same tenancy guarantee as the merit tables.
"""
from .base import require_org

# The conflict target is (organization_id, candidate_id), which is the table's
# primary key since the tenant identity migration. A declaration in another
# organization is therefore a different row, not a conflict, so two organizations
# can each hold a declaration for their own candidate C01.
#
# organization_id stays out of the SET list on purpose: a declaration must never
# change hands as a side effect of a write.
UPSERT_SQL = """
    INSERT INTO candidate_protected_attributes
       (organization_id, candidate_id, community_category, community_certificate_ref,
        disability_status, disability_category, disability_percentage, udid_certificate_ref,
        accommodation_request, consent_given, verification_status, created_at, updated_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
       ON CONFLICT(organization_id, candidate_id) DO UPDATE SET
           community_category = excluded.community_category,
           community_certificate_ref = excluded.community_certificate_ref,
           disability_status = excluded.disability_status,
           disability_category = excluded.disability_category,
           disability_percentage = excluded.disability_percentage,
           udid_certificate_ref = excluded.udid_certificate_ref,
           accommodation_request = excluded.accommodation_request,
           consent_given = excluded.consent_given,
           verification_status = excluded.verification_status,
           updated_at = CURRENT_TIMESTAMP
"""


def get_declaration(conn, ctx, candidate_id):
    """A candidate's declaration, or None if it is not in this organization."""
    org_id = require_org(ctx)
    return conn.execute(
        """SELECT * FROM candidate_protected_attributes
           WHERE organization_id = ? AND candidate_id = ?""",
        (org_id, candidate_id),
    ).fetchone()


def upsert_declaration(conn, ctx, declared):
    """Store or replace a candidate's declaration within this organization.

    ``declared`` is a validated ``CandidateProtectedAttributes`` model; every
    stored value comes from it, including the system-resolved verification
    status. This function adds no inference of its own.
    """
    org_id = require_org(ctx)
    conn.execute(
        UPSERT_SQL,
        (
            org_id,
            declared.candidate_id,
            declared.community_category,
            declared.community_certificate_ref,
            declared.disability_status,
            declared.disability_category,
            declared.disability_percentage,
            declared.udid_certificate_ref,
            declared.accommodation_request,
            1 if declared.consent_given else 0,
            declared.verification_status,
        ),
    )


def list_consented(conn, ctx):
    """Declarations candidates consented to, for aggregate reporting only."""
    org_id = require_org(ctx)
    return conn.execute(
        """SELECT candidate_id, community_category, disability_status
           FROM candidate_protected_attributes
           WHERE organization_id = ? AND consent_given = 1""", (org_id,)).fetchall()


def count_declarations(conn, ctx) -> int:
    org_id = require_org(ctx)
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM candidate_protected_attributes WHERE organization_id = ?",
        (org_id,),
    ).fetchone()
    return int(row["c"]) if row else 0
