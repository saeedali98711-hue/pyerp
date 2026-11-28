"""Vercel serverless entry point."""
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_import_error = None
try:
    from erp import db, loader
    from erp.wsgi import application as _wsgi_app
except Exception:
    _import_error = traceback.format_exc()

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
    if _import_error:
        return _plain(start_response, 500, "IMPORT ERROR:\n" + _import_error)
    try:
        _init()
    except Exception as e:
        detail = "".join(traceback.format_exception_only(type(e), e)).strip()
        return _plain(start_response, 500, "INIT ERROR: " + detail)
    return _wsgi_app(environ, start_response)