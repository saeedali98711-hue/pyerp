"""Production WSGI application (served by waitress).

Reuses the same routing/API as the stdlib server but runs on a real
production server with a thread pool, suitable for concurrent load.
"""
import os
import json

from . import db
from . import api

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}

_SECURITY_HEADERS = [
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "SAMEORIGIN"),
    ("Referrer-Policy", "no-referrer"),
    ("X-XSS-Protection", "1; mode=block"),
]


def _respond(start_response, code, body, ctype="application/json; charset=utf-8"):
    if isinstance(body, str):
        body = body.encode("utf-8")
    headers = [("Content-Type", ctype), ("Content-Length", str(len(body)))]
    headers.extend(_SECURITY_HEADERS)
    start_response(f"{code} OK" if code == 200 else f"{code} ERR", headers)
    return [body]


def _serve_file(start_response, rel):
    rel = rel.replace("\\", "/").lstrip("/")
    full = os.path.normpath(os.path.join(WEB_DIR, rel))
    if not full.startswith(WEB_DIR) or not os.path.isfile(full):
        return _respond(start_response, 404, "not found", "text/plain")
    ext = os.path.splitext(full)[1].lower()
    ctype = _CONTENT_TYPES.get(ext, "application/octet-stream")
    with open(full, "rb") as fh:
        data = fh.read()
    start_response("200 OK", [
        ("Content-Type", ctype),
        ("Content-Length", str(len(data))),
        ("Cache-Control", "public, max-age=3600"),
    ] + _SECURITY_HEADERS)
    return [data]


def _serve_print(start_response, rest):
    from . import printing
    parts = rest.split("/")
    if len(parts) != 2:
        return _respond(start_response, 404, "not found", "text/plain")
    model, oid = parts
    try:
        html_page = printing.render(model, int(oid))
        return _respond(start_response, 200, html_page, "text/html; charset=utf-8")
    except Exception as e:
        return _respond(start_response, 500,
                        f"<h3>Ø®Ø·Ø£ ÙÙŠ Ø§Ù„Ø·Ø¨Ø§Ø¹Ø©: {e}</h3>", "text/html; charset=utf-8")


def application(environ, start_response):
    boot = globals().get("_boot")
    path = environ.get("PATH_INFO", "/")
    if boot is not None and (path.startswith("/api") or path.startswith("/print")):
        try:
            boot()
        except Exception:
            pass
    method = environ.get("REQUEST_METHOD", "GET").upper()

    if method == "OPTIONS":
        start_response("204 No Content", [
            ("Access-Control-Allow-Methods", "GET, POST, OPTIONS"),
            ("Access-Control-Allow-Headers", "Content-Type"),
        ])
        return [b""]

    if method == "GET":
        if path in ("/", "/index.html"):
            return _serve_file(start_response, "index.html")
        if path.startswith("/static/"):
            return _serve_file(start_response, path[len("/static/"):])
        if path == "/api/ping":
            return _respond(start_response, 200, api.dumps({"status": "ok", "v": 5}))
        if path.startswith("/print/"):
            return _serve_print(start_response, path[len("/print/"):])
        if path.startswith("/api/"):
            return _respond(start_response, 404, api.dumps({"error": "not found"}))
        return _serve_file(start_response, "index.html")

    if method == "POST":
        if path in ("/api/rpc", "/jsonrpc", "/api"):
            try:
                length = int(environ.get("CONTENT_LENGTH") or 0)
                if length > 8 * 1024 * 1024:
                    return _respond(start_response, 413,
                                    api.dumps({"error": "request too large"}))
                raw = environ["wsgi.input"].read(length) if length else b"{}"
                resp = api.dispatch(raw)
                return _respond(start_response, 200, resp)
            except Exception as e:
                return _respond(start_response, 500, api.dumps({"error": str(e)}))
        return _respond(start_response, 404, api.dumps({"error": "not found"}))

    return _respond(start_response, 405, api.dumps({"error": "method not allowed"}))


def serve(host="127.0.0.1", port=8069, threads=16):
    from waitress import serve as _ws
    print(f" * PyERP (waitress) running on http://{host}:{port} "
          f"[{threads} threads]")
    print(" * Press Ctrl+C to stop")
    _ws(application, host=host, port=port, threads=threads)
