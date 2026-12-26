"""Run one test script against Postgres instead of its temporary SQLite file.

    GLASSBOX_TEST_POSTGRES=postgres://... python tests/on_postgres.py tests/test_roles.py

Every SQLite file a test would have used becomes a separate schema on the server, so
tests stay apart. The schemas are dropped at the end.
"""
import hashlib
import os
import re
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
URL = os.environ["GLASSBOX_TEST_POSTGRES"]
sys.path.insert(0, str(ROOT))
os.environ["DATABASE_URL"] = URL
RUN = os.urandom(4).hex()

import psycopg  # noqa: E402

import postgres  # noqa: E402

used = set()
connect, apply_schema = postgres.connect, postgres.apply_schema


def schema():
    path = str(sys.modules["api"].DB_PATH)
    name = "t_%s_%s" % (RUN, hashlib.sha256(path.encode()).hexdigest()[:12])
    if name not in used:
        used.add(name)
        with psycopg.connect(URL, autocommit=True) as conn:
            conn.execute("CREATE SCHEMA " + name)
    return name


postgres.connect = lambda url: connect(url, schema())
postgres.apply_schema = lambda url, template: apply_schema(url, template, schema())

postgres.chosen = lambda url, path: True  # use the server although the test picked a file

import demo_mode  # noqa: E402

demo_mode.keeps_data = lambda: False  # the tests reload the demo as they do on SQLite

set_env, pragma, translate = os._Environ.__setitem__, postgres.Connection._pragma, postgres.translate


def keep_url(env, key, value):
    if key != "DATABASE_URL":
        set_env(env, key, value)


def index_list(self, sql):
    """Only tests ask for a table's indexes."""
    table = re.match(r"PRAGMA index_list\((\w+)\)$", sql)
    if table:
        return self._raw.execute("SELECT indexname AS name FROM pg_indexes "
                                 "WHERE schemaname = current_schema() AND tablename = %s", table.groups()).fetchall()
    return pragma(self, sql)


os._Environ.__setitem__ = keep_url
postgres.Connection._pragma = index_list
postgres.translate = lambda sql, has: translate(re.sub(r"^(DROP TRIGGER \w+)$", r"\1 ON audit_ledger", sql), has)

sys.argv = sys.argv[1:]
code = 0
try:
    runpy.run_path(sys.argv[0], run_name="__main__")
except SystemExit as end:
    code = end.code
finally:
    for database in list(postgres._databases.values()):
        database.pool.close()
    with psycopg.connect(URL, autocommit=True) as conn:
        for name in used:
            conn.execute("DROP SCHEMA %s CASCADE" % name)
if not used and not code:
    code = "This suite never used Postgres"
sys.exit(code)
