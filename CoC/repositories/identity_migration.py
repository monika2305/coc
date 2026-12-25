"""Make SQLite's own identity constraints tenant-aware.

The problem
----------
Phase 1A added ``organization_id`` and Phase 1B made every query carry it, so
reads and writes are logically isolated. But the *database* still said that a
candidate id, a job id and a job code were globally unique. Two organizations
therefore could not both have a candidate ``C01`` or a job ``job_001``: the
second one hit a primary-key collision, or -- worse -- an upsert whose conflict
target did not mention the organization silently updated the other tenant's row.
Phase 1B had to add ``WHERE organization_id = excluded.organization_id`` guards
to two upserts for exactly that reason. Those guards made the wrong case harmless;
this migration removes the wrong case.

Which identifiers are tenant-local, and which stay global
---------------------------------------------------------
This is the distinction the whole migration rests on, so it is written down
rather than inferred.

TENANT IDENTITY -- an organization-local *business* identifier. Unique only
inside one organization, and may legally repeat across organizations:

    candidate_core.id                      e.g. "C01"  (shown to recruiters)
    candidate_audit.candidate_id           the same candidate, 1:1
    candidate_protected_attributes.candidate_id
    assessment_submissions.candidate_id
    job_openings.id                        e.g. "job_001"
    job_openings.job_code                  e.g. "GH-2026-001" (shown to people)
    job_descriptions.id                    the active-JD singleton (id = 1)
    (job_id, candidate_id) in candidate_selection, verification_requests,
    evidence_conflicts

GLOBAL / SYSTEM IDENTITY -- intentionally unique across the whole database,
because it is a surrogate key or a secret, not an organization-local name:

    organizations.id                       the tenant registry itself
    every INTEGER ... AUTOINCREMENT rowid  (candidate_selection.id,
        verification_requests.id, candidate_timeline.id, override_events.row_id,
        resume_stability_runs.run_id, evidence_conflicts.id, ai_feedback.id, ...)
    linkedin_oauth_states.state            a 256-bit single-use secret
    evaluation_criteria.id = 1             global scoring config; per-organization
                                           criteria would change scoring, which is
                                           out of scope for this phase

A child table that is reached *only* through a global surrogate key stays
unambiguous even when business ids repeat, so it is deliberately left alone:
``resume_stability_results`` (run_id), and ``verification_audit_events`` /
``linkedin_verifications`` / ``supporting_documents`` / ``linkedin_oauth_states``
(verification_requests.id). A child reached by a tenant-local id instead becomes
ambiguous the moment ids repeat, which is why ``assessment_submissions`` is
migrated here and not left as a parent-derived child.

Five tables are dormant: ``assessment_questions``, ``job_requirements``,
``assessment_results``, ``ai_analysis_logs`` and ``resume_evidence`` hold no rows
and have no read or write path anywhere in the application. They are keyed by a
tenant-local job_id/candidate_id, so they WOULD be ambiguous if they were used.
Adding columns to tables nothing touches would be churn, so instead
``tests/test_tenant_identity_migration.py`` fails if any of them gains a query,
which is the point at which they need this treatment.

How the migration works
-----------------------
SQLite cannot alter a primary key or a unique constraint in place, so each
affected table is rebuilt: create a replacement with the correct constraints,
copy every row, drop the original, rename. Three details matter:

* The replacement DDL is *generated from the live table* via PRAGMA table_info,
  not hand-written, so columns added by earlier ALTER migrations keep their type
  and default and no column can be forgotten.
* It is guarded, not blind: ``_table_needs_migration`` compares the table's
  actual key shape against the intended one, so a database that has already been
  migrated is left untouched and re-running is free.
* Rebuilding drops every index attached to the table, so each table's own
  CREATE INDEX statements are captured from ``sqlite_master`` beforehand and
  replayed afterwards. Replaying a captured list rather than a hardcoded one
  matters: the compliance indexes on ``candidate_protected_attributes`` are
  declared elsewhere, and an earlier version of this migration silently dropped
  them.

Row counts are compared before and after each copy and the migration raises
rather than continuing if a single row would be lost.
"""
from .base import DEFAULT_ORGANIZATION_ID
from .schema import create_org_indexes

# Tables whose own INTEGER rowid stays the primary key; only a UNIQUE constraint
# or a foreign key changes.
SURROGATE_PK = "surrogate"
# Tables whose primary key itself becomes (organization_id, <business id>).
COMPOSITE_PK = "composite"

# (table, mode, pk/unique spec, foreign keys)
#
# `unique` entries are table-level UNIQUE constraints to create.
# `fks` entries are (local columns, parent table, parent columns).
MIGRATION_SPEC = (
    ("candidate_core", COMPOSITE_PK, {
        "pk": ("organization_id", "id"),
        "unique": (),
        "fks": (),
        "column_extras": {},
    }),
    ("candidate_audit", COMPOSITE_PK, {
        "pk": ("organization_id", "candidate_id"),
        "unique": (),
        "fks": ((("organization_id", "candidate_id"), "candidate_core", ("organization_id", "id")),),
        "column_extras": {},
    }),
    ("candidate_protected_attributes", COMPOSITE_PK, {
        "pk": ("organization_id", "candidate_id"),
        "unique": (),
        "fks": ((("organization_id", "candidate_id"), "candidate_core", ("organization_id", "id")),),
        "column_extras": {},
    }),
    ("assessment_submissions", COMPOSITE_PK, {
        "pk": ("organization_id", "candidate_id"),
        "unique": (),
        "fks": (),
        "column_extras": {},
    }),
    ("job_openings", COMPOSITE_PK, {
        "pk": ("organization_id", "id"),
        # job_code is a human-facing code, unique per organization rather than globally.
        "unique": (("organization_id", "job_code"),),
        "fks": (),
        "column_extras": {},
    }),
    ("job_descriptions", COMPOSITE_PK, {
        "pk": ("organization_id", "id"),
        "unique": (),
        "fks": (),
        # The single-active-JD rule is part of this table's meaning; PRAGMA
        # table_info cannot report a CHECK, so it is restated here.
        "column_extras": {"id": "CHECK (id = 1)"},
    }),
    ("candidate_selection", SURROGATE_PK, {
        "pk": ("id",),
        "unique": (("organization_id", "job_id", "candidate_id"),),
        "fks": (),
        "column_extras": {},
    }),
    ("verification_requests", SURROGATE_PK, {
        "pk": ("id",),
        "unique": (("organization_id", "candidate_id", "job_id"),),
        "fks": (),
        "column_extras": {},
    }),
    ("evidence_conflicts", SURROGATE_PK, {
        "pk": ("id",),
        "unique": (("organization_id", "job_id", "candidate_id", "skill", "conflict_type"),),
        "fks": (),
        "column_extras": {},
    }),
    ("resume_stability_runs", SURROGATE_PK, {
        "pk": ("run_id",),
        "unique": (),
        "fks": ((("organization_id", "candidate_id"), "candidate_core", ("organization_id", "id")),),
        "column_extras": {},
    }),
)

# Tables that must stay globally unique, asserted by the constraint-audit test.
GLOBAL_IDENTITY = {
    "organizations": ("id",),
    "linkedin_oauth_states": ("state",),
}

# Keyed by a tenant-local id but currently unused. See the module docstring.
DORMANT_TABLES = (
    "assessment_questions",
    "job_requirements",
    "assessment_results",
    "ai_analysis_logs",
    "resume_evidence",
)


def _existing_tables(cursor):
    return {r[0] for r in cursor.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _columns(cursor, table):
    """[(name, type, notnull, default, pk_position)] in declaration order."""
    return [(r[1], r[2], r[3], r[4], r[5]) for r in cursor.execute("PRAGMA table_info(%s)" % table)]


def _pk_columns(cursor, table):
    """Primary key columns in key order (PRAGMA reports the position in pk)."""
    rows = [(r[5], r[1]) for r in cursor.execute("PRAGMA table_info(%s)" % table) if r[5]]
    return tuple(name for _pos, name in sorted(rows, key=lambda x: x[0]))


def _unique_keys(cursor, table):
    """Every UNIQUE index on the table, as a set of column tuples."""
    keys = set()
    for idx in cursor.execute("PRAGMA index_list(%s)" % table):
        name, is_unique = idx[1], idx[2]
        if not is_unique:
            continue
        cols = tuple(r[2] for r in cursor.execute("PRAGMA index_info(%s)" % name))
        keys.add(cols)
    return keys


def _table_indexes(cursor, table):
    """The table's own CREATE INDEX statements, so a rebuild can restore them.

    ``sql IS NOT NULL`` filters out the implicit indexes SQLite creates for
    PRIMARY KEY / UNIQUE, which the replacement table declares for itself.
    """
    return [r[0] for r in cursor.execute(
        """SELECT sql FROM sqlite_master
           WHERE type = 'index' AND tbl_name = ? AND sql IS NOT NULL""", (table,))]


def _foreign_keys(cursor, table):
    """{(local cols): (parent table, (parent cols))} grouped by FK id."""
    grouped = {}
    for r in cursor.execute("PRAGMA foreign_key_list(%s)" % table):
        fk_id, _seq, parent, local, parent_col = r[0], r[1], r[2], r[3], r[4]
        entry = grouped.setdefault(fk_id, [parent, [], []])
        entry[1].append(local)
        entry[2].append(parent_col)
    return {tuple(v[1]): (v[0], tuple(v[2])) for v in grouped.values()}


def _table_needs_migration(cursor, table, mode, spec):
    """True when the live table's key shape differs from the intended one."""
    # Compared in key order, not sorted: (organization_id, id) is the intended
    # shape and _pk_columns already reports columns in primary-key order.
    if mode == COMPOSITE_PK and _pk_columns(cursor, table) != tuple(spec["pk"]):
        return True
    existing_unique = _unique_keys(cursor, table)
    for want in spec["unique"]:
        if want not in existing_unique:
            return True
    # A unique key on a bare tenant-local identifier must be gone.
    if mode == COMPOSITE_PK:
        for cols in existing_unique:
            if "organization_id" not in cols and cols != ("rowid",):
                return True
    existing_fks = _foreign_keys(cursor, table)
    for local, parent, parent_cols in spec["fks"]:
        if existing_fks.get(tuple(local)) != (parent, tuple(parent_cols)):
            return True
    return False


def _build_ddl(cursor, table, new_name, mode, spec):
    cols = _columns(cursor, table)
    names = [c[0] for c in cols]
    lines = []
    for name, ctype, notnull, default, pk_pos in cols:
        piece = "    %s %s" % (name, ctype or "TEXT")
        if mode == SURROGATE_PK and name in spec["pk"]:
            # Keep the rowid alias and its AUTOINCREMENT behaviour intact.
            piece += " PRIMARY KEY AUTOINCREMENT"
        else:
            if notnull:
                piece += " NOT NULL"
            if default is not None:
                piece += " DEFAULT %s" % default
        extra = spec["column_extras"].get(name)
        if extra:
            piece += " " + extra
        lines.append(piece)

    if mode == COMPOSITE_PK:
        lines.append("    PRIMARY KEY (%s)" % ", ".join(spec["pk"]))
    for cols_u in spec["unique"]:
        lines.append("    UNIQUE (%s)" % ", ".join(cols_u))
    for local, parent, parent_cols in spec["fks"]:
        lines.append("    FOREIGN KEY (%s) REFERENCES %s (%s)"
                     % (", ".join(local), parent, ", ".join(parent_cols)))

    ddl = "CREATE TABLE %s (\n%s\n)" % (new_name, ",\n".join(lines))
    return ddl, names


def apply_identity_migration(cursor):
    """Rebuild tenant identity constraints. Idempotent and non-destructive.

    Returns a report the migration tests assert against.
    """
    report = {"migrated": [], "skipped": [], "row_counts": {},
              "indexes_created": [], "indexes_restored": []}
    tables = _existing_tables(cursor)

    pending = []
    for table, mode, spec in MIGRATION_SPEC:
        if table not in tables:
            report["skipped"].append("%s (absent)" % table)
            continue
        if _table_needs_migration(cursor, table, mode, spec):
            pending.append((table, mode, spec))
        else:
            report["skipped"].append("%s (already correct)" % table)

    if not pending:
        return report

    conn = cursor.connection

    # Foreign key enforcement has to be suspended for the rebuild, and this is
    # the one place in the codebase that is allowed to do it.
    #
    # Why it is unavoidable: with enforcement on, DROP TABLE performs an implicit
    # delete of every row first, so dropping candidate_core while candidate_audit
    # still references it is an immediate constraint violation -- the rebuild
    # cannot start. This is the procedure SQLite itself prescribes for altering a
    # key: disable enforcement, rebuild inside a transaction, verify integrity,
    # re-enable.
    #
    # Why it is safe: the suspension lasts only for this function, the work runs
    # in one explicit transaction, and PRAGMA foreign_key_check runs before the
    # commit. Any violation rolls the whole migration back and raises, so the
    # database is never left both migrated and inconsistent. The pragma is
    # restored in a finally block, including on failure.
    #
    # A pragma is a no-op inside a transaction, so any open one is committed
    # first, and explicit transaction control is taken for the duration.
    conn.commit()
    fk_was_enabled = cursor.execute("PRAGMA foreign_keys").fetchone()[0]
    previous_isolation = conn.isolation_level
    if fk_was_enabled:
        cursor.execute("PRAGMA foreign_keys = OFF")
        if cursor.execute("PRAGMA foreign_keys").fetchone()[0]:
            raise RuntimeError(
                "cannot suspend foreign key enforcement for the identity migration; "
                "refusing to rebuild tables with enforcement active")

    # Renaming a table normally makes SQLite rewrite references to it inside
    # other tables' FK clauses. During a rebuild that is not wanted: each
    # replacement already declares the references it should have.
    cursor.execute("PRAGMA legacy_alter_table = ON")
    conn.isolation_level = None
    try:
        cursor.execute("BEGIN")
        for table, mode, spec in pending:
            before = cursor.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0]
            saved_indexes = _table_indexes(cursor, table)
            tmp = "%s__p2new" % table
            cursor.execute("DROP TABLE IF EXISTS %s" % tmp)
            ddl, names = _build_ddl(cursor, table, tmp, mode, spec)
            cursor.execute(ddl)

            col_list = ", ".join(names)
            cursor.execute("INSERT INTO %s (%s) SELECT %s FROM %s"
                           % (tmp, col_list, col_list, table))
            after = cursor.execute("SELECT COUNT(*) FROM %s" % tmp).fetchone()[0]
            if after != before:
                raise RuntimeError(
                    "identity migration would lose rows in %s: %d -> %d" % (table, before, after))

            cursor.execute("DROP TABLE %s" % table)
            cursor.execute("ALTER TABLE %s RENAME TO %s" % (tmp, table))

            # Put the table's own indexes back. Without this, an index declared
            # outside this module (for example the compliance indexes on
            # candidate_protected_attributes) would disappear on migration.
            for ddl in saved_indexes:
                cursor.execute(ddl)
            report["indexes_restored"].extend(
                [i for i in saved_indexes if i])

            report["migrated"].append(table)
            report["row_counts"][table] = after

        # Rebuilt tables lost their indexes along with the old table. Recreated
        # inside the same transaction so a rollback cannot leave them half done.
        report["indexes_created"] = create_org_indexes(cursor)

        # Fail closed: verify referential integrity BEFORE committing, while the
        # whole rebuild can still be rolled back.
        violations = cursor.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise RuntimeError(
                "identity migration left %d foreign key violation(s); rolling back: %r"
                % (len(violations), violations[:5]))
        cursor.execute("COMMIT")
    except Exception:
        cursor.execute("ROLLBACK")
        raise
    finally:
        cursor.execute("PRAGMA legacy_alter_table = OFF")
        conn.isolation_level = previous_isolation
        if fk_was_enabled:
            cursor.execute("PRAGMA foreign_keys = ON")
            if not cursor.execute("PRAGMA foreign_keys").fetchone()[0]:
                raise RuntimeError(
                    "failed to restore foreign key enforcement after the identity migration")

    return report


def intended_tenant_keys():
    """{table: set of column tuples that must be unique per organization}.

    Used by the constraint-audit test so the expectation lives next to the
    migration rather than being restated in the test.
    """
    out = {}
    for table, mode, spec in MIGRATION_SPEC:
        keys = set()
        if mode == COMPOSITE_PK:
            keys.add(tuple(spec["pk"]))
        keys.update(tuple(u) for u in spec["unique"])
        if keys:
            out[table] = keys
    return out
