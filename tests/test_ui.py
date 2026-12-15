"""UI / HTTP integration tests (in-process WSGI, temp SQLite DB)."""
import io
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import erp.db as db
from erp import loader
from erp.orm import registry
from erp import wsgi


def setUpModule():
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    db.bootstrap_db(path)
    loader.load_modules()
    loader.create_all_tables()


def call(method, path, query="", body=None):
    status = {}

    def start_response(code, headers):
        status["code"] = int(code.split()[0])
        status["headers"] = dict(headers)

    payload = json.dumps(body or {}).encode("utf-8")
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "CONTENT_LENGTH": str(len(payload)),
        "wsgi.input": io.BytesIO(payload),
    }
    out = b"".join(wsgi.application(environ, start_response))
    return status.get("code"), status.get("headers", {}), out


def rpc(model, method, args, kwargs=None):
    code, _, body = call("POST", "/api/rpc", body={
        "jsonrpc": "2.0", "id": 1, "method": "call_kw",
        "params": {"model": model, "method": method,
                   "args": args, "kwargs": kwargs or {}}})
    return code, json.loads(body)


class UITest(unittest.TestCase):
    def test_index_and_assets(self):
        code, headers, body = call("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertIn(b'<div id="app">', body)
        code, _, js = call("GET", "/static/app.js")
        self.assertEqual(code, 200)
        for fn in ("showHome", "openDashboard", "openForm", "doExportPdf"):
            self.assertIn(fn.encode(), js)
        code, _, css = call("GET", "/static/style.css")
        self.assertEqual(code, 200)
        self.assertIn(b"--primary", css)

    def test_login_and_read(self):
        code, res = rpc("", "login", [{"login": "admin", "password": "Admin@12345"}])
        self.assertEqual(code, 200)
        self.assertIn("result", res, res)
        self.assertEqual(res["result"]["user"]["id"], 1)

    def test_pdf_route(self):
        partner = registry.get("res.partner").create({"name": "UI PDF"})
        # /pdf is authenticated: no token -> 401, session token -> PDF.
        code, _, _ = call("GET", "/pdf", "model=res.partner&id=%d" % partner)
        self.assertEqual(code, 401)
        _, res = rpc("", "login", [{"login": "admin", "password": "Admin@12345"}])
        tok = res["result"]["token"]
        code, headers, body = call(
            "GET", "/pdf", "model=res.partner&id=%d&token=%s" % (partner, tok))
        self.assertEqual(code, 200)
        self.assertEqual(headers["Content-Type"], "application/pdf")
        self.assertTrue(body.startswith(b"%PDF"))

    def test_version_and_ping(self):
        code, _, body = call("GET", "/api/ping")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["status"], "ok")
        code, _, body = call("GET", "/api/version")
        self.assertEqual(code, 200)
        self.assertIn("version", json.loads(body))


if __name__ == "__main__":
    unittest.main()