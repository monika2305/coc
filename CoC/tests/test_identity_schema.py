"""
Phase 3B: the identity model exists in the database, and nothing else changed.

This suite proves two opposite things at once.

What EXISTS: a global user identity, tenant-scoped memberships that let one
person hold different roles in different organizations, and session storage that
can express expiry and revocation -- with the database enforcing the shape, so
the model cannot be quietly broken by application code later.

What is still absent: public sign-up and any role check. Sign-in now exists and
is covered by test_sign_in.py; here we assert that nobody is signed in without
asking, and that `default_org_context()` is still the source of organization context.

Runs against a throwaway SQLite DB; reads clearhire.db only to confirm the
migration preserved it.

    python tests/test_identity_schema.py
"""
import io
import json
import os
import pathlib
import shutil
import sqlite3
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

workdir = pathlib.Path(tempfile.mkdtemp())
import api  # noqa: E402
import repositories  # noqa: E402
from repositories import identity_schema  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

api.DB_PATH = workdir / "identity.db"
api.init_db()
c = TestClient(api.app)

fails = []
total = [0]


def check(label, cond, detail=""):
    total[0] += 1
    line = ("PASS  " if cond else "FAIL  ") + label + (("  -> " + str(detail)) if detail else "")
    print(line.encode("ascii", "backslashreplace").decode("ascii"))
    if not cond:
        fails.append(label)


ORG_A = repositories.DEFAULT_ORGANIZATION_ID
ORG_B = "org_identity_second"


def tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def pk_order(conn, table):
    rows = [(r[5], r[1]) for r in conn.execute("PRAGMA table_info(%s)" % table) if r[5]]
    return tuple(n for _p, n in sorted(rows, key=lambda x: x[0]))


def unique_keys(conn, table):
    out = set()
    for idx in conn.execute("PRAGMA index_list(%s)" % table):
        if idx[2]:
            out.add(tuple(r[2] for r in conn.execute("PRAGMA index_info(%s)" % idx[1])))
    return out


def fk_map(conn, table):
    grouped = {}
    for r in conn.execute("PRAGMA foreign_key_list(%s)" % table):
        g = grouped.setdefault(r[0], [r[2], [], [], r[6]])
        g[1].append(r[3])
        g[2].append(r[4])
    return {tuple(v[1]): (v[0], tuple(v[2]), v[3]) for v in grouped.values()}


def expect_rejected(label, sql, params=(), kind=sqlite3.IntegrityError):
    conn = api.get_conn()
    try:
        conn.execute(sql, params)
        conn.commit()
        check(label, False, "the write was ACCEPTED")
    except kind as e:
        check(label, True, str(e)[:70])
    finally:
        conn.close()


def expect_accepted(label, sql, params=()):
    conn = api.get_conn()
    try:
        conn.execute(sql, params)
        conn.commit()
        check(label, True)
    except sqlite3.Error as e:
        check(label, False, "rejected: %s" % e)
    finally:
        conn.close()


# =========================================================================
# 1-4. the tables exist, and the existing ones are intact
# =========================================================================
conn = api.get_conn()
present = tables(conn)
check("T1 users table exists", "users" in present)
check("T3 organization_memberships table exists", "organization_memberships" in present)
check("T4 sessions table exists", "sessions" in present)
check("T2 organizations table remains intact",
      "organizations" in present and
      [r[1] for r in conn.execute("PRAGMA table_info(organizations)")]
      == ["id", "name", "is_demo", "created_at", "updated_at"],
      [r[1] for r in conn.execute("PRAGMA table_info(organizations)")])
check("T2 candidate and job tables are still present",
      {"candidate_core", "candidate_audit", "job_openings"} <= present)

# shape
check("S users.id is the sole primary key (global, not tenant-scoped)",
      pk_order(conn, "users") == ("id",), pk_order(conn, "users"))
check("S users.email is globally unique", ("email",) in unique_keys(conn, "users"))
check("T9 membership key is (organization_id, user_id)",
      pk_order(conn, "organization_memberships") == ("organization_id", "user_id"),
      pk_order(conn, "organization_memberships"))
check("S sessions.id is an opaque global primary key",
      pk_order(conn, "sessions") == ("id",))
check("S users has no role column (role belongs to the membership)",
      "role" not in [r[1] for r in conn.execute("PRAGMA table_info(users)")])
check("S users has no organization_id (users are not tenant-owned)",
      "organization_id" not in [r[1] for r in conn.execute("PRAGMA table_info(users)")])
check("S password_hash exists and is nullable",
      [(r[1], r[3]) for r in conn.execute("PRAGMA table_info(users)")
       if r[1] == "password_hash"] == [("password_hash", 0)])

# foreign keys, all NO ACTION
m_fks = fk_map(conn, "organization_memberships")
check("F membership -> organizations",
      m_fks.get(("organization_id",)) == ("organizations", ("id",), "NO ACTION"), m_fks)
check("F membership -> users",
      m_fks.get(("user_id",)) == ("users", ("id",), "NO ACTION"), m_fks)
check("F membership.invited_by -> users",
      m_fks.get(("invited_by",)) == ("users", ("id",), "NO ACTION"), m_fks)
s_fks = fk_map(conn, "sessions")
check("F session -> users", s_fks.get(("user_id",)) == ("users", ("id",), "NO ACTION"), s_fks)
check("F session -> organizations",
      s_fks.get(("organization_id",)) == ("organizations", ("id",), "NO ACTION"), s_fks)
check("F session -> membership (the invariant that matters)",
      s_fks.get(("organization_id", "user_id"))
      == ("organization_memberships", ("organization_id", "user_id"), "NO ACTION"), s_fks)
check("F no cascading delete was invented",
      all(v[2] == "NO ACTION" for v in list(m_fks.values()) + list(s_fks.values())))

# indexes
idx = {r[0] for r in conn.execute(
    "SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL")}
for want in ("idx_memberships_user", "idx_sessions_user", "idx_sessions_live_expiry"):
    check("X %s exists" % want, want in idx, sorted(n for n in idx if "sess" in n or "member" in n))
check("X email needs no extra index (the UNIQUE constraint covers it)",
      not any(n.startswith("idx_users_email") for n in idx))
conn.close()


# =========================================================================
# 5-8. user identity is global and unique
# =========================================================================
expect_accepted("T5 a user can be created",
                "INSERT INTO users (id, email, display_name) VALUES ('u_alice', 'alice@example.test', 'Alice')")
expect_accepted("T5 a second, different user can be created",
                "INSERT INTO users (id, email, display_name) VALUES ('u_bob', 'bob@example.test', 'Bob')")
expect_rejected("T8 two users cannot share a user id",
                "INSERT INTO users (id, email) VALUES ('u_alice', 'other@example.test')")
expect_rejected("T8 two users cannot share an email",
                "INSERT INTO users (id, email) VALUES ('u_clone', 'alice@example.test')")
expect_rejected("T8 email uniqueness is case-insensitive (one login per person)",
                "INSERT INTO users (id, email) VALUES ('u_case', 'ALICE@EXAMPLE.TEST')")
expect_rejected("S an unknown user status is refused by the CHECK constraint",
                "INSERT INTO users (id, email, status) VALUES ('u_bad', 'bad@example.test', 'pending')")
conn = api.get_conn()
check("S the documented user statuses are exactly what the table accepts",
      identity_schema.USER_STATUSES == ("active", "suspended"), identity_schema.USER_STATUSES)
check("S a user defaults to active",
      conn.execute("SELECT status FROM users WHERE id='u_alice'").fetchone()["status"] == "active")
check("S password_hash is NULL until a password is set (none is set here)",
      conn.execute("SELECT password_hash FROM users WHERE id='u_alice'").fetchone()["password_hash"] is None)
conn.close()


# =========================================================================
# 6-7. the same user in two organizations, with different roles
# =========================================================================
conn = api.get_conn()
repositories.organizations.create_organization(conn, ORG_B, "Second Workspace", is_demo=False)
conn.commit()
conn.close()

expect_accepted("T6 a user can be a member of the first organization",
                """INSERT INTO organization_memberships (organization_id, user_id, role, status)
                   VALUES (?, 'u_alice', 'admin', 'active')""", (ORG_A,))
expect_accepted("T6 the SAME user can also be a member of a second organization",
                """INSERT INTO organization_memberships (organization_id, user_id, role, status)
                   VALUES (?, 'u_alice', 'reviewer', 'active')""", (ORG_B,))
conn = api.get_conn()
roles = {r["organization_id"]: r["role"] for r in conn.execute(
    "SELECT organization_id, role FROM organization_memberships WHERE user_id='u_alice'")}
check("T7 the same user holds different roles in different organizations",
      roles == {ORG_A: "admin", ORG_B: "reviewer"}, roles)
check("T6 both memberships are retrievable for that user", len(roles) == 2)
conn.close()

expect_rejected("T9 a user cannot hold two memberships in one organization",
                """INSERT INTO organization_memberships (organization_id, user_id, role)
                   VALUES (?, 'u_alice', 'recruiter')""", (ORG_A,))
expect_rejected("S an unknown role is refused by the CHECK constraint",
                """INSERT INTO organization_memberships (organization_id, user_id, role)
                   VALUES (?, 'u_bob', 'superuser')""", (ORG_A,))
expect_rejected("S 'candidate' is NOT an organization role",
                """INSERT INTO organization_memberships (organization_id, user_id, role)
                   VALUES (?, 'u_bob', 'candidate')""", (ORG_A,))
expect_rejected("S an unknown membership status is refused",
                """INSERT INTO organization_memberships (organization_id, user_id, role, status)
                   VALUES (?, 'u_bob', 'recruiter', 'deleted')""", (ORG_A,))
check("S the documented role vocabulary matches the constraint",
      identity_schema.MEMBERSHIP_ROLES == ("admin", "recruiter", "reviewer", "compliance"),
      identity_schema.MEMBERSHIP_ROLES)
# Every documented role must actually be accepted, checked by inserting and
# removing each one rather than by trusting the CHECK text.
conn = api.get_conn()
accepted_roles = []
for role in identity_schema.MEMBERSHIP_ROLES:
    try:
        conn.execute("""INSERT INTO organization_memberships (organization_id, user_id, role)
                        VALUES (?, 'u_bob', ?)""", (ORG_B, role))
        accepted_roles.append(role)
        conn.execute("DELETE FROM organization_memberships WHERE organization_id=? AND user_id='u_bob'",
                     (ORG_B,))
    except sqlite3.IntegrityError:
        pass
conn.rollback()
conn.close()
check("S every documented role is accepted by the database",
      accepted_roles == list(identity_schema.MEMBERSHIP_ROLES), accepted_roles)

# revocation preserves history rather than deleting the row
expect_accepted("S access removal is a status change, not a delete",
                """UPDATE organization_memberships SET status = 'revoked', updated_at = CURRENT_TIMESTAMP
                   WHERE organization_id = ? AND user_id = 'u_alice'""", (ORG_B,))
conn = api.get_conn()
row = conn.execute("""SELECT status FROM organization_memberships
                      WHERE organization_id=? AND user_id='u_alice'""", (ORG_B,)).fetchone()
check("S the revoked membership row still exists (auditable)",
      row is not None and row["status"] == "revoked", row and row["status"])
conn.execute("""UPDATE organization_memberships SET status='active'
                WHERE organization_id=? AND user_id='u_alice'""", (ORG_B,))
conn.commit()
conn.close()


# =========================================================================
# 10-13. invalid parent references fail (FK enforcement is on)
# =========================================================================
expect_rejected("T10 a membership in a nonexistent organization is refused",
                """INSERT INTO organization_memberships (organization_id, user_id, role)
                   VALUES ('org_does_not_exist', 'u_bob', 'recruiter')""")
expect_rejected("T11 a membership for a nonexistent user is refused",
                """INSERT INTO organization_memberships (organization_id, user_id, role)
                   VALUES (?, 'u_ghost', 'recruiter')""", (ORG_A,))
expect_rejected("S an invited_by pointing at a nonexistent user is refused",
                """INSERT INTO organization_memberships (organization_id, user_id, role, invited_by)
                   VALUES (?, 'u_bob', 'recruiter', 'u_ghost')""", (ORG_A,))
expect_accepted("S invited_by may be NULL (a founding admin has no inviter)",
                """INSERT INTO organization_memberships (organization_id, user_id, role, invited_by)
                   VALUES (?, 'u_bob', 'recruiter', NULL)""", (ORG_A,))

expect_rejected("T12 a session for a nonexistent user is refused",
                """INSERT INTO sessions (id, user_id, organization_id, expires_at)
                   VALUES ('s_bad_user', 'u_ghost', ?, '2099-01-01 00:00:00')""", (ORG_A,))
expect_rejected("T13 a session for a nonexistent organization is refused",
                """INSERT INTO sessions (id, user_id, organization_id, expires_at)
                   VALUES ('s_bad_org', 'u_alice', 'org_does_not_exist', '2099-01-01 00:00:00')""")
expect_rejected("S a session for a real user and real org with NO membership is refused",
                """INSERT INTO sessions (id, user_id, organization_id, expires_at)
                   VALUES ('s_no_member', 'u_bob', ?, '2099-01-01 00:00:00')""", (ORG_B,))
expect_accepted("S a session for an actual membership is accepted",
                """INSERT INTO sessions (id, user_id, organization_id, expires_at, user_agent, ip)
                   VALUES ('s_ok', 'u_alice', ?, '2099-01-01 00:00:00', 'probe/1.0', '127.0.0.1')""",
                (ORG_A,))
expect_rejected("S two sessions cannot share an id",
                """INSERT INTO sessions (id, user_id, organization_id, expires_at)
                   VALUES ('s_ok', 'u_alice', ?, '2099-01-01 00:00:00')""", (ORG_A,))


# =========================================================================
# 14-15. sessions can express revocation and expiry
# =========================================================================
conn = api.get_conn()
row = conn.execute("SELECT * FROM sessions WHERE id='s_ok'").fetchone()
check("T14 a new session is not revoked", row["revoked_at"] is None)
check("T15 a session carries an expiry", row["expires_at"] == "2099-01-01 00:00:00")
check("S a session records its organization context", row["organization_id"] == ORG_A)
check("S a session records user agent and ip for auditability",
      (row["user_agent"], row["ip"]) == ("probe/1.0", "127.0.0.1"))
conn.execute("UPDATE sessions SET revoked_at = CURRENT_TIMESTAMP WHERE id='s_ok'")
conn.commit()
check("T14 a session can be revoked",
      conn.execute("SELECT revoked_at FROM sessions WHERE id='s_ok'").fetchone()["revoked_at"] is not None)
conn.execute("""INSERT INTO sessions (id, user_id, organization_id, expires_at)
                VALUES ('s_expired', 'u_alice', ?, '2000-01-01 00:00:00')""", (ORG_A,))
conn.commit()
live = conn.execute(
    """SELECT COUNT(*) AS c FROM sessions
       WHERE revoked_at IS NULL AND expires_at > CURRENT_TIMESTAMP""").fetchone()["c"]
check("T15 an expired session is distinguishable from a live one", live == 0, live)
expired = conn.execute(
    "SELECT COUNT(*) AS c FROM sessions WHERE expires_at <= CURRENT_TIMESTAMP").fetchone()["c"]
check("T15 the expired session is identifiable for cleanup", expired == 1, expired)
check("S no session was created by the application itself",
      conn.execute("SELECT COUNT(*) AS c FROM sessions WHERE id NOT LIKE 's_%'").fetchone()["c"] == 0)
check("S no plaintext credential column exists anywhere in the identity tables",
      not any(col[1].lower() in ("password", "secret", "token", "api_key")
              for t in ("users", "organization_memberships", "sessions")
              for col in conn.execute("PRAGMA table_info(%s)" % t)))
conn.close()


# =========================================================================
# 16-19. migration: idempotent, non-destructive, preserves everything
# =========================================================================
conn = api.get_conn()
before = {t: conn.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
          for t in ("users", "organization_memberships", "sessions", "organizations")}
report = repositories.apply_identity_schema(conn.cursor())
conn.commit()
after = {t: conn.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0] for t in before}
check("T16 re-running the schema step creates no table", report["tables_created"] == [],
      report["tables_created"])
check("T16 re-running the schema step duplicates no identity record", after == before,
      {k: (before[k], after[k]) for k in before if before[k] != after[k]})
api.init_db()
conn2 = api.get_conn()
again = {t: conn2.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0] for t in before}
check("T16 a full init_db re-run is idempotent too", again == before,
      {k: (before[k], again[k]) for k in before if before[k] != again[k]})
check("T16 init_db created no users of its own",
      conn2.execute("SELECT COUNT(*) AS c FROM users WHERE id NOT LIKE 'u_%'").fetchone()["c"] == 0)
check("S the demo organization was NOT attached to a user",
      conn2.execute("""SELECT COUNT(*) AS c FROM organization_memberships
                       WHERE organization_id = ? AND user_id NOT LIKE 'u_%'""",
                    (ORG_A,)).fetchone()["c"] == 0)
check("T19 FK enforcement is still on", conn2.execute("PRAGMA foreign_keys").fetchone()[0] == 1)
check("T19 no foreign key violations", conn2.execute("PRAGMA foreign_key_check").fetchall() == [])
conn2.close()

# the real database: existing rows untouched by the new schema
live_db = ROOT / "clearhire.db"
if live_db.exists():
    copy = workdir / "live_copy.db"
    shutil.copy(str(live_db), str(copy))
    probe = sqlite3.connect(str(copy))
    orgs_before = [tuple(r) for r in probe.execute("SELECT id, name, is_demo FROM organizations")]
    cands_before = [r[0] for r in probe.execute("SELECT id FROM candidate_core ORDER BY id")]
    jobs_before = [tuple(r) for r in probe.execute("SELECT id, job_code FROM job_openings ORDER BY id")]
    crit_before = probe.execute("""SELECT weight_resume, weight_assessment, weight_experience, is_locked
                                   FROM evaluation_criteria WHERE id = 1""").fetchone()
    probe.close()

    saved = api.DB_PATH
    api.DB_PATH = copy
    api.init_db()
    conn = api.get_conn()
    check("T17 existing organization rows are preserved",
          [tuple(r) for r in conn.execute("SELECT id, name, is_demo FROM organizations")] == orgs_before,
          orgs_before)
    check("T18 existing candidate ids are unchanged",
          [r[0] for r in conn.execute("SELECT id FROM candidate_core ORDER BY id")] == cands_before)
    check("T18 existing job ids and codes are unchanged",
          [tuple(r) for r in conn.execute("SELECT id, job_code FROM job_openings ORDER BY id")] == jobs_before)
    check("T19 scoring criteria are unchanged",
          tuple(conn.execute("""SELECT weight_resume, weight_assessment, weight_experience, is_locked
                                FROM evaluation_criteria WHERE id = 1""").fetchone()) == tuple(crit_before),
          crit_before)
    check("T19 the identity tables were added to the existing database",
          {"users", "organization_memberships", "sessions"} <= tables(conn))
    check("T19 and they are empty -- no identity was invented for existing data",
          all(conn.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0] == 0
              for t in ("users", "organization_memberships", "sessions")))
    conn.close()
    api.DB_PATH = saved
else:
    check("T17 live database available", False, "clearhire.db missing")


# =========================================================================
# 20. NEGATIVE: no sign-up, no roles, and no session unless someone signs in
# =========================================================================
# The schema, not app.routes: routes from an included router are not listed there.
paths = set(api.app.openapi()["paths"])
for absent in ("/login", "/auth/login", "/logout", "/auth/logout", "/register",
               "/signup", "/users", "/me", "/session", "/auth/session"):
    check("N no %s route exists" % absent, absent not in paths)
check("N the only /auth routes are sign-in and the LinkedIn verification ones",
      sorted(p for p in paths if p and p.startswith("/auth"))
      == ["/auth/linkedin/callback", "/auth/linkedin/login",
          "/auth/me", "/auth/sign-in", "/auth/sign-out"],
      sorted(p for p in paths if p and p.startswith("/auth")))

api.DB_PATH = workdir / "negative.db"
api.init_db()
nc = TestClient(api.app, client=("127.0.0.1", 40100))
nc.post("/reset")
nc.post("/seed-sample")
resp = nc.get("/rank?job_id=job_001")
check("N a normal request still works with no credentials", resp.status_code == 200)
check("N no session cookie is issued", len(resp.cookies) == 0, dict(resp.cookies))
check("N no Set-Cookie header is sent", "set-cookie" not in {k.lower() for k in resp.headers})
check("N default_org_context() still exists and is still used",
      callable(repositories.default_org_context)
      and "default_org_context()" in io.open(ROOT / "api.py", encoding="utf-8").read())
check("N the ranking response is unchanged in shape (no user/role fields)",
      not ({"user", "user_id", "role", "session"} & set(resp.json().keys())),
      sorted(resp.json().keys()))
check("N no RBAC/role enforcement exists in api.py",
      not any(tok in io.open(ROOT / "api.py", encoding="utf-8").read()
              for tok in ("require_role", "current_user", "has_role(", "Depends(")))
check("N no password hashing library is imported",
      not any(tok in io.open(ROOT / "api.py", encoding="utf-8").read()
              for tok in ("passlib", "bcrypt", "argon2", "hashlib.pbkdf2")))
check("N identity tables are not consulted by the request path",
      not any(t in io.open(ROOT / "api.py", encoding="utf-8").read()
              for t in ("FROM users", "FROM sessions", "FROM organization_memberships")))
check("N the interim pre-auth guard is still the only authorization mechanism",
      "security.require_preauth_privilege" in io.open(ROOT / "api.py", encoding="utf-8").read())


print("")
print("%d checks, %d failed" % (total[0], len(fails)))
if fails:
    print("FAILED: " + ", ".join(fails))
    sys.exit(1)
print("identity schema: OK")
