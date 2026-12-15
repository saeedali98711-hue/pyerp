"""HTTP server: serves the SPA and the JSON-RPC API."""
import os
import json
import html
import traceback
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
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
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
        if path == "/pdf" or path.startswith("/pdf/"):
            return self._serve_pdf(self.path)
        if path.startswith("/print/"):
            return self._serve_print(path[len("/print/"):])
        if path.startswith("/api/v1/"):
            return self._serve_api_v1(path[len("/api/v1/"):])
        return self._send(404, api.dumps({"error": "not found"}))

    def _serve_pdf(self, rest):
        """Generate PDF report using the official reportlab engine (printing.render HTML).
        Query params: model, id (single), ids (comma-separated multi), report_name (optional).
        """
        from urllib.parse import urlparse, parse_qs
        from . import qweb
        from . import printing
        from .orm import registry
        qs = parse_qs(urlparse(rest).query)
        model = (qs.get("model") or [""])[0]
        report_name = (qs.get("report_name") or [""])[0]
        try:
            oid = int((qs.get("id") or ["0"])[0])
        except ValueError:
            oid = 0
        ids_param = qs.get("ids", [])
        ids = [int(x) for x in ids_param[0].split(",") if x.strip().isdigit()] if ids_param else []
        if not ids and oid:
            ids = [oid]
        if not model or not ids:
            return self._send(400, api.dumps({"error": "model and id required"}), "application/json")
        # Auth required: /pdf must never expose invoices/orders of any branch
        # to unauthenticated callers. Frontend passes ?token=<session token>.
        _token = (qs.get("token") or [""])[0]
        _session = api._session_user(_token) if _token else None
        if _session is None:
            return self._send(401, api.dumps({"error": "Authentication required"}), "application/json")
        ids = api._restrict_ids(model, ids, _session)
        if not ids:
            return self._send(403, api.dumps({"error": "لا تملك صلاحية على هذا السجل"}), "application/json")
        try:
            Report = registry.get("ir.actions.report")
            QWebM = registry.get("ir.qweb")
            Paper = registry.get("report.paperformat")
            # pick report definition
            report = None
            if Report and QWebM:
                dom = [["model", "=", model]]
                if report_name:
                    dom = [["report_name", "=", report_name]]
                rep_ids = Report.search(dom, limit=1) if not report_name else Report.search(dom, limit=1)
                if rep_ids:
                    report = Report.read(rep_ids[0], load=False)[0]
            # prepare context values
            ModelClass = registry.get(model)
            records = ModelClass.read(ids) if ids else []
            doc = records[0] if records else None
            # Resolve line IDs so QWeb templates ($doc.order_line etc.) render complete rows
            for r in records:
                printing._resolve_lines(model, r)
            if doc:
                printing._resolve_lines(model, doc)
                # Resolve partner_id/user_id to full records so QWeb templates can access $doc.partner_id.street etc.
                if doc.get("partner_id"):
                    Partner = registry.get("res.partner")
                    try:
                        doc["partner_id"] = Partner.read([doc["partner_id"]])[0]
                    except Exception:
                        pass
                if doc.get("user_id"):
                    User = registry.get("res.users")
                    try:
                        doc["user_id"] = User.read([doc["user_id"]])[0]
                    except Exception:
                        pass
            company = {}
            C = registry.get("res.company")
            if C:
                c_ids = C.search([], limit=1)
                if c_ids:
                    company = C.read(c_ids[0], load=False)[0]
            values = {
                "doc": doc,
                "docs": records,
                "doc_ids": ids,
                "doc_model": model,
                "company": company,
                "user": {},
                "time": __import__("datetime").datetime,
            }
            def format_amount(val):
                try:
                    return f"{float(val or 0):,.2f}"
                except Exception:
                    return "0.00"
            def format_date(d):
                if not d:
                    return ""
                if isinstance(d, str):
                    return d
                return d.strftime("%Y-%m-%d")
            values.update({"format_amount": format_amount, "format_date": format_date})
            # Official HTML renderer (DB QWeb templates bypassed, see printing.USE_DB_TEMPLATES)
            try:
                html_content = printing.render(model, ids[0])
            except Exception:
                rows_html = ""
                for r in records:
                    rows_html += "<tr>" + "".join(f"<td>{k}</td><td>{v}</td>" for k, v in r.items() if v not in (None, "", False)) + "</tr>"
                html_content = f"""<table border='1' cellpadding='4'><thead><tr><th>الحقل</th><th>القيمة</th></tr></thead><tbody>{rows_html}</tbody></table>"""
            # paperformat
            pf = {}
            if report and Paper and report.get("paperformat_id"):
                pf_ids = [report["paperformat_id"]] if not isinstance(report["paperformat_id"], list) else report["paperformat_id"]
                pf_rec = Paper.read(pf_ids, load=False)[0] if pf_ids else {}
                pf = {
                    "format": pf_rec.get("format", "A4"),
                    "orientation": pf_rec.get("orientation", "Portrait"),
                    "margin_top": pf_rec.get("margin_top", 20),
                    "margin_bottom": pf_rec.get("margin_bottom", 20),
                    "margin_left": pf_rec.get("margin_left", 15),
                    "margin_right": pf_rec.get("margin_right", 15),
                }
            pdf_bytes = qweb.build_pdf_from_html(html_content, pf, values)
            filename = f"{model.replace('.', '_')}_{ids[0]}.pdf"
            preview = (qs.get("preview") or [""])[0] in ("1", "true")
            disposition = "inline" if preview else "attachment"
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Disposition", f'{disposition}; filename="{filename}"')
            self.send_header("Content-Length", str(len(pdf_bytes)))
            self.end_headers()
            self.wfile.write(pdf_bytes)
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            html_error = f"""<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="UTF-8"><title>خطأ في PDF</title><style>body{{font-family:Tahoma,Arial,sans-serif;direction:rtl;padding:24px}}h3{{color:#c00}}.err{{color:#c00;padding:8px;border:1px solid #c00;background:#fdd}}pre{{background:#f4f4f4;padding:8px;overflow:auto;white-space:pre-wrap;word-wrap:break-word}}</style></head><body><h3>خطأ في توليد PDF للنموذج {model} السجل {ids[0] if ids else ''}</h3><div class="err">{html.escape(str(e))}</div><pre>{html.escape(tb)}</pre></body></html>"""
            return self._send(500, html_error, "text/html; charset=utf-8")

    def _serve_api_v1(self, rest):
        from urllib.parse import parse_qs
        qs = parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
        token = (qs.get("token") or [""])[0]
        model = rest.strip("/")
        if not token or not model:
            return self._send(401, api.dumps({"error": "token required"}))
        try:
            user = api._session_user(token)
            limit = int((qs.get("limit") or ["50"])[0])
            offset = int((qs.get("offset") or ["0"])[0])
            ids = api.call_kw(model, "search", [[]],
                              {"limit": limit, "offset": offset}, user)
            rows = api.call_kw(model, "read", [ids], {}, user) if ids else []
            return self._send(200, api.dumps({"model": model, "count": len(rows), "rows": rows}))
        except Exception as e:
            return self._send(400, api.dumps({"error": str(e)}))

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
        from urllib.parse import parse_qs
        from . import printing
        parts = rest.split("/")
        if len(parts) != 2:
            return self._send(404, "not found", "text/plain")
        model, oid = parts
        try:
            oid_i = int(oid)
        except ValueError:
            return self._send(400, "invalid id", "text/plain")
        _token = (parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "").get("token") or [""])[0]
        _session = api._session_user(_token) if _token else None
        if _session is None:
            return self._send(401, "Authentication required", "text/plain")
        if oid_i not in api._restrict_ids(model, [oid_i], _session):
            return self._send(403, "لا تملك صلاحية على هذا السجل", "text/plain")
        try:
            html_page = printing.render(model, oid_i)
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