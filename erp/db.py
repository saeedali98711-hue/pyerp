# PATCHED-v2
"""Multi-dialect database layer (SQLite + PostgreSQL).

Same public API as the original SQLite-only layer:
    init_db(target), get_connection(), close_connection(),
    execute(query, params) -> cursor(.lastrowid),
    query_all(query, params) -> list[dict-like rows],
    query_one(query, params) -> dict-like row | None,
    commit(), rollback()

Backend selection:
    init_db("path/to/file.sqlite")            -> SQLite (default)
    init_db({"backend": "postgres", ...})     -> PostgreSQL
    init_db("postgres://user:pass@host/db")   -> PostgreSQL via URL

The layer transparently translates the portable SQL used by the ORM
(`?` placeholders, `PRAGMA table_info`, `AUTOINCREMENT` PKs) to the
active backend so the rest of the code stays unchanged.
"""
import threading
import os

_local = threading.local()
_backend = None          # "sqlite" | "postgres"
_db_path = None          # sqlite file path
_pg_cfg = None           # dict for psycopg2.connect
_pg = None               # psycopg2 module (lazy import)


def _looks_like_pg(target):
    if isinstance(target, dict):
        return target.get("backend") == "postgres"
    if isinstance(target, str):
        return target.startswith("postgres://") or target.startswith("postgresql://")
    return False


def init_db(target):
    """Initialise the database layer from a path (SQLite) or config (PostgreSQL)."""
    global _backend, _db_path, _pg_cfg
    if _looks_like_pg(target):
        _backend = "postgres"
        _pg_cfg = _parse_pg(target)
        _db_path = None
    else:
        _backend = "sqlite"
        _db_path = target
        _pg_cfg = None
        parent = os.path.dirname(os.path.abspath(target))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)


def _parse_pg(target):
    if isinstance(target, dict):
        cfg = dict(target)
        cfg.pop("backend", None)
        return cfg
    # URL form: let psycopg2 parse the connection string itself
    return target


def backend():
    return _backend


def is_postgres():
    return _backend == "postgres"


def pk_column_sql():
    """Primary-key column definition for CREATE TABLE."""
    if _backend == "postgres":
        return "id SERIAL PRIMARY KEY"
    return "id INTEGER PRIMARY KEY AUTOINCREMENT"


def _translate(sql):
    """Translate portable SQL to the active dialect."""
    if _backend == "postgres":
        return sql.replace("?", "%s")
    return sql


def get_connection():
    conn = getattr(_local, "conn", None)
    if conn is not None:
        return conn
    if _backend is None:
        raise RuntimeError("Database not initialized. Call init_db() first.")
    if _backend == "postgres":
        pg = _load_pg()
        dsn = _pg_cfg
        if isinstance(dsn, str):
            if "connect_timeout" not in dsn:
                dsn += ("&" if "?" in dsn else "?") + "connect_timeout=3"
        last = None
        conn = None
        for attempt in range(2):
            try:
                conn = pg.connect(dsn) if isinstance(dsn, str) \
                    else pg.connect(**dsn)
                break
            except Exception as e:
                last = e
                if attempt == 0:
                    import time
                    time.sleep(1)
        if conn is None:
            raise last
        from psycopg2.extras import RealDictCursor
        _local.conn = conn
        _local.dict_cursor = RealDictCursor
    else:
        import sqlite3
        conn = sqlite3.connect(_db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        _local.conn = conn
    return conn


def close_connection():
    conn = getattr(_local, "conn", None)
    if conn is not None:
        conn.close()
        _local.conn = None


class _Cursor:
    """Lightweight wrapper exposing `.lastrowid` across backends."""
    def __init__(self, cur, lastrowid=None):
        self._cur = cur
        self.lastrowid = lastrowid

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()


def _is_insert(sql):
    s = sql.lstrip().upper()
    return s.startswith("INSERT")


def execute(query, params=()):
    conn = get_connection()
    sql = _translate(query)
    lastrowid = None
    if _backend == "postgres":
        cur = conn.cursor(cursor_factory=_local.dict_cursor)
        if _is_insert(sql) and "RETURNING" not in sql.upper():
            sql = sql + " RETURNING id"
        cur.execute(sql, params)
        if _is_insert(sql):
            row = cur.fetchone()
            if row:
                lastrowid = row["id"]
        conn.commit()
        return _Cursor(cur, lastrowid)
    cur = conn.execute(sql, params)
    conn.commit()
    return _Cursor(cur, cur.lastrowid)


def query_all(query, params=()):
    conn = get_connection()
    # PRAGMA table_info -> information_schema (PostgreSQL)
    if _backend == "postgres" and "PRAGMA table_info" in query:
        table = query.split('"')[1] if '"' in query else ""
        cur = conn.cursor(cursor_factory=_local.dict_cursor)
        cur.execute(
            "SELECT column_name AS name FROM information_schema.columns "
            "WHERE table_name = %s", (table,))
        return cur.fetchall()
    if _backend == "postgres":
        cur = conn.cursor(cursor_factory=_local.dict_cursor)
        cur.execute(_translate(query), params)
        return cur.fetchall()
    return conn.execute(query, params).fetchall()


def query_one(query, params=()):
    conn = get_connection()
    if _backend == "postgres":
        cur = conn.cursor(cursor_factory=_local.dict_cursor)
        cur.execute(_translate(query), params)
        return cur.fetchone()
    return conn.execute(query, params).fetchone()


def commit():
    get_connection().commit()


def rollback():
    get_connection().rollback()


# lazy psycopg2 handle
def _load_pg():
    global _pg
    if _pg is None:
        import psycopg2
        _pg = psycopg2
    return _pg
