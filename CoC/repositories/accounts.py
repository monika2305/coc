"""Who can sign in to an organization, and their sessions.

Users are global, but every function here reaches them through a membership of
the organization in ``ctx``, so signing in to one organization says nothing
about another.
"""
import uuid

from .base import require_org

_ACTIVE = "u.status = 'active' AND m.status = 'active'"


def find_for_sign_in(conn, ctx, email):
    """The active member with this email, including the password hash."""
    org_id = require_org(ctx)
    return conn.execute(
        """SELECT u.id, u.email, u.display_name, u.password_hash, m.role
           FROM users u JOIN organization_memberships m ON m.user_id = u.id
           WHERE m.organization_id = ? AND u.email = ? AND """ + _ACTIVE,
        (org_id, email)).fetchone()


def any_exist(conn, ctx):
    """Whether anyone was ever given an account here, suspended or not."""
    org_id = require_org(ctx)
    return conn.execute(
        """SELECT 1 FROM organization_memberships m JOIN users u ON u.id = m.user_id
           WHERE m.organization_id = ? AND u.password_hash IS NOT NULL LIMIT 1""",
        (org_id,)).fetchone() is not None


def list_members(conn, ctx):
    org_id = require_org(ctx)
    return conn.execute(
        """SELECT u.id, u.email, u.display_name, u.status AS user_status, m.role, m.status
           FROM users u JOIN organization_memberships m ON m.user_id = u.id
           WHERE m.organization_id = ? ORDER BY u.email""", (org_id,)).fetchall()


def add_member(conn, ctx, email, display_name, role, password_hash):
    """Create a user and make them an active member. Refuses an existing email."""
    org_id = require_org(ctx)
    user_id = "usr_" + uuid.uuid4().hex
    conn.execute(
        "INSERT INTO users (id, email, display_name, password_hash) VALUES (?, ?, ?, ?)",
        (user_id, email, display_name, password_hash))
    conn.execute(
        """INSERT INTO organization_memberships (organization_id, user_id, role, status)
           VALUES (?, ?, ?, 'active')""", (org_id, user_id, role))
    return user_id


def set_password(conn, ctx, user_id, password_hash):
    """Change a member's password and end every session they have."""
    org_id = require_org(ctx)
    changed = conn.execute(
        """UPDATE users SET password_hash = ?, updated_at = CURRENT_TIMESTAMP
           WHERE id = ? AND EXISTS (SELECT 1 FROM organization_memberships
                                    WHERE organization_id = ? AND user_id = users.id)""",
        (password_hash, user_id, org_id)).rowcount
    if changed:
        conn.execute("UPDATE sessions SET revoked_at = CURRENT_TIMESTAMP "
                     "WHERE user_id = ? AND revoked_at IS NULL", (user_id,))
    return changed


def set_member_status(conn, ctx, user_id, status):
    """Suspend or restore a membership. Sessions stop working at once."""
    org_id = require_org(ctx)
    changed = conn.execute(
        """UPDATE organization_memberships SET status = ?, updated_at = CURRENT_TIMESTAMP
           WHERE organization_id = ? AND user_id = ?""", (status, org_id, user_id)).rowcount
    if status != "active":
        conn.execute("UPDATE sessions SET revoked_at = CURRENT_TIMESTAMP "
                     "WHERE organization_id = ? AND user_id = ? AND revoked_at IS NULL",
                     (org_id, user_id))
    return changed


def set_role(conn, ctx, user_id, role):
    org_id = require_org(ctx)
    return conn.execute(
        """UPDATE organization_memberships SET role = ?, updated_at = CURRENT_TIMESTAMP
           WHERE organization_id = ? AND user_id = ?""", (role, org_id, user_id)).rowcount


def create_session(conn, ctx, session_id, user_id, hours, user_agent, ip):
    org_id = require_org(ctx)
    conn.execute(
        """INSERT INTO sessions (id, user_id, organization_id, expires_at, user_agent, ip)
           VALUES (?, ?, ?, datetime('now', ?), ?, ?)""",
        (session_id, user_id, org_id, "+%d hours" % hours, user_agent, ip))


def find_session_user(conn, ctx, session_id):
    """The person behind a live session, or None."""
    org_id = require_org(ctx)
    return conn.execute(
        """SELECT u.id, u.email, u.display_name, m.role
           FROM sessions s
           JOIN users u ON u.id = s.user_id
           JOIN organization_memberships m
             ON m.user_id = s.user_id AND m.organization_id = s.organization_id
           WHERE s.organization_id = ? AND s.id = ? AND s.revoked_at IS NULL
             AND s.expires_at > CURRENT_TIMESTAMP AND """ + _ACTIVE,
        (org_id, session_id)).fetchone()


def revoke_session(conn, ctx, session_id):
    org_id = require_org(ctx)
    return conn.execute(
        """UPDATE sessions SET revoked_at = CURRENT_TIMESTAMP
           WHERE organization_id = ? AND id = ? AND revoked_at IS NULL""",
        (org_id, session_id)).rowcount
