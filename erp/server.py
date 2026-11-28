"""HTTP server: serves the SPA and the JSON-RPC API."""
import os
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from . import db
from . import api

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")

_content_types = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "PyERP"
    sys_version = ""

    def log_message(self, fmt, *args):
        print("[http] " + (fmt % args))

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        # security headers
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-XSS-Protection", "1; mode=block")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        db.close_connection()
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            return self._serve_file("index.html")
        if path.startswith("/static/"):
            return self._serve_file(path[len("/static/"):])
        if path == "/api/ping":
            return self._send(200, api.dumps({"status": "ok"}))
        if path.startswith("/print/"):
            return self._serve_print(path[len("/print/"):])
        return self._send(404, api.dumps({"error": "not found"}))

    def do_POST(self):
        db.close_connection()
        path = self.path.split("?")[0]
        length = int(self.headers.get("Content-Length", 0))
        if length > 8 * 1024 * 1024:
            return self._send(413, api.dumps({"error": "request too large"}))
        raw = self.rfile.read(length) if length else b"{}"
        if path in ("/api/rpc", "/jsonrpc", "/api"):
            try:
                resp = api.dispatch(raw)
                return self._send(200, resp)
            except Exception as e:
                return self._send(500, api.dumps({"error": str(e)}))
        return self._send(404, api.dumps({"error": "not found"}))

    def _serve_file(self, rel):
        rel = rel.replace("\\", "/").lstrip("/")
        full = os.path.normpath(os.path.join(WEB_DIR, rel))
        if not full.startswith(WEB_DIR) or not os.path.isfile(full):
            return self._send(404, "not found", "text/plain")
        ext = os.path.splitext(full)[1].lower()
        ctype = _content_types.get(ext, "application/octet-stream")
        with open(full, "rb") as fh:
            data = fh.read()
        return self._send(200, data, ctype)

    def _serve_print(self, rest):
        from . import printing
        parts = rest.split("/")
        if len(parts) != 2:
            return self._send(404, "not found", "text/plain")
        model, oid = parts
        try:
            html_page = printing.render(model, int(oid))
            return self._send(200, html_page, "text/html; charset=utf-8")
        except Exception as e:
            return self._send(500, f"<h3>خطأ في الطباعة: {e}</h3>",
                              "text/html; charset=utf-8")


def serve(host="127.0.0.1", port=8069, tls_cert=None, tls_key=None):
    httpd = ThreadingHTTPServer((host, port), Handler)
    if tls_cert and tls_key:
        import ssl
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(certfile=tls_cert, keyfile=tls_key)
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
        scheme = "https"
    else:
        scheme = "http"
    print(f" * PyERP running on {scheme}://{host}:{port}")
    print(" * Press Ctrl+C to stop")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n * Shutting down")
    finally:
        httpd.server_close()