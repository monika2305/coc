"""The organizations table itself, plus the one-time default organization.

``organizations`` is the only table in the schema that is not tenant-owned: it
is the tenant registry, so its rows are looked up by organization id directly
rather than through an ``OrgContext``.
"""
from .base import (
    DEFAULT_ORGANIZATION_ID,
    DEFAULT_ORGANIZATION_IS_DEMO,
    DEFAULT_ORGANIZATION_NAME,
)

CREATE_ORGANIZATIONS_SQL = """
    CREATE TABLE IF NOT EXISTS organizations (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        is_demo INTEGER NOT NULL DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
"""


def ensure_default_organization(cursor) -> str:
    """Create the single default organization if it is not there yet.

    ``INSERT OR IGNORE`` on the primary key makes this idempotent, so repeated
    startups never produce a second default organization and never overwrite a
    name an operator has changed.
    """
    cursor.execute(
        "INSERT OR IGNORE INTO organizations (id, name, is_demo) VALUES (?, ?, ?)",
        (DEFAULT_ORGANIZATION_ID, DEFAULT_ORGANIZATION_NAME, DEFAULT_ORGANIZATION_IS_DEMO),
    )
    return DEFAULT_ORGANIZATION_ID


def create_organization(conn, organization_id: str, name: str, is_demo: bool = False):
    """Register an organization. Used by tests and by future provisioning."""
    conn.execute(
        "INSERT INTO organizations (id, name, is_demo) VALUES (?, ?, ?)",
        (organization_id, name, 1 if is_demo else 0),
    )
    return organization_id


def get_organization(conn, organization_id: str):
    return conn.execute(
        "SELECT * FROM organizations WHERE id = ?", (organization_id,)
    ).fetchone()


def list_organizations(conn):
    return conn.execute("SELECT * FROM organizations ORDER BY created_at ASC, id ASC").fetchall()


def is_demo_organization(conn, organization_id: str) -> bool:
    row = get_organization(conn, organization_id)
    return bool(row and row["is_demo"])
