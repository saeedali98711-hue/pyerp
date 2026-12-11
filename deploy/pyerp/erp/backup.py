"""Backup utilities for PyERP (PostgreSQL or SQLite).

Usage:
    py -m erp.backup --backend postgres --pg-host 127.0.0.1 --pg-port 5433 \
        --pg-dbname pyerp --pg-user postgres --out backups
    py -m erp.backup --sqlite pyerp.sqlite --out backups
"""
import argparse
import datetime
import os
import shutil
import subprocess
import sys


def _stamp():
    return datetime.datetime.now().strftime("%Y%m%d_%H%M%S")


def backup_sqlite(path, outdir):
    os.makedirs(outdir, exist_ok=True)
    dest = os.path.join(outdir, f"pyerp_{_stamp()}.sqlite")
    shutil.copy2(path, dest)
    return dest


def _find_pg_dump(pg_dump=None):
    """Locate pg_dump: explicit arg -> $PGDUMP -> PATH -> bundled pg/ tree."""
    if pg_dump or os.environ.get("PGDUMP"):
        return pg_dump or os.environ["PGDUMP"]
    found = shutil.which("pg_dump")
    if found:
        return found
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cand = os.path.join(root, "pg", "pgsql", "bin", "pg_dump.exe")
    if os.path.exists(cand):
        return cand
    return "pg_dump"


def backup_postgres(cfg, outdir, pg_dump=None):
    os.makedirs(outdir, exist_ok=True)
    dest = os.path.join(outdir, f"pyerp_{_stamp()}.sql")
    pg_dump = _find_pg_dump(pg_dump)
    cmd = [pg_dump, "-h", str(cfg.get("host", "127.0.0.1")),
           "-p", str(cfg.get("port", 5432)),
           "-U", str(cfg.get("user", "postgres")),
           "-F", "p", "-f", dest, str(cfg.get("dbname", "pyerp"))]
    env = dict(os.environ)
    if cfg.get("password"):
        env["PGPASSWORD"] = str(cfg["password"])
    subprocess.run(cmd, check=True, env=env)
    return dest


def run_backup(outdir="backups", pg_dump=None):
    """Back up the active database (uses the live db config)."""
    from . import db
    if db.is_postgres():
        return backup_postgres(dict(db._pg_cfg or {}), outdir, pg_dump)
    return backup_sqlite(db._db_path, outdir)


def start_scheduler(interval_hours=24, outdir="backups", pg_dump=None):
    """Start a daemon thread that runs a backup every interval_hours."""
    import threading
    import time

    def loop():
        while True:
            time.sleep(max(1, interval_hours) * 3600)
            try:
                path = run_backup(outdir, pg_dump)
                print(f" * [backup] {path}")
            except Exception as e:
                print(f" * [backup] failed: {e}")

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


def main(argv=None):
    p = argparse.ArgumentParser(description="PyERP backup")
    p.add_argument("--backend", choices=["sqlite", "postgres"])
    p.add_argument("--sqlite", help="SQLite file path")
    p.add_argument("--pg-host", default="127.0.0.1")
    p.add_argument("--pg-port", type=int, default=5432)
    p.add_argument("--pg-dbname", default="pyerp")
    p.add_argument("--pg-user", default="postgres")
    p.add_argument("--pg-password", default="")
    p.add_argument("--pg-dump", default=None, help="path to pg_dump.exe")
    p.add_argument("--out", default="backups")
    a = p.parse_args(argv)

    if a.backend == "postgres" or (a.backend is None and not a.sqlite):
        cfg = {"host": a.pg_host, "port": a.pg_port, "dbname": a.pg_dbname,
               "user": a.pg_user, "password": a.pg_password}
        out = backup_postgres(cfg, a.out, a.pg_dump)
    else:
        if not a.sqlite or not os.path.isfile(a.sqlite):
            print("SQLite file not found", file=sys.stderr)
            return 2
        out = backup_sqlite(a.sqlite, a.out)
    print(f" * Backup written to: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())