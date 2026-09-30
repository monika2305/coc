"""Organization-scoped clearing for the demo reset / reseed flow.

Before tenancy, ``POST /reset`` and ``POST /seed-sample`` ran bare
``DELETE FROM <table>`` statements, so either one meant "wipe the entire
database" no matter who asked. With more than one organization in the same
database that is data loss, so both now clear one organization's rows only.

Two rules keep the scoped delete complete:

* tables that carry ``organization_id`` are deleted by that column;
* child tables that do not carry it are deleted through a subquery on their
  scoped parent, and are deleted **before** the parent, otherwise the subquery
  would already be empty and the children would be orphaned.

Clearing is restricted to an organization flagged ``is_demo``. A real customer
organization should never be emptied by a demo button, and refusing here means
that stays true even if a future caller passes the wrong context.
"""
from .base import require_org
from .organizations import is_demo_organization
from .schema import CHILD_SCOPE_PARENTS, ORG_SCOPED_TABLES

# Tenant tables holding candidate/job history that a demo reset clears. This
# mirrors the pre-tenancy table list; evaluation_criteria is excluded because the
# old reset never cleared it either (the locked 50/30/20 row must survive).
_KEEP_ON_RESET = {"evaluation_criteria"}

# Deleted last, because other scoped tables reference them. Ordering the scoped
# deletes children-first is not required today (SQLite runs with
# PRAGMA foreign_keys = OFF, which this phase does not change), but it means the
# reset no longer stands in the way of enabling enforcement later: verified by
# running this clear with PRAGMA foreign_keys = ON.
_DELETE_LAST = ("candidate_core", "job_openings", "job_descriptions")

_ORG_TABLES_TO_CLEAR = tuple(
    [t for t, _r in ORG_SCOPED_TABLES if t not in _KEEP_ON_RESET and t not in _DELETE_LAST]
    + [t for t in _DELETE_LAST]
)


class DemoResetRefused(RuntimeError):
    """Raised when a scoped clear is attempted on a non-demo organization."""


def _existing_tables(cursor):
    return {r[0] for r in cursor.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def clear_organization_data(conn, ctx, *, include_jobs=True,
                            include_job_question_banks=True, require_demo=True):
    """Delete one organization's candidate (and optionally job) data.

    The two flags exist to reproduce the pre-tenancy call sites exactly:

    * ``include_jobs=False`` matches bulk upload's "clear existing candidates",
      which must not remove the job openings being uploaded against.
    * ``include_job_question_banks=False`` matches ``/seed-sample``, which
      replaces jobs but deliberately leaves the job-level question banks alone.
      ``/reset`` clears them, so it leaves this True.

    Returns {table: rows_deleted} for the tables that were touched.
    """
    org_id = require_org(ctx)
    cursor = conn.cursor()

    if require_demo and not is_demo_organization(conn, org_id):
        raise DemoResetRefused(
            "Refusing to clear organization %r: it is not flagged as a demo organization."
            % org_id
        )

    job_tables = {"job_openings", "job_descriptions"}
    question_bank_tables = {"job_requirements", "assessment_questions"}
    tables = _existing_tables(cursor)
    deleted = {}

    # Children first, through their scoped parent.
    for child, child_col, parent, parent_col in CHILD_SCOPE_PARENTS:
        if child not in tables or parent not in tables:
            continue
        if child in question_bank_tables and not include_job_question_banks:
            continue
        if not include_jobs and parent in job_tables:
            continue
        cursor.execute(
            "DELETE FROM %s WHERE %s IN (SELECT %s FROM %s WHERE organization_id = ?)"
            % (child, child_col, parent_col, parent),
            (org_id,),
        )
        if cursor.rowcount > 0:
            deleted[child] = cursor.rowcount

    # Then the scoped tables themselves.
    for table in _ORG_TABLES_TO_CLEAR:
        if table not in tables:
            continue
        if not include_jobs and table in job_tables:
            continue
        cursor.execute("DELETE FROM %s WHERE organization_id = ?" % table, (org_id,))
        if cursor.rowcount > 0:
            deleted[table] = cursor.rowcount

    return deleted
