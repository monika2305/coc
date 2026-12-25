"""Erase one application at the applicant's request.

Everything held about the person goes: name, contacts, resume, answers, score
inputs, declarations, verification and the readable history. Two things stay,
under the application number only, because the fairness checks and the audit log
would otherwise be wrong: what recruiters decided (``override_events``), and the
ledger's own entries, which hold step names and hashes rather than the text.
"""
from . import ledger
from .base import require_org
from .schema import CHILD_SCOPE_PARENTS, ORG_SCOPED_TABLES

KEPT = {"override_events"}
_LAST = "candidate_core"  # the others refer to it


def _columns(conn, table):
    return {r[1] for r in conn.execute("PRAGMA table_info(%s)" % table)}


def erase_application(conn, ctx, candidate_id, actor):
    """Delete the applicant's rows and seal that it happened. Returns {table: rows}."""
    org_id = require_org(ctx)
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    erased = {}

    def delete(sql, table, args):
        count = conn.execute(sql, args).rowcount
        if count > 0:
            erased[table] = count

    for child, child_col, parent, parent_col in CHILD_SCOPE_PARENTS:
        delete("DELETE FROM %s WHERE %s IN (SELECT %s FROM %s WHERE organization_id = ? AND candidate_id = ?)"
               % (child, child_col, parent_col, parent), child, (org_id, candidate_id))
    for table, _why in ORG_SCOPED_TABLES:
        if table not in KEPT and table != _LAST and "candidate_id" in _columns(conn, table):
            delete("DELETE FROM %s WHERE organization_id = ? AND candidate_id = ?" % table, table, (org_id, candidate_id))
    delete("DELETE FROM candidate_core WHERE organization_id = ? AND id = ?", _LAST, (org_id, candidate_id))

    ledger.append(conn, ctx, ledger.EVENT_ERASED, candidate_id, {"rows_deleted": erased}, actor=actor)
    return erased
