"""Tenancy schema: the organizations table, organization_id columns, backfill, indexes.

All of it is idempotent and non-destructive, so ``apply_tenancy_schema`` can run
on every process start (which is what ``api.init_db`` does) and can be re-run on
an existing database without changing a single merit value.

Which tables carry organization_id, and why
-------------------------------------------
``ORG_SCOPED_TABLES`` is deliberately not "every table". Two rules were applied:

1. **Root entities get an explicit organization_id.** A root entity is one that
   a request can name directly (a candidate id, a job id, a run id), so a
   lookup could otherwise be satisfied across organizations.

2. **Pure children inherit scope through their parent** and are left alone. A
   pure child is reachable only through a parent row that is already scoped, and
   is never queried by a client-supplied key on its own.

Three tables are included under rule 1 as defense in depth rather than strict
necessity, because they hold identity, audit or AI-decision history and are all
queried directly by candidate_id: ``candidate_audit`` (the PII vault),
``candidate_timeline`` and ``ai_reanalysis_audit``. For those, a scoping mistake
would leak personal data rather than just a stale row, so the extra column is
worth the write cost.

Tables intentionally left without organization_id, with the parent that scopes them:

    resume_stability_results    -> resume_stability_runs.run_id
    verification_audit_events   -> verification_requests.id
    linkedin_verifications      -> verification_requests.id
    supporting_documents        -> verification_requests.id
    linkedin_oauth_states       -> verification_requests.id
    assessment_submissions      -> candidate_core.id
    assessment_results          -> candidate_core.id
    ai_analysis_logs            -> candidate_core.id
    resume_evidence             -> candidate_core.id
    evidence_conflicts          -> candidate_core.id
    job_requirements            -> job_openings.id
    assessment_questions        -> job_openings.id
    organizations               -> this is the tenant registry itself

``evaluation_criteria`` is a root entity per the schema, so it gets the column,
but it still holds a single global row (id = 1) that every read uses unchanged.
Per-organization scoring criteria would change scoring behaviour, so that is
explicitly out of scope for Phase 1A and left for a later phase.

Column shape
------------
The column is ``TEXT NOT NULL DEFAULT '<default org>'``. The default is what
makes this migration safe for a single commit: SQLite backfills existing rows
with it during ``ALTER TABLE ADD COLUMN``, and the 60-odd existing INSERT
statements in api.py keep working untouched instead of being rewritten in the
same change that introduces the schema.

That default is also the one tenancy weakness this phase knowingly accepts: a
future INSERT that forgets the column lands in the default organization rather
than failing. Repository writes always set it explicitly. Dropping the default
(so a forgotten organization_id is a hard error) belongs with the phase that
moves the remaining ad-hoc SQL behind repositories.
"""
from .base import DEFAULT_ORGANIZATION_ID
from .organizations import CREATE_ORGANIZATIONS_SQL, ensure_default_organization

ORG_COLUMN = "organization_id"

# (table, why it is scoped) -- order is irrelevant, the list is documentation too.
ORG_SCOPED_TABLES = (
    ("candidate_core", "root: candidates are named directly by id"),
    ("job_openings", "root: jobs are named directly by id or job_code"),
    ("job_descriptions", "root: the ranked job description record"),
    ("evaluation_criteria", "root per schema; single global row still used unchanged"),
    ("override_events", "root: recruiter override audit, queried by job"),
    ("candidate_selection", "root: hiring decisions, queried by job"),
    ("ai_feedback", "root: recruiter feedback on AI output"),
    ("verification_requests", "root: identity verification, named by id"),
    ("resume_stability_runs", "root: stability audit runs, named by run_id"),
    ("candidate_protected_attributes", "root: compliance declarations"),
    ("candidate_audit", "defense in depth: PII vault read by candidate_id"),
    ("candidate_timeline", "defense in depth: audit trail read by candidate_id"),
    ("ai_reanalysis_audit", "defense in depth: AI decision history read by candidate_id"),
    ("evidence_conflicts", "root in practice: reviewed by a client-supplied conflict id"),
    ("assessment_submissions", "keyed by a tenant-local candidate id, and upserted"),
    ("candidate_links", "root: an application is found by its private link"),
    ("decide_first_cases", "root: a case is named directly by its id"),
)

# Tables whose organization must be derived from a parent row rather than from
# the column default, because the default would be wrong for any row that
# belongs to a different organization. Each entry is:
#   (table, its fk column, parent table, parent key)
DERIVED_BACKFILL = (
    ("evidence_conflicts", "candidate_id", "candidate_core", "id"),
    ("assessment_submissions", "candidate_id", "candidate_core", "id"),
)

# Child tables and the scoped parent column that reaches them. Used by the
# demo-reset path so a scoped delete can still clear inherited rows.
# Every entry here MUST be reachable through a parent key that is globally
# unique -- a surrogate rowid. A child keyed by a tenant-local id (candidate_id,
# job_id) cannot be deleted through its parent safely: once two organizations
# share a candidate id, `candidate_id IN (SELECT id FROM candidate_core WHERE
# organization_id = ?)` matches the OTHER organization's child rows too, and the
# scoped delete silently becomes a cross-tenant delete.
#
# assessment_submissions and evidence_conflicts used to be listed here. They now
# carry their own organization_id (see ORG_SCOPED_TABLES) and are deleted
# directly by it. The remaining tenant-local-keyed children -- assessment_results,
# ai_analysis_logs, resume_evidence, job_requirements, assessment_questions --
# are dormant: no query reads or writes them anywhere, they hold no rows, and a
# test fails if that changes. They are deliberately not deleted through an unsafe
# subquery; whichever phase starts using them gives them an organization_id first.
CHILD_SCOPE_PARENTS = (
    ("resume_stability_results", "run_id", "resume_stability_runs", "run_id"),
    ("verification_audit_events", "verification_request_id", "verification_requests", "id"),
    ("linkedin_verifications", "verification_request_id", "verification_requests", "id"),
    ("supporting_documents", "verification_request_id", "verification_requests", "id"),
    ("linkedin_oauth_states", "verification_request_id", "verification_requests", "id"),
)

# Only indexes that serve an organization_id lookup this phase actually performs.
ORG_INDEXES = (
    ("idx_candidate_core_org", "candidate_core (organization_id, job_id)"),
    ("idx_candidate_audit_org", "candidate_audit (organization_id)"),
    ("idx_job_openings_org", "job_openings (organization_id)"),
    ("idx_candidate_selection_org_job", "candidate_selection (organization_id, job_id)"),
    ("idx_override_events_org_job", "override_events (organization_id, job_id)"),
    ("idx_protected_attributes_org", "candidate_protected_attributes (organization_id)"),
    ("idx_stability_runs_org", "resume_stability_runs (organization_id, candidate_id)"),
    ("idx_evidence_conflicts_org", "evidence_conflicts (organization_id, candidate_id)"),
    ("idx_candidate_timeline_org", "candidate_timeline (organization_id, candidate_id)"),
)


def _existing_tables(cursor):
    return {r[0] for r in cursor.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _columns(cursor, table):
    return {r[1] for r in cursor.execute("PRAGMA table_info(%s)" % table)}


def apply_tenancy_schema(cursor):
    """Create the tenant registry, add organization_id everywhere it belongs, backfill.

    Returns a small report dict, which the tenancy tests assert against.
    Safe to call repeatedly: every step is guarded, and no step deletes, moves
    or rewrites a merit value, score, resume text, protected value or
    stability result.
    """
    report = {"columns_added": [], "rows_backfilled": {}, "indexes_created": []}

    cursor.execute(CREATE_ORGANIZATIONS_SQL)
    ensure_default_organization(cursor)

    tables = _existing_tables(cursor)
    for table, _reason in ORG_SCOPED_TABLES:
        if table not in tables:
            continue
        if ORG_COLUMN not in _columns(cursor, table):
            # SQLite fills existing rows with the DEFAULT during ADD COLUMN.
            cursor.execute(
                "ALTER TABLE %s ADD COLUMN %s TEXT NOT NULL DEFAULT '%s'"
                % (table, ORG_COLUMN, DEFAULT_ORGANIZATION_ID)
            )
            report["columns_added"].append(table)

        # Belt and braces: covers a database where the column already existed
        # without a default (so some rows could be NULL or blank). Deterministic,
        # idempotent, and touches nothing but the organization column.
        cursor.execute(
            "UPDATE %s SET %s = ? WHERE %s IS NULL OR TRIM(%s) = ''"
            % (table, ORG_COLUMN, ORG_COLUMN, ORG_COLUMN),
            (DEFAULT_ORGANIZATION_ID,),
        )
        if cursor.rowcount and cursor.rowcount > 0:
            report["rows_backfilled"][table] = cursor.rowcount

    # Rows whose true organization comes from a parent, not from the column
    # default. Run after the plain backfill so it corrects any row the default
    # placed in the wrong organization, and only where the parent actually says
    # something different -- it never invents an organization.
    for table, fk, parent, parent_key in DERIVED_BACKFILL:
        if table not in tables or parent not in tables:
            continue
        cursor.execute(
            """UPDATE %s SET organization_id = (
                   SELECT p.organization_id FROM %s p WHERE p.%s = %s.%s)
               WHERE EXISTS (SELECT 1 FROM %s p WHERE p.%s = %s.%s
                             AND p.organization_id <> %s.organization_id)"""
            % (table, parent, parent_key, table, fk,
               parent, parent_key, table, fk, table)
        )
        if cursor.rowcount and cursor.rowcount > 0:
            report["rows_backfilled"][table + " (derived)"] = cursor.rowcount

    report["indexes_created"] = create_org_indexes(cursor)

    return report


def create_org_indexes(cursor):
    """(Re)create the organization_id indexes. Idempotent.

    Called again by the identity migration, because rebuilding a table to change
    its primary key drops the indexes that were attached to it.
    """
    tables = _existing_tables(cursor)
    created = []
    for name, target in ORG_INDEXES:
        table = target.split(" ")[0]
        if table not in tables:
            continue
        cursor.execute("CREATE INDEX IF NOT EXISTS %s ON %s" % (name, target))
        created.append(name)
    return created
