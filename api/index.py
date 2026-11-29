"""Vercel serverless entry point for PyERP.

Set DATABASE_URL in the Vercel project settings (Supabase PostgreSQL).
Initialisation is lazy and failure-tolerant: the UI still loads even if the
database is temporarily unreachable, and it retries on the next request.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from erp import db, loader  # noqa: E402
from erp import wsgi as _wsgi  # noqa: E402
from erp.wsgi import application  # noqa: E402
from erp import api as _api  # noqa: E402

DATABASE_URL = os.environ.get("DATABASE_URL") or os.environ.get(
    "POSTGRES_URL", "sqlite:///pyerp.sqlite")
if DATABASE_URL.startswith("sqlite:///"):
    DATABASE_URL = DATABASE_URL[len("sqlite:///"):]

_STATE = {"ready": False, "error": None}


def _init():
    if _STATE["ready"]:
        return True
    try:
        db.init_db(DATABASE_URL)
        loader.load_modules()
        try:
            row = db.query_one("SELECT 1 FROM pyerp_meta WHERE key = ?",
                               ("init",))
            ready = bool(row)
        except Exception:
            ready = False
        if not ready:
            loader.create_all_tables()
            try:
                db.execute("CREATE TABLE IF NOT EXISTS pyerp_meta "
                           "(key VARCHAR PRIMARY KEY, value TEXT)")
                db.execute("INSERT INTO pyerp_meta (key, value) VALUES (?, ?)",
                           ("init", "1"))
            except Exception:
                pass
        _api._sessions_ready()
        _STATE["ready"] = True
        _STATE["error"] = None
        return True
    except Exception as e:
        _STATE["error"] = str(e)
        return False


_wsgi._boot = _init
_init()
app = application