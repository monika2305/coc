"""Private application links: how a candidate proves an application is theirs.

One link per application. Only the hash of its secret is stored, so neither a
copy of the database nor a recruiter reading it reveals a working link.
"""
from .base import require_org


def _apply_schema(cursor):
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS candidate_links (
            organization_id TEXT NOT NULL,
            candidate_id TEXT NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (organization_id, candidate_id),
            FOREIGN KEY (organization_id, candidate_id)
                REFERENCES candidate_core (organization_id, id)
        )""")


def set_link(conn, ctx, candidate_id, token_hash):
    """Give an application a link. Any earlier link stops working."""
    org_id = require_org(ctx)
    conn.execute("DELETE FROM candidate_links WHERE organization_id = ? AND candidate_id = ?",
                 (org_id, candidate_id))
    conn.execute(
        "INSERT INTO candidate_links (organization_id, candidate_id, token_hash) VALUES (?, ?, ?)",
        (org_id, candidate_id, token_hash))


def find_by_link(conn, ctx, token_hash):
    """The candidate id a link belongs to, or None."""
    org_id = require_org(ctx)
    row = conn.execute(
        "SELECT candidate_id FROM candidate_links WHERE organization_id = ? AND token_hash = ?",
        (org_id, token_hash)).fetchone()
    return row["candidate_id"] if row else None
