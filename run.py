"""PyERP launcher: start the server and open the browser automatically.

Double-click this file (or the desktop shortcut) to run the ERP.
"""
import os
import sys
import threading
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import erp.db as db
from erp import loader
from erp import server

DEFAULT_DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pyerp.sqlite")
HOST = "127.0.0.1"
PORT = 8069


def main():
    db.init_db(DEFAULT_DB)
    order = loader.load_modules()
    loader.create_all_tables()
    print(f" * PyERP loaded {len(order)} modules")
    url = f"http://{HOST}:{PORT}"
    print(f" * Open {url}  (admin / admin)")

    t = threading.Thread(target=server.serve, args=(HOST, PORT), daemon=True)
    t.start()

    try:
        webbrowser.open(url)
    except Exception:
        pass

    try:
        t.join()
    except KeyboardInterrupt:
        print("\n * PyERP stopped")


if __name__ == "__main__":
    main()