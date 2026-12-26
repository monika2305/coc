"""Postgres support: the translation, and on a real server the promises SQLite gives.

    python tests/test_postgres.py                                    # translation only
    GLASSBOX_TEST_POSTGRES=postgres://... python tests/test_postgres.py
"""
import os
import sqlite3
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
URL = os.environ.get("GLASSBOX_TEST_POSTGRES")
os.environ["DATABASE_URL"] = "sqlite:///" + (Path(tempfile.mkdtemp()) / "unused.db").as_posix()

import api  # noqa: E402
import actors  # noqa: E402
import demo_mode  # noqa: E402
import postgres  # noqa: E402
import repositories  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

checks = failures = 0


def check(label, ok, detail=""):
    global checks, failures
    checks += 1
    failures += not ok
    print("%s  %s%s" % ("PASS" if ok else "FAIL", label, "" if ok else "  -> %r" % (detail,)))


def refused(call, kind=sqlite3.IntegrityError):
    try:
        call()
    except kind as error:
        return str(error) or "refused"
    return ""


print("== A. translation")
t = postgres.translate
check("A1 placeholders", t("SELECT * FROM a WHERE b = ? AND c = ?", True) == "SELECT * FROM a WHERE b = %s AND c = %s")
check("A2 quoted text is left alone", t("SELECT '?', 'CURRENT_TIMESTAMP', '5%' WHERE a = ?", True)
      == "SELECT '?', 'CURRENT_TIMESTAMP', '5%%' WHERE a = %s")
check("A3 the current time is text in SQLite's format", "HH24:MI:SS" in t("UPDATE a SET b = CURRENT_TIMESTAMP", False))
check("A4 a time from now", "::interval" in t("SELECT datetime('now', ?)", True) and "?" not in t("SELECT datetime('now', ?)", True))
template = api.get_conn(":memory:")
api._create_tables(template)
objects = template.execute("SELECT type, sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'").fetchall()
tables = [postgres.table_sql(o["sql"]) for o in objects if o["type"] == "table"]
check("A4b or a fixed time", "'-1 second'::interval" in t("SELECT datetime('now', '-1 second')", False))
check("A5 every table translates", len(tables) > 30 and not any(
    w in s for s in tables for w in ("AUTOINCREMENT", " REAL", "NOCASE,", " INTEGER")), len(tables))
check("A6 every trigger translates", len([s for o in objects if o["type"] == "trigger"
                                          for s in postgres.trigger_sql(o["sql"])]) == 3)
order = [name for name, _ in postgres._parents_first(
    template, {o["name"]: "" for o in template.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")})]
check("A7 a table comes after the ones it refers to", order.index("candidate_core") < order.index("candidate_audit")
      and order.index("organization_memberships") < order.index("sessions"))
check("A8 something it does not know is refused", bool(refused(
    lambda: postgres.trigger_sql("CREATE TRIGGER x AFTER INSERT ON y BEGIN SELECT 1; END"), ValueError)))

check("A9 a chosen SQLite file wins over a configured server", not postgres.chosen("postgres://x", Path("a.db"))
      and postgres.chosen("postgres://x", None) and not postgres.chosen(None, None))

if not URL:
    print("No Postgres server given, so only the translation was checked.")
    print("\n%d checks, %d failed" % (checks, failures))
    sys.exit(1 if failures else 0)

import psycopg  # noqa: E402

SCHEMA = "t_pg_" + os.urandom(4).hex()
with psycopg.connect(URL, autocommit=True) as admin:
    admin.execute("CREATE SCHEMA " + SCHEMA)
api.DATABASE_SERVER, api.postgres, api.DB_PATH = URL, postgres, None
connect, apply_schema = postgres.connect, postgres.apply_schema
postgres.connect = lambda url: connect(url, SCHEMA)
postgres.apply_schema = lambda url, template: apply_schema(url, template, SCHEMA)
os.environ["GLASSBOX_PREAUTH_ACCESS"] = "open"
CTX = repositories.default_org_context()


def scalar(sql, params=()):
    conn = api.get_conn()
    try:
        return conn.execute(sql, params).fetchone()[0]
    finally:
        conn.close()


try:
    print("== B. setting up")
    errors = []

    def setup():
        try:
            api.init_db()
        except Exception as error:
            errors.append(repr(error))

    starts = [threading.Thread(target=setup) for _ in range(3)]
    [s.start() for s in starts]
    [s.join() for s in starts]
    check("B1 three servers can start at once", errors == [], errors)
    conn = api.get_conn()
    missing = [n for n in order if [r["name"] for r in conn.execute("PRAGMA table_info(%s)" % n)]
               != [r["name"] for r in template.execute("PRAGMA table_info(%s)" % n)]]
    check("B2 every table and column is there", missing == [], missing)
    check("B3 with the starting formula", tuple(conn.execute(
        "SELECT weight_resume, weight_assessment, weight_experience, is_locked FROM evaluation_criteria").fetchone())
        == (0.5, 0.3, 0.2, 1))
    conn.close()
    client = TestClient(api.app)
    check("B4 the sample data loads", client.post("/seed-sample?both_jobs=true").status_code == 200)
    before = scalar("SELECT COUNT(*) FROM candidate_core")
    conn = api.get_conn()
    conn.execute("ALTER TABLE ai_feedback DROP COLUMN bias_flag_reason")
    conn.close()
    api.init_db()
    conn = api.get_conn()
    check("B5 starting again adds a missing column and keeps every row", before == 32
          and scalar("SELECT COUNT(*) FROM candidate_core") == 32
          and "bias_flag_reason" in {r[1] for r in conn.execute("PRAGMA table_info(ai_feedback)")})

    print("== C. what SQLite promised")
    row = conn.execute("SELECT id, job_id FROM candidate_core ORDER BY id").fetchone()
    check("C1 rows read by name and position", row["ID"] == row[0] and dict(row) == {"id": row[0], "job_id": row[1]})
    problem = refused(lambda: conn.execute("DELETE FROM candidate_core WHERE id = 'C01'"))
    check("C2 a person with a history cannot simply be deleted", bool(problem), problem)
    check("C3 after a failure nothing is quietly half saved", bool(refused(conn.commit, sqlite3.OperationalError)))
    conn.close()
    for verb, sql in (("changed", "UPDATE audit_ledger SET subject = 'x'"), ("deleted", "DELETE FROM audit_ledger"),
                      ("emptied", "TRUNCATE audit_ledger")):
        conn = api.get_conn()
        check("C4 the audit log cannot be " + verb, "append-only" in refused(lambda: conn.execute(sql)))
        conn.close()
    conn = api.get_conn()
    conn.execute("INSERT INTO users (id, email) VALUES ('u1', 'Asha@example.com')")
    check("C5 an email is the same in any case", bool(refused(
        lambda: conn.execute("INSERT INTO users (id, email) VALUES ('u2', 'asha@EXAMPLE.com')"))))
    conn.close()
    check("C6 closing without saving undoes the work", scalar("SELECT COUNT(*) FROM users") == 0)
    conn = api.get_conn()
    conn.execute("UPDATE candidate_core SET raw_resume_text = ? WHERE id = 'C01'", ("a\x00b 100% ' ok?",))
    check("C7 odd characters are stored safely", conn.execute(
        "SELECT raw_resume_text FROM candidate_core WHERE id = 'C01'").fetchone()[0] == "ab 100% ' ok?")
    conn.close()

    print("== D. many people at once")
    seqs = scalar("SELECT MAX(seq) FROM audit_ledger")

    def write():
        try:
            for _ in range(5):
                c = api.get_conn()
                repositories.timeline.log_event(c, CTX, "C01", "Test", "OK", "at once", actor=actors.SYSTEM)
                c.commit()
                c.close()
        except Exception as error:
            errors.append(repr(error))

    writers = [threading.Thread(target=write) for _ in range(6)]
    [w.start() for w in writers]
    [w.join() for w in writers]
    conn = api.get_conn()
    state = repositories.ledger.verify(conn, CTX)
    conn.close()
    check("D1 the log stays in order with no gaps", errors == [] and state["intact"]
          and scalar("SELECT MAX(seq) FROM audit_ledger") == seqs + 30, (errors, state["problems"][:2]))
    for _ in range(25):
        api.get_conn()  # dropped without closing
    check("D2 connections someone forgot to close are reused", client.get("/health").json()["checks"]["database"]["ok"])

    print("== E. after a restart")
    client.post("/candidate/selection/toggle", json={"candidate_id": "C02", "job_id": "job_001"})
    saved = scalar("SELECT COUNT(*) FROM candidate_selection")
    head = client.get("/audit-ledger/verify").json()["head"]
    for database in postgres._databases.values():
        database.pool.close()
    postgres._databases.clear()
    api.init_db()
    check("E1 decisions and the log are still there", saved == 1 == scalar("SELECT COUNT(*) FROM candidate_selection")
          and client.get("/audit-ledger/verify").json()["head"] == head and client.get("/audit-ledger/verify").json()["intact"])

    conn = api.get_conn()
    raw = conn._raw
    pid = raw.info.backend_pid
    conn.close()
    raw.glassbox_used = 0  # as if unused for a while
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute("SELECT pg_terminate_backend(%s)", (pid,))
    check("E2 a server that went to sleep is reconnected to", scalar("SELECT COUNT(*) FROM candidate_core") == 32)
    os.environ["GLASSBOX_PUBLIC_DEMO"] = "on"

    def start_demo():
        try:
            demo_mode.start(api.get_conn, CTX, lambda: None)
        except Exception as error:
            errors.append(repr(error))

    starts = [threading.Thread(target=start_demo) for _ in range(4)]
    [s.start() for s in starts]
    [s.join() for s in starts]
    check("E3 servers starting together make each demo account once",
          errors == [] and scalar("SELECT COUNT(*) FROM users") == len(demo_mode.EMAILS), errors)
finally:
    for database in postgres._databases.values():
        database.pool.close()
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute("DROP SCHEMA %s CASCADE" % SCHEMA)

print("\n%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
