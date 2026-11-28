"""Vercel serverless entry point for PyERP (diagnostic build v3)."""
import os
import sys
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_ready = False


def _database_url():
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    if "sslmode" not in url:
        url += ("&" if "?" in url else "?") + "sslmode=require"
    return url


def _init():
    global _ready
    if _ready:
        return
    from erp import db, loader
    db.init_db(_database_url())
    loader.load_modules()
    loader.create_all_tables()
    _ready = True


def _plain(start_response, code, text):
    body = text.encode("utf-8")
    start_response(f"{code} X", [
        ("Content-Type", "text/plain; charset=utf-8"),
        ("Content-Length", str(len(body))),
    ])
    return [body]


def app(environ, start_response):
    try:
        _init()
        from erp.wsgi import application
        return application(environ, start_response)
    except Exception as e:
        import erp.db as _db
        head = open(_db.__file__, encoding="utf-8").readline().strip()
        detail = "".join(traceback.format_exception_only(type(e), e)).strip()
        return _plain(start_response, 500,
                      f"v3 db={_db.__file__} first={head}\nINIT ERROR: {detail}")


handler = app