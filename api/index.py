"""Vercel serverless entry point.

Creates the database schema (and seed data) automatically on the first
request, then hands every request to the WSGI application.
"""
import os

from erp import db, loader
from erp.wsgi import application as _wsgi_app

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


def app(environ, start_response):
    _init()
    return _wsgi_app(environ, start_response)