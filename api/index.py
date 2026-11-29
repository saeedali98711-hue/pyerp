"""Vercel serverless entry point for PyERP.

Set DATABASE_URL in the Vercel project settings (Supabase PostgreSQL).
Tables are created automatically on the first request.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from erp import db, loader  # noqa: E402
from erp.wsgi import application  # noqa: E402

DATABASE_URL = os.environ.get("DATABASE_URL") or os.environ.get(
    "POSTGRES_URL", "sqlite:///pyerp.sqlite")
if DATABASE_URL.startswith("sqlite:///"):
    DATABASE_URL = DATABASE_URL[len("sqlite:///"):]

db.init_db(DATABASE_URL)
loader.load_modules()

# Create tables only once: a marker row makes cold starts fast and avoids
# concurrent DDL races between serverless instances.
_ready = False
try:
    _row = db.query_one("SELECT 1 FROM pyerp_meta WHERE key = ?", ("init",))
    _ready = bool(_row)
except Exception:
    _ready = False

if not _ready:
    loader.create_all_tables()
    try:
        db.execute("CREATE TABLE IF NOT EXISTS pyerp_meta "
                   "(key VARCHAR PRIMARY KEY, value TEXT)")
        db.execute("INSERT INTO pyerp_meta (key, value) VALUES (?, ?)",
                   ("init", "1"))
    except Exception:
        pass

app = application

from erp import api as _api  # noqa: E402

_api._sessions_ready()