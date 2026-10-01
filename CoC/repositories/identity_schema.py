"""Identity schema: users, organization memberships, server-side sessions.

SCHEMA ONLY. This module creates tables and nothing else. It generates no ids,
issues no sessions, hashes no passwords and is not consulted by any request.
Authentication arrives in Phase 3C/3D; this is the storage it will use.

WHY USERS ARE NOT TENANT-SCOPED
-------------------------------
Everything else in this database is tenant-owned, so it is worth saying plainly
why ``users`` is not. A person is not owned by an organization: the same human
may be an admin of one organization and a reviewer at another, and they sign in
once with one identity. So ``users.id`` is a GLOBAL surrogate key, in the same
category as ``organizations.id`` and the AUTOINCREMENT rowids -- deliberately not
``(organization_id, id)`` like candidates and jobs.

What *is* tenant-scoped is the relationship. ``organization_memberships`` uses the
convention established by the Phase 2 identity migration,
``PRIMARY KEY (organization_id, user_id)``, so a user holds one role per
organization and may hold different roles in different ones. Role therefore lives
on the membership and never on the user -- a role has no meaning without an
organization to hold it in.

EMAIL CASE SENSITIVITY -- A NEW DECISION, STATED EXPLICITLY
----------------------------------------------------------
There is no email normalization convention anywhere in GlassBox today: candidate
emails are stored exactly as supplied, and no column uses COLLATE NOCASE. This
module introduces one, for ``users.email`` only, because login identity is a
different problem from contact data: if ``Alice@x.com`` and ``alice@x.com`` could
both exist as separate logins, "one login identity per person" would be false and
the difference between two accounts would be invisible to the person using them.

The column is therefore declared ``COLLATE NOCASE``, which makes the UNIQUE index
itself case-insensitive rather than relying on every caller to lower-case first.
Two limitations are accepted and recorded rather than hidden:

  * SQLite's NOCASE folds ASCII A-Z only, so it does not case-fold non-ASCII
    characters. Full Unicode canonicalization is a Phase 3C concern, where the
    registration path can normalize before insert.
  * It does not address other address-level equivalences (dots, plus-tags,
    punycode). Those are policy, not storage, and are deliberately out of scope.

Candidate emails in ``candidate_audit`` are untouched: they are contact details
for a person being evaluated, not credentials, and changing their comparison
semantics would be a behavioural change to existing data.

ROLE AND STATUS VOCABULARIES
----------------------------
Both are enforced by CHECK constraints rather than left to application code,
which matches how this project has treated every other invariant: Phase 2's
conclusion was that the database must express the model so it cannot regress
through application changes alone. The cost is that widening a vocabulary needs a
table rebuild -- which is affordable precisely because
``repositories.identity_migration`` already does exactly that, guarded, atomic and
tested. A test asserts the accepted values so a future change is deliberate.

Roles are the four from the Phase 3A audit: admin, recruiter, reviewer,
compliance. "Candidate" is NOT among them -- candidates are external subjects of
an evaluation, not members of the organization doing the evaluating. Giving them a
membership would hand them an organization context, which is the opposite of what
blind screening requires.

Membership status is ``invited | active | suspended | revoked``. The brief's
minimum was invited/active/suspended; ``revoked`` is added because access removal
must not delete the row -- membership history is audit evidence about who could
see candidate data and when. ``suspended`` reads as reversible, ``revoked`` as
final, and conflating them would lose that distinction. Nothing in this schema
ever deletes a membership.

SESSIONS
--------
Stored server-side and opaque, which is the Phase 3A recommendation: an audit
product needs immediate revocation, and a self-contained token cannot be
withdrawn. ``revoked_at`` and ``expires_at`` are columns rather than implied
state so that both "this session ended" and "when, and was it deliberate" remain
answerable. No access token, refresh token or JWT field exists here, and no
plaintext secret is stored: a session id is a bearer value that this phase never
generates.
"""
from .base import DEFAULT_ORGANIZATION_ID  # noqa: F401  (documents the shared vocabulary)

USER_STATUSES = ("active", "suspended")
MEMBERSHIP_ROLES = ("admin", "recruiter", "reviewer", "compliance")
MEMBERSHIP_STATUSES = ("invited", "active", "suspended", "revoked")

# A TEXT PRIMARY KEY in SQLite permits NULL unless NOT NULL is stated, so every
# key column below says so explicitly rather than relying on PRIMARY KEY alone.
CREATE_USERS_SQL = """
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY NOT NULL,
        email TEXT NOT NULL UNIQUE COLLATE NOCASE,
        display_name TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'active'
            CHECK (status IN ('active', 'suspended')),
        -- NULL means "no local password": an invited user who has not set one, or
        -- an account that will authenticate through an external provider. No
        -- hashing happens in this phase; the column exists so Phase 3C does not
        -- need a migration to store one.
        password_hash TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
"""

CREATE_MEMBERSHIPS_SQL = """
    CREATE TABLE IF NOT EXISTS organization_memberships (
        organization_id TEXT NOT NULL,
        user_id TEXT NOT NULL,
        role TEXT NOT NULL
            CHECK (role IN ('admin', 'recruiter', 'reviewer', 'compliance')),
        status TEXT NOT NULL DEFAULT 'invited'
            CHECK (status IN ('invited', 'active', 'suspended', 'revoked')),
        -- Who extended the invitation. NULL for a founding admin or a
        -- self-provisioned organization, so the column is nullable; a NULL
        -- satisfies the foreign key under SQLite's MATCH NONE semantics.
        invited_by TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (organization_id, user_id),
        FOREIGN KEY (organization_id) REFERENCES organizations (id),
        FOREIGN KEY (user_id) REFERENCES users (id),
        FOREIGN KEY (invited_by) REFERENCES users (id)
    )
"""

CREATE_SESSIONS_SQL = """
    CREATE TABLE IF NOT EXISTS sessions (
        id TEXT PRIMARY KEY NOT NULL,
        user_id TEXT NOT NULL,
        organization_id TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        expires_at TIMESTAMP NOT NULL,
        revoked_at TIMESTAMP,
        user_agent TEXT NOT NULL DEFAULT '',
        ip TEXT NOT NULL DEFAULT '',
        FOREIGN KEY (user_id) REFERENCES users (id),
        FOREIGN KEY (organization_id) REFERENCES organizations (id),
        -- The constraint that matters: a session may only exist for a
        -- (organization, user) pair that is actually a membership. The two
        -- single-column keys above are implied by this one, and are declared
        -- anyway so the schema states each relationship it relies on.
        FOREIGN KEY (organization_id, user_id)
            REFERENCES organization_memberships (organization_id, user_id)
    )
"""

# Only indexes that serve a lookup this design actually performs. Deliberately
# absent, with reasons, so a later reader does not "fix" the omission:
#   users.email                -- the UNIQUE constraint already indexes it
#   memberships by org         -- organization_id leads the primary key
#   sessions by id             -- that is the primary key
IDENTITY_INDEXES = (
    # "which organizations does this user belong to" -- user_id is the trailing
    # half of the primary key, so it needs an index of its own.
    ("idx_memberships_user", "organization_memberships (user_id, status)"),
    # "end every session for this user", used by revocation.
    ("idx_sessions_user", "sessions (user_id)"),
    # Expiry sweeps only ever care about sessions that are not already revoked,
    # so this is partial rather than a full index on expires_at.
    ("idx_sessions_live_expiry", "sessions (expires_at) WHERE revoked_at IS NULL"),
)


def apply_identity_schema(cursor):
    """Create the identity tables and their indexes. Idempotent.

    Safe on a fresh database, on one already migrated through Phase 2.5, and on
    re-run: every statement is CREATE ... IF NOT EXISTS, nothing is dropped or
    rebuilt, no row is inserted, and no existing table is altered. In particular
    this creates no users, no memberships and no sessions -- not even for the demo
    organization, because attaching the demo workspace to a permanent user is a
    Phase 3G decision.

    Must run after the organizations table exists, since two tables reference it.
    """
    report = {"tables_created": [], "indexes_created": []}
    existing = {r[0] for r in cursor.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'")}

    for name, ddl in (("users", CREATE_USERS_SQL),
                      ("organization_memberships", CREATE_MEMBERSHIPS_SQL),
                      ("sessions", CREATE_SESSIONS_SQL)):
        cursor.execute(ddl)
        if name not in existing:
            report["tables_created"].append(name)

    for index_name, target in IDENTITY_INDEXES:
        cursor.execute("CREATE INDEX IF NOT EXISTS %s ON %s" % (index_name, target))
        report["indexes_created"].append(index_name)

    return report
