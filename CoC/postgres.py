"""Run GlassBox on a Postgres server, for a host whose own disk is wiped on restart.

Used only when DATABASE_URL is a postgres:// address. Everywhere else GlassBox
keeps using a SQLite file, and nothing here runs.

The rest of the code is written once, for Python's sqlite3. ``connect`` returns an
object that behaves like a sqlite3 connection and translates what differs:

* Tables are defined once too. ``apply_schema`` reads the finished SQLite schema
  from an empty in-memory database and creates the same tables here.
* One writer at a time. SQLite locks the file for the first write of a transaction,
  and the audit ledger relies on that to keep its entries in order. Here the first
  write takes a lock that lasts until the transaction ends.
* Errors are raised as the sqlite3 ones, so callers catch the same thing.

A statement using SQLite features not listed below fails with an error rather than
being guessed at.
"""
import re
import sqlite3
import threading
import time
from functools import lru_cache

import psycopg
from psycopg.types.numeric import FloatLoader
from psycopg_pool import ConnectionPool, PoolTimeout

SCHEMES = ("postgres://", "postgresql://")
WRITER_LOCK = 7_301_447
RECHECK_AFTER = 20  # seconds unused before a connection is tested again

_STAMP = "to_char(%s, 'YYYY-MM-DD HH24:MI:SS')"
_NOW = _STAMP % "now() AT TIME ZONE 'utc'"  # the text SQLite's CURRENT_TIMESTAMP gives
_PIECES = re.compile(r"""('(?:[^']|'')*'|"[^"]*"|--[^\n]*)""")
_WRITES = ("INSERT", "UPDATE", "DELETE")


def is_url(value) -> bool:
    return str(value or "").strip().startswith(SCHEMES)


def chosen(url, path) -> bool:
    """A SQLite file picked explicitly wins, so no test can reach a real server by accident."""
    return bool(url) and path is None


def _outside_quotes(sql, change):
    """Apply ``change`` to the SQL only, never to quoted text or comments."""
    return "".join(piece if i % 2 else change(piece) for i, piece in enumerate(_PIECES.split(sql)))


@lru_cache(maxsize=2048)
def translate(sql, has_params):
    """A SQLite statement as Postgres writes it. INSERT OR ... is finished in _insert."""
    if has_params:
        sql = sql.replace("%", "%%")
    sql = re.sub(r"datetime\('now',\s*(\?|'[^']*')\)", lambda m: _STAMP % (
        "(now() AT TIME ZONE 'utc') + %s::interval" % m.group(1).replace("?", "%s")), sql)
    sql = re.sub(r"datetime\(([\w.]+)\)", r"substr(replace(\1, 'T', ' '), 1, 19)", sql)
    sql = re.sub(r"SELECT name FROM sqlite_master WHERE type = 'table'",
                 "SELECT tablename AS name FROM pg_tables WHERE schemaname = current_schema()", sql)

    def change(part):
        part = re.sub(r"\bCURRENT_TIMESTAMP\b", lambda m: _NOW, part)
        return part.replace("?", "%s") if has_params else part

    return _outside_quotes(sql, change)


class Row(tuple):
    """A result row read by position or by column name, like sqlite3.Row."""

    def __getitem__(self, key):
        if isinstance(key, str):
            try:
                return tuple.__getitem__(self, self._at[key.lower()])
            except KeyError:
                raise IndexError("No item with that key") from None
        return tuple.__getitem__(self, key)

    def keys(self):
        return list(self._names)


def _row_type(names):
    return type("Row", (Row,), {"_names": names, "_at": {n.lower(): i for i, n in enumerate(names)}})


def _rows(cursor):
    if not cursor.description:
        return tuple
    return _row_type([c.name for c in cursor.description])


class _Number(FloatLoader):
    """SUM and AVG come back as numeric. Give a whole count as int, the rest as float."""

    def load(self, data):
        text = bytes(data)
        return int(text) if text.lstrip(b"-").isdigit() else float(text)


def _value(value):
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, str) and "\x00" in value:
        return value.replace("\x00", "")  # Postgres text cannot hold it; some PDFs contain it
    return value


def _sqlite_error(error):
    kind = sqlite3.IntegrityError if isinstance(error, psycopg.IntegrityError) else sqlite3.OperationalError
    return kind(str(error))


class _Database:
    """One server (and schema): its pooled connections and what its tables look like."""

    def __init__(self, url, schema):
        self.schema = schema
        self._catalog = None
        options = {"options": "-c search_path=" + schema} if schema else {}
        # No connection is kept open while idle, so a server that sleeps can sleep.
        self.pool = ConnectionPool(
            url, min_size=0, max_size=10, max_idle=120, timeout=20, open=True, check=self._check,
            configure=self._configure,
            kwargs={"autocommit": True, "row_factory": _rows, "cursor_factory": psycopg.ClientCursor,
                    "connect_timeout": 15, **options})

    @staticmethod
    def _configure(raw):
        raw.adapters.register_loader("numeric", _Number)
        raw.execute("SET lock_timeout = '5s'")

    @staticmethod
    def _check(raw):
        if time.monotonic() - getattr(raw, "glassbox_used", 0) > RECHECK_AFTER:
            ConnectionPool.check_connection(raw)

    def catalog(self, raw):
        if self._catalog is None:
            tables = {}
            for table, column, kind, required, default, identity in raw.execute(
                    """SELECT table_name, column_name, data_type, is_nullable = 'NO', column_default,
                              is_identity = 'YES'
                       FROM information_schema.columns WHERE table_schema = current_schema()
                       ORDER BY table_name, ordinal_position""").fetchall():
                tables.setdefault(table, []).append((column, kind, required, default, identity))
            keys = {}
            for table, column in raw.execute(
                    """SELECT t.relname, a.attname FROM pg_index i
                       JOIN pg_class t ON t.oid = i.indrelid
                       JOIN pg_namespace n ON n.oid = t.relnamespace AND n.nspname = current_schema()
                       JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(i.indkey)
                       WHERE i.indisprimary""").fetchall():
                keys.setdefault(table, []).append(column)
            self._catalog = tables, keys
        return self._catalog

    def forget_catalog(self):
        self._catalog = None


_databases = {}
_databases_lock = threading.Lock()


def _database(url, schema):
    with _databases_lock:
        if (url, schema) not in _databases:
            _databases[url, schema] = _Database(url, schema)
        return _databases[url, schema]


def connect(url, schema=None):
    return Connection(_database(url, schema))


class Cursor:
    def __init__(self, connection):
        self._connection = connection
        self._found = []
        self._next = 0
        self.rowcount = -1
        self.lastrowid = None

    def execute(self, sql, params=()):
        self._found, self._next, self.rowcount = [], 0, -1
        self._connection._run(self, sql, tuple(_value(p) for p in params))
        return self

    def executemany(self, sql, many):
        total = 0
        for params in many:
            total += max(self.execute(sql, params).rowcount, 0)
        self.rowcount = total
        return self

    def fetchone(self):
        if self._next >= len(self._found):
            return None
        self._next += 1
        return self._found[self._next - 1]

    def fetchall(self):
        rest = self._found[self._next:]
        self._next = len(self._found)
        return rest

    def __iter__(self):
        return iter(self.fetchone, None)

    def close(self):
        self._found = []


class Connection:
    """The part of sqlite3.Connection that GlassBox uses."""

    row_factory = sqlite3.Row  # rows always allow both kinds of access

    def __init__(self, database):
        self._database = database
        self._raw = None
        try:
            self._raw = database.pool.getconn()
        except (PoolTimeout, psycopg.Error) as error:
            raise sqlite3.OperationalError("The database could not be reached.") from error

    @property
    def in_transaction(self):
        return self._open().info.transaction_status != psycopg.pq.TransactionStatus.IDLE

    def _open(self):
        if self._raw is None:
            raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
        return self._raw

    def cursor(self):
        return Cursor(self)

    def execute(self, sql, params=()):
        return self.cursor().execute(sql, params)

    def executemany(self, sql, many):
        return self.cursor().executemany(sql, many)

    def _begin(self):
        # Released by commit or rollback. Taken before the first write, as in SQLite.
        self._raw.execute("BEGIN; SELECT pg_advisory_xact_lock(%d, hashtext(current_schema()))" % WRITER_LOCK)

    def _run(self, cursor, sql, params):
        raw = self._open()
        plain = sql.strip().rstrip(";")
        verb = plain.split(None, 1)[0].upper()
        try:
            if plain.upper() in ("BEGIN", "BEGIN IMMEDIATE"):
                self._begin()
                return
            if verb == "PRAGMA":
                cursor._found = self._pragma(plain)
                return
            if verb == "CREATE" and re.match(r"CREATE\s+\w+\s+IF NOT EXISTS\b", plain, re.I):
                return  # apply_schema created everything at start
            identity = None
            if verb == "INSERT":
                plain, identity = self._insert(plain)
            if verb in _WRITES and not self.in_transaction:
                self._begin()
            done = raw.execute(translate(plain, bool(params)), params or None)
            cursor.rowcount = done.rowcount if verb in _WRITES else -1
            rows = done.fetchall() if done.description else []
            if identity:
                cursor.lastrowid = rows[0][0] if rows else None
            else:
                cursor._found = rows
        except psycopg.Error as error:
            raise _sqlite_error(error) from error
        finally:
            raw.glassbox_used = time.monotonic()

    def _insert(self, sql):
        """Finish INSERT OR IGNORE / OR REPLACE, and ask for the new row's number."""
        choice, table = re.match(r"INSERT\s+(?:OR\s+(\w+)\s+)?INTO\s+(\w+)", sql, re.I).groups()
        tables, keys = self._database.catalog(self._raw)
        if choice:
            sql = re.sub(r"^INSERT\s+OR\s+\w+", "INSERT", sql, flags=re.I)
            if choice.upper() == "IGNORE":
                sql += " ON CONFLICT DO NOTHING"
            elif choice.upper() == "REPLACE":
                # As in SQLite, columns that were not given go back to their default.
                sql += " ON CONFLICT (%s) DO UPDATE SET %s" % (
                    ", ".join(keys[table]),
                    ", ".join("%s = excluded.%s" % (c[0], c[0]) for c in tables[table]))
            else:
                raise sqlite3.OperationalError("INSERT OR %s is not supported on Postgres" % choice)
        identity = next((c[0] for c in tables.get(table, ()) if c[4]), None)
        if identity and not re.search(r"\bRETURNING\b", sql, re.I):
            return "%s RETURNING %s" % (sql, identity), identity
        return sql, None

    def _pragma(self, sql):
        table = re.match(r"PRAGMA table_info\((\w+)\)$", sql, re.I)
        if table:
            tables, keys = self._database.catalog(self._raw)
            kind = _row_type(["cid", "name", "type", "notnull", "dflt_value", "pk"])
            return [kind((i, c[0], c[1], int(c[2]), c[3] and re.sub(r"::[\w ]+$", "", c[3]), int(c[0] in keys.get(table.group(1), ()))))
                    for i, c in enumerate(tables.get(table.group(1), ()))]
        if re.match(r"PRAGMA foreign_keys\b", sql, re.I):
            return [_row_type(["foreign_keys"])((1,))]  # always enforced
        if re.match(r"PRAGMA foreign_key_check\b", sql, re.I):
            return []  # so there is never anything to find
        raise sqlite3.OperationalError("%s has no equivalent on Postgres" % sql)

    def commit(self):
        raw = self._open()
        status = raw.info.transaction_status
        if status == psycopg.pq.TransactionStatus.INERROR:
            # Postgres would quietly undo the work and report success.
            raw.execute("ROLLBACK")
            raise sqlite3.OperationalError("An earlier statement failed, so nothing was saved.")
        if status != psycopg.pq.TransactionStatus.IDLE:
            try:
                raw.execute("COMMIT")
            except psycopg.Error as error:
                raise _sqlite_error(error) from error

    def rollback(self):
        if self.in_transaction:
            self._raw.execute("ROLLBACK")

    def close(self):
        """Undo anything not committed and hand the connection back."""
        raw, self._raw = self._raw, None
        if raw is None:
            return
        try:
            if not raw.closed and raw.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                raw.execute("ROLLBACK")
        except psycopg.Error:
            raw.close()
        self._database.pool.putconn(raw)

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        self.rollback() if kind else self.commit()

    def __del__(self):
        # A request that failed before closing must not use up the pool.
        try:
            self.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------

_NOCASE = "glassbox_nocase"
_SETUP = """
CREATE COLLATION IF NOT EXISTS %s (provider = icu, locale = 'und-u-ks-level2', deterministic = false);
CREATE OR REPLACE FUNCTION glassbox_refuse() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION '%%', TG_ARGV[0] USING ERRCODE = 'integrity_constraint_violation'; END $$
""" % _NOCASE


def _type(part):
    part = re.sub(r"\bINTEGER PRIMARY KEY AUTOINCREMENT\b",
                  "BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY", part)
    part = re.sub(r"\bINTEGER\b", "BIGINT", part)
    part = re.sub(r"\bREAL\b", "DOUBLE PRECISION", part)
    part = re.sub(r"\bTEXT NOT NULL UNIQUE COLLATE NOCASE\b", "TEXT@ NOT NULL UNIQUE", part)
    # Dates are stored as text in both, in the same format. "C" sorts text as SQLite does.
    part = re.sub(r"\b(TEXT|TIMESTAMP)\b(?!@)", 'TEXT COLLATE "C"', part)
    part = part.replace("TEXT@", "TEXT COLLATE " + _NOCASE)
    return re.sub(r"\bCURRENT_TIMESTAMP\b", lambda m: "(%s)" % _NOW, part)


def table_sql(sql):
    """A SQLite CREATE TABLE or CREATE INDEX statement for Postgres."""
    sql = re.sub(r"--[^\n]*", "", sql)
    sql = re.sub(r"^CREATE (TABLE|INDEX) (?:IF NOT EXISTS )?", r"CREATE \1 IF NOT EXISTS ", sql.strip())
    sql = _outside_quotes(sql, _type)
    if re.search(r"\b(NOCASE|AUTOINCREMENT|WITHOUT ROWID)\b", sql):
        raise ValueError("Cannot translate this table for Postgres: " + sql)
    return sql


def trigger_sql(sql):
    """GlassBox's triggers only refuse a change, so that is all this understands."""
    found = re.match(r"CREATE TRIGGER (\w+)\s+BEFORE (UPDATE|DELETE) ON (\w+)\s+"
                     r"BEGIN SELECT RAISE\(ABORT, ('[^']*')\); END$", sql.strip())
    if not found:
        raise ValueError("Cannot translate this trigger for Postgres: " + sql)
    name, verb, table, message = found.groups()
    make = "CREATE OR REPLACE TRIGGER %s BEFORE %s ON %s FOR EACH %s EXECUTE FUNCTION glassbox_refuse(%s)"
    statements = [make % (name, verb, table, "ROW", message)]
    if verb == "DELETE":  # emptying a whole table does not count as deleting rows
        statements.append(make % (name + "_all", "TRUNCATE", table, "STATEMENT", message))
    return statements


def _parents_first(template, tables):
    ordered, waiting = [], dict(tables)
    while waiting:
        ready = [t for t in waiting if not any(
            r[2] in waiting and r[2] != t for r in template.execute("PRAGMA foreign_key_list(%s)" % t))]
        if not ready:
            raise ValueError("These tables refer to each other in a circle: " + ", ".join(waiting))
        ordered += [(t, waiting.pop(t)) for t in ready]
    return ordered


def apply_schema(url, template, schema=None):
    """Create what is missing, copied from an empty SQLite database. Safe on every start.

    Existing rows are never touched. Tables and columns added to GlassBox later are
    added here too; changing the type or key of an existing column is not handled.
    """
    objects = template.execute(
        "SELECT type, name, sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'").fetchall()
    tables = {o["name"]: o["sql"] for o in objects if o["type"] == "table"}
    ordered = _parents_first(template, tables)
    database = _database(url, schema)
    try:
        with database.pool.connection() as raw:
            # Two servers can start at once during a deploy.
            raw.execute("BEGIN; SET LOCAL lock_timeout = '60s'; "
                        "SELECT pg_advisory_xact_lock(%d, hashtext(current_schema()))" % WRITER_LOCK)
            raw.execute(";\n".join([_SETUP] + [table_sql(sql) for _, sql in ordered]))
            database.forget_catalog()
            existing = {t: {c[0] for c in columns} for t, columns in database.catalog(raw)[0].items()}
            later = []
            for name, _sql in ordered:
                for column in template.execute("PRAGMA table_info(%s)" % name).fetchall():
                    if column["name"] not in existing[name]:
                        later.append(_outside_quotes("ALTER TABLE %s ADD COLUMN %s %s%s%s" % (
                            name, column["name"], column["type"],
                            " NOT NULL" if column["notnull"] else "",
                            " DEFAULT " + column["dflt_value"] if column["dflt_value"] is not None else ""), _type))
            for o in objects:
                if o["type"] == "index":
                    later.append(table_sql(o["sql"]))
                elif o["type"] == "trigger":
                    later += trigger_sql(o["sql"])
            raw.execute(";\n".join(later))
            for name, _sql in ordered:  # the rows every new database starts with
                for row in template.execute("SELECT * FROM %s" % name).fetchall():
                    raw.execute("INSERT INTO %s (%s) VALUES (%s) ON CONFLICT DO NOTHING" % (
                        name, ", ".join(row.keys()), ", ".join(["%s"] * len(row))), tuple(row))
            raw.execute("COMMIT")
            database.forget_catalog()
    except (PoolTimeout, psycopg.Error) as error:
        raise _sqlite_error(error) from error
