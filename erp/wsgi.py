"""Production WSGI application (served by waitress).

Reuses the same routing/API as the stdlib server but runs on a real
production server with a thread pool, suitable for concurrent load.
"""
import os
import json
import platform

from . import db
from . import api
from . import loader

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
    ("Cache-Control", "no-cache, no-store, must-revalidate, max-age=0"),
    ("Pragma", "no-cache"),
    ("Expires", "0"),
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
    return _respond(start_response, 200, data, ctype)


def _serve_print(start_response, rest, query=""):
    from urllib.parse import parse_qs
    from . import printing
    parts = rest.split("/")
    if len(parts) != 2:
        return _respond(start_response, 404, "not found", "text/plain")
    model, oid = parts
    try:
        oid_i = int(oid)
    except ValueError:
        return _respond(start_response, 400, "invalid id", "text/plain")
    _token = (parse_qs(query or "").get("token") or [""])[0]
    _session = api._session_user(_token) if _token else None
    if _session is None:
        return _respond(start_response, 401, "Authentication required", "text/plain")
    if oid_i not in api._restrict_ids(model, [oid_i], _session):
        return _respond(start_response, 403, "لا تملك صلاحية على هذا السجل", "text/plain")
    try:
        html_page = printing.render(model, oid_i)
        return _respond(start_response, 200, html_page, "text/html; charset=utf-8")
    except Exception as e:
        return _respond(start_response, 500,
                        f"<h3>خطأ في الطباعة: {e}</h3>", "text/html; charset=utf-8")


def _serve_pdf(start_response, query):
    from urllib.parse import parse_qs
    from . import pdf
    from . import printing
    from .orm import registry
    q = parse_qs(query or "")
    model = (q.get("model") or [""])[0]
    try:
        oid = int((q.get("id") or ["0"])[0])
    except ValueError:
        oid = 0
    _token = (q.get("token") or [""])[0]
    _session = api._session_user(_token) if _token else None
    if _session is None:
        return _respond(start_response, 401, api.dumps({"error": "Authentication required"}))
    if oid not in api._restrict_ids(model, [oid], _session):
        return _respond(start_response, 403,
                        api.dumps({"error": "لا تملك صلاحية على هذا السجل"}))
    try:
        values = printing._prepare_context(model, oid)
        values["doc_model"] = model
        values["doc_ids"] = [oid]
        data = pdf.build_report(values)
    except Exception:
        try:
            rec = registry.get(model).read(oid, load=False)[0]
            rows = [[k, str(v)] for k, v in rec.items() if v not in (None, "", False)]
            data = pdf.build(model, [("السجل", rows)])
        except Exception as e:
            return _respond(start_response, 500, api.dumps({"error": str(e)}))
    return _respond(start_response, 200, data, "application/pdf")


def _serve_api_v1(start_response, rest, query):
    from urllib.parse import parse_qs
    qs = parse_qs(query or "")
    token = (qs.get("token") or [""])[0]
    model = rest.strip("/")
    if not token or not model:
        return _respond(start_response, 401, api.dumps({"error": "token required"}))
    try:
        user = api._session_user(token)
        limit = int((qs.get("limit") or ["50"])[0])
        offset = int((qs.get("offset") or ["0"])[0])
        ids = api.call_kw(model, "search", [[]],
                          {"limit": limit, "offset": offset}, user)
        rows = api.call_kw(model, "read", [ids], {}, user) if ids else []
        return _respond(start_response, 200,
                        api.dumps({"model": model, "count": len(rows), "rows": rows}))
    except Exception as e:
        return _respond(start_response, 400, api.dumps({"error": str(e)}))


def application(environ, start_response):
    db.close_connection()
    method = environ.get("REQUEST_METHOD", "GET").upper()
    path = environ.get("PATH_INFO", "/")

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
            return _respond(start_response, 200, api.dumps({"status": "ok"}))
        if path == "/api/version":
            return _respond(start_response, 200, api.dumps(
                {"version": "14.0", "python": platform.python_version(), "modules": len(loader.installed_modules())}))
        if path == "/pdf" or path.startswith("/pdf/"):
            return _serve_pdf(start_response, environ.get("QUERY_STRING", ""))
        if path.startswith("/print/"):
            return _serve_print(start_response, path[len("/print/"):],
                                environ.get("QUERY_STRING", ""))
        if path.startswith("/api/v1/"):
            return _serve_api_v1(start_response, path[len("/api/v1/"):],
                                 environ.get("QUERY_STRING", ""))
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









