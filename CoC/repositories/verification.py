"""Identity verification records, scoped to one organization.

``verification_requests`` is the root of this domain and carries an explicit
``organization_id``. That matters more here than anywhere else in the schema:
a verification request is addressed by a bare integer id that travels outside
the application -- in the OAuth ``state`` round trip, in links, in callback
URLs. Anything addressed by a guessable external identifier must prove tenant
ownership on every lookup, not inherit it from whoever happened to call.

The child tables (``linkedin_verifications``, ``supporting_documents``,
``verification_audit_events``, ``linkedin_oauth_states``) deliberately do NOT
carry their own ``organization_id``. They are reachable only through a
verification request, and every accessor in this module resolves that request
through :func:`get_request` first, so the child rows inherit a scope that was
actually checked. Adding the column to them would be redundant storage without
adding a real guarantee.

This module does not change how LinkedIn verification works. It stores and
retrieves the same rows, with the same statuses and the same audit trail.
"""
from .base import require_org


def get_request(conn, ctx, request_id):
    """One verification request, or None if it is not this organization's.

    This is the tenancy gate for the whole verification domain: a request from
    another organization is reported as absent, so its candidate PII, its
    documents and its OAuth state are all unreachable.
    """
    org_id = require_org(ctx)
    return conn.execute(
        "SELECT * FROM verification_requests WHERE organization_id = ? AND id = ?",
        (org_id, request_id),
    ).fetchone()


def get_request_for_candidate(conn, ctx, candidate_id, job_id):
    org_id = require_org(ctx)
    return conn.execute(
        """SELECT * FROM verification_requests
           WHERE organization_id = ? AND candidate_id = ? AND job_id = ?""",
        (org_id, candidate_id, job_id),
    ).fetchone()


def list_for_job(conn, ctx, job_id):
    org_id = require_org(ctx)
    return conn.execute(
        "SELECT * FROM verification_requests WHERE organization_id = ? AND job_id = ?",
        (org_id, job_id),
    ).fetchall()


def create_request(conn, ctx, candidate_id, job_id, status="Awaiting Consent",
                   consent_status="Not Requested") -> int:
    org_id = require_org(ctx)
    cursor = conn.cursor()
    cursor.execute(
        """INSERT INTO verification_requests
           (organization_id, candidate_id, job_id, status, requested_at, consent_status)
           VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP, ?)""",
        (org_id, candidate_id, job_id, status, consent_status),
    )
    return cursor.lastrowid


def reopen_request(conn, ctx, request_id, status="Awaiting Consent") -> int:
    """Re-request verification for a pair that already has a request.

    Only the status and the requested timestamp move, exactly as before: an
    existing consent decision is deliberately left in place rather than being
    silently cleared by a re-request.
    """
    org_id = require_org(ctx)
    cursor = conn.cursor()
    cursor.execute(
        """UPDATE verification_requests
           SET status = ?, requested_at = CURRENT_TIMESTAMP
           WHERE organization_id = ? AND id = ?""",
        (status, org_id, request_id),
    )
    return cursor.rowcount


def set_status(conn, ctx, request_id, status, completed=False) -> int:
    """Move a request to a new status, within this organization only."""
    org_id = require_org(ctx)
    cursor = conn.cursor()
    if completed:
        cursor.execute(
            """UPDATE verification_requests
               SET status = ?, completed_at = CURRENT_TIMESTAMP
               WHERE organization_id = ? AND id = ?""",
            (status, org_id, request_id),
        )
    else:
        cursor.execute(
            "UPDATE verification_requests SET status = ? WHERE organization_id = ? AND id = ?",
            (status, org_id, request_id),
        )
    return cursor.rowcount


def set_consent(conn, ctx, request_id, consent_status, status) -> int:
    org_id = require_org(ctx)
    cursor = conn.cursor()
    cursor.execute(
        """UPDATE verification_requests
           SET consent_status = ?, consent_timestamp = CURRENT_TIMESTAMP, status = ?
           WHERE organization_id = ? AND id = ?""",
        (consent_status, status, org_id, request_id),
    )
    return cursor.rowcount


def count_requests(conn, ctx, job_id=None) -> int:
    org_id = require_org(ctx)
    if job_id:
        row = conn.execute(
            """SELECT COUNT(*) AS c FROM verification_requests
               WHERE organization_id = ? AND job_id = ?""",
            (org_id, job_id),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM verification_requests WHERE organization_id = ?",
            (org_id,),
        ).fetchone()
    return int(row["c"]) if row else 0


# --- child records -------------------------------------------------------
# Each of these resolves the parent request through get_request first, so an
# id belonging to another organization yields nothing rather than a child row.

def get_oauth_state(conn, ctx, state):
    """An OAuth state token, but only if its request belongs to this organization.

    Returns None when the state is unknown or belongs to a different
    organization, so a state token issued elsewhere cannot be redeemed here.
    """
    org_id = require_org(ctx)
    return conn.execute(
        """SELECT s.* FROM linkedin_oauth_states s
           JOIN verification_requests r ON r.id = s.verification_request_id
           WHERE s.state = ? AND r.organization_id = ?""",
        (state, org_id),
    ).fetchone()


def consume_oauth_state(conn, ctx, state) -> int:
    """Burn a single-use OAuth state belonging to this organization.

    Scoped deliberately: an unrecognised state must not delete another
    organization's pending token, which would be a cross-tenant denial of
    service against that organization's candidate rather than a security win.
    """
    org_id = require_org(ctx)
    cursor = conn.cursor()
    cursor.execute(
        """DELETE FROM linkedin_oauth_states
           WHERE state = ? AND verification_request_id IN (
               SELECT id FROM verification_requests WHERE organization_id = ?)""",
        (state, org_id),
    )
    return cursor.rowcount


def list_documents(conn, ctx, request_id):
    if get_request(conn, ctx, request_id) is None:
        return []
    return conn.execute(
        "SELECT * FROM supporting_documents WHERE verification_request_id = ? ORDER BY id ASC",
        (request_id,),
    ).fetchall()


def list_audit_events(conn, ctx, request_id):
    if get_request(conn, ctx, request_id) is None:
        return []
    return conn.execute(
        "SELECT * FROM verification_audit_events WHERE verification_request_id = ? ORDER BY id ASC",
        (request_id,),
    ).fetchall()


def get_linkedin_verification(conn, ctx, request_id):
    if get_request(conn, ctx, request_id) is None:
        return None
    return conn.execute(
        "SELECT * FROM linkedin_verifications WHERE verification_request_id = ?",
        (request_id,),
    ).fetchone()


def add_audit_event(conn, ctx, request_id, event_type, actor, metadata) -> bool:
    """Append an audit event to a request this organization owns.

    Returns False without writing when the request is not this organization's,
    so an audit trail can never be grown on someone else's record.
    """
    if get_request(conn, ctx, request_id) is None:
        return False
    conn.execute(
        """INSERT INTO verification_audit_events
           (verification_request_id, event_type, actor, metadata)
           VALUES (?, ?, ?, ?)""",
        (request_id, event_type, actor, metadata),
    )
    return True


def purge_expired_states(conn, ctx, now_ts) -> int:
    """Drop this organization's expired OAuth states.

    Scoped like every other delete: housekeeping for one organization must not
    reach into another organization's pending sign-ins, even for rows that have
    already expired.
    """
    org_id = require_org(ctx)
    cursor = conn.cursor()
    cursor.execute(
        """DELETE FROM linkedin_oauth_states
           WHERE expires_at < ? AND verification_request_id IN (
               SELECT id FROM verification_requests WHERE organization_id = ?)""",
        (now_ts, org_id),
    )
    return cursor.rowcount
