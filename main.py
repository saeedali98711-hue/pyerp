"""PyERP - Odoo-like ERP built with Python.

Usage:
    py main.py                # run on http://127.0.0.1:8069 (SQLite)
    py main.py --port 9000
    py main.py --db mydb.sqlite

PostgreSQL:
    py main.py --backend postgres --pg-host 127.0.0.1 --pg-dbname pyerp \
        --pg-user postgres --pg-password secret
    py main.py --db postgres://postgres:secret@127.0.0.1:5432/pyerp
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import erp
import erp.db as db
from erp import loader
from erp import server

DEFAULT_DB = os.environ.get("DATABASE_URL") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "pyerp.sqlite")


def main(argv=None):
    parser = argparse.ArgumentParser(description="PyERP server")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8069")))
    parser.add_argument("--db", default=DEFAULT_DB,
                        help="SQLite path, or postgres:// URL")
    parser.add_argument("--backend", choices=["sqlite", "postgres"],
                        help="Force a backend (overrides --db detection)")
    parser.add_argument("--pg-host", default="127.0.0.1")
    parser.add_argument("--pg-port", type=int, default=5432)
    parser.add_argument("--pg-dbname", default="pyerp")
    parser.add_argument("--pg-user", default="postgres")
    parser.add_argument("--pg-password", default="")
    parser.add_argument("--server", choices=["auto", "http", "waitress"],
                        default="auto",
                        help="auto = waitress if installed, else stdlib http")
    parser.add_argument("--threads", type=int, default=16,
                        help="worker threads for the waitress server")
    parser.add_argument("--backup-every", type=int, default=0,
                        help="hours between automatic backups (0 = off)")
    parser.add_argument("--backup-dir", default="backups")
    parser.add_argument("--tls-cert", default=None, help="PEM cert for HTTPS")
    parser.add_argument("--tls-key", default=None, help="PEM key for HTTPS")
    args = parser.parse_args(argv)

    if args.backend == "postgres":
        target = {"backend": "postgres", "host": args.pg_host,
                  "port": args.pg_port, "dbname": args.pg_dbname,
                  "user": args.pg_user, "password": args.pg_password}
    elif args.backend == "sqlite":
        target = args.db
    else:
        target = args.db

    db.init_db(target)
    order = loader.load_modules()
    loader.create_all_tables()
    print(f" * PyERP v{erp.__version__}")
    print(f" * Loaded modules: {', '.join(order)}")
    print(f" * Database: {db.backend()} ({target if isinstance(target, str) else args.pg_dbname})")

    if args.backup_every > 0:
        from erp import backup
        backup.start_scheduler(args.backup_every, args.backup_dir)
        print(f" * Auto-backup every {args.backup_every}h -> {args.backup_dir}")

    use = args.server
    if use == "auto":
        try:
            import waitress  # noqa: F401
            use = "waitress"
        except Exception:
            use = "http"
    if use == "waitress" and not (args.tls_cert and args.tls_key):
        from erp import wsgi
        wsgi.serve(args.host, args.port, threads=args.threads)
    else:
        server.serve(args.host, args.port,
                     tls_cert=args.tls_cert, tls_key=args.tls_key)


if __name__ == "__main__":
    main()