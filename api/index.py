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
loader.create_all_tables()

app = application