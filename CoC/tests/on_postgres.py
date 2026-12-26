"""Run one test script against Postgres instead of its temporary SQLite file.

    GLASSBOX_TEST_POSTGRES=postgres://... python tests/on_postgres.py tests/test_roles.py

Every SQLite file a test would have used becomes a separate schema on the server, so
tests stay apart. The schemas are dropped at the end.
"""
import hashlib
import os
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
