"""JSON-RPC style API dispatch (Odoo-like call_kw).

Exposes generic CRUD + custom methods to the web client.
"""
import base64
import datetime
import hashlib
import hmac
import json
import os
import secrets
import time
from .orm import registry

# Stateless signed tokens: survive serverless cold starts and multiple instances.
_SESSIONS = {}
_SESSION_TTL = 12 * 3600
_SECRET = None
_PUBLIC_METHODS = {"login", "authenticate", "ping", "list_models", "list_modules"}
_FIELDS_CACHE = {}
_START_TIME = time.time()

# brute-force protection: login -> [fail_count, first_fail_ts, locked_until]
_LOGIN_FAILS = {}
_MAX_FAILS = 5
_LOCK_SECONDS = 300


class ApiError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.message = message
        self.code = code


def _json_default(o):
    if isinstance(o, (datetime.date, datetime.datetime)):
        return o.isoformat()
    raise TypeError(f"Not serializable: {type(o)}")


def dumps(obj):
    return json.dumps(obj, default=_json_default)


def _get_model(model):
    cls = registry.get(model)
    if cls is None:
        raise ApiError(f"Unknown model: {model}", 404)
    return cls


def _sessions_ready():
    from . import db
    db.execute("CREATE TABLE IF NOT EXISTS pyerp_session ("
               "token VARCHAR PRIMARY KEY, user_id INTEGER, "
               "login VARCHAR, exp DOUBLE PRECISION)")


def _new_session(user_rec):
    from . import db
    _sessions_ready()
    tok = secrets.token_hex(24)
    db.execute("INSERT INTO pyerp_session (token, user_id, login, exp) "
               "VALUES (?, ?, ?, ?)",
               (tok, user_rec["id"], user_rec.get("login"),
                time.time() + _SESSION_TTL))
    return tok


def _session_user(token):
    if not token:
        return None
    from . import db
    try:
        row = db.query_one(
            "SELECT user_id, login, exp FROM pyerp_session WHERE token = ?",
            (token,))
    except Exception:
        return None
    if not row:
        return None
    exp = float(row[2])
    if exp < time.time():
        try:
            db.execute("DELETE FROM pyerp_session WHERE token = ?", (token,))
        except Exception:
            pass
        return None
    try:
        db.execute("UPDATE pyerp_session SET exp = ? WHERE token = ?",
                   (time.time() + _SESSION_TTL, token))
    except Exception:
        pass
    return {"user_id": row[0], "login": row[1], "exp": exp}


def _audit(session, action, model, ids, data=None):
    try:
        A = registry.get("audit.log")
        if A is None or not session:
            return
        if isinstance(ids, (list, tuple)):
            ids_s = ",".join(str(i) for i in ids)
        else:
            ids_s = str(ids)
        A.create({
            "user_id": session["user_id"],
            "action": action,
            "model": model,
            "res_id": ids_s,
            "data": (json.dumps(data, default=str)[:2000] if data else ""),
            "date": datetime.datetime.now().isoformat(timespec="seconds"),
        })
    except Exception:
        pass


_COMPANY_EXEMPT = {"res.company", "res.users", "res.groups", "res.branch",
                   "res.currency", "res.country", "audit.log", "ir.model",
                   "ir.attachment", "res.partner", "res.partner.category",
                   "product.product", "product.template", "product.category",
                   "product.uom"}


def _session_user_rec(session):
    User = registry.get("res.users")
    if User is None or not session:
        return None
    return User.read([session["user_id"]], load=False)[0]


def _is_admin(session):
    if not session:
        return True
    Group = registry.get("res.groups")
    rec = _session_user_rec(session)
    if not rec or Group is None:
        return True
    for gid in rec.get("groups") or []:
        g = Group.read([gid], load=False)[0]
        if (g.get("menu_access") or "").strip() == "all":
            return True
    return False


def _session_company(session):
    rec = _session_user_rec(session)
    return rec.get("company_id") if rec else None


def _scope_domain(model, domain, session):
    cls = registry.get(model)
    if cls is None or "company_id" not in cls._fields:
        return list(domain or [])
    if model in _COMPANY_EXEMPT or _is_admin(session):
        return list(domain or [])
    comp = _session_company(session)
    if not comp:
        return list(domain or [])
    return list(domain or []) + [("company_id", "=", comp)]


def call_kw(model, method, args, kwargs, session=None):
    """Dispatch a call to a model method (generic or custom)."""
    cls = _get_model(model)
    kwargs = kwargs or {}

    if method == "create":
        vals = dict(args[0])
        if "company_id" in cls._fields and "company_id" not in vals \
                and not _is_admin(session):
            comp = _session_company(session)
            if comp:
                vals["company_id"] = comp
        new_id = cls.create(vals)
        _FIELDS_CACHE.pop(model, None)
        _audit(session, "create", model, new_id, vals)
        return new_id
    if method == "read":
        ids = args[0]
        if not _is_admin(session) and "company_id" in cls._fields:
            allowed = set(cls.search(_scope_domain(model, [], session)))
            ids = [i for i in ids if i in allowed]
        fields = kwargs.get("fields")
        recs = cls.read(ids)
        if fields:
            recs = [{k: v for k, v in r.items() if k in fields or k == "id"}
                    for r in recs]
        for r in recs:
            r.pop("password", None)
        return recs
    if method == "search":
        domain = _scope_domain(model, args[0] if args else [], session)
        return cls.search(domain, limit=kwargs.get("limit"),
                          offset=kwargs.get("offset", 0),
                          order=kwargs.get("order"))
    if method == "search_count":
        domain = _scope_domain(model, args[0] if args else [], session)
        return cls.search_count(domain)
    if method == "write":
        ids = args[0]
        if isinstance(ids, int):
            ids = [ids]
        if not _is_admin(session) and "company_id" in cls._fields:
            allowed = set(cls.search(_scope_domain(model, [], session)))
            ids = [i for i in ids if i in allowed]
        ok = cls.write(ids, args[1])
        _FIELDS_CACHE.pop(model, None)
        _audit(session, "write", model, ids, args[1])
        return ok
    if method == "unlink":
        ids = args[0]
        if isinstance(ids, int):
            ids = [ids]
        if not _is_admin(session) and "company_id" in cls._fields:
            allowed = set(cls.search(_scope_domain(model, [], session)))
            ids = [i for i in ids if i in allowed]
        ok = cls.unlink(ids)
        _audit(session, "unlink", model, ids)
        return ok
    if method == "fields_get":
        cached = _FIELDS_CACHE.get(model)
        if cached is not None:
            return cached
        out = cls.fields_get()
        out.pop("password", None)
        _FIELDS_CACHE[model] = out
        return out
    if method == "display_for":
        return cls.display_for(args[0])
    if method == "name_search":
        term = args[0] if args else ""
        ids = cls.search([("name", "ilike", term)], limit=kwargs.get("limit", 50)) \
            if "name" in cls._fields else cls.search([], limit=kwargs.get("limit", 50))
        return cls.display_for(ids)

    # custom method on the model
    fn = getattr(cls, method, None)
    if fn is None or method.startswith("_"):
        raise ApiError(f"Method {method} not found on {model}", 404)
    return fn(*args, **kwargs)


def dispatch(payload):
    """Handle a JSON-RPC request payload. Returns a JSON string response."""
    try:
        if isinstance(payload, (bytes, bytearray)):
            payload = payload.decode("utf-8")
        req = json.loads(payload) if isinstance(payload, str) else payload
    except Exception as e:
        return _error(None, f"Invalid JSON: {e}", -32700)

    req_id = req.get("id")
    method = req.get("method")
    params = req.get("params", {})

    try:
        # token may arrive at top level or inside kwargs
        token = params.get("token")
        if not token and isinstance(params.get("kwargs"), dict):
            token = params["kwargs"].get("token")
        session = _session_user(token) if token else None

        if method == "login":
            login = params.get("login")
            password = params.get("password")
            user = _do_login(login, password)
            return _ok(req_id, _login_result(user))
        if method == "logout":
            if token:
                try:
                    from . import db
                    db.execute("DELETE FROM pyerp_session WHERE token = ?",
                               (token,))
                except Exception:
                    pass
            return _ok(req_id, {"status": "ok"})
        if method == "authenticate":
            user = _do_login(params.get("login"), params.get("password"))
            return _ok(req_id, _login_result(user))

        if method == "call_kw":
            model = params.get("model")
            m = params.get("method")
            args = params.get("args", [])
            kwargs = params.get("kwargs", {})
            if m not in _PUBLIC_METHODS and session is None:
                raise ApiError("Authentication required", 401)
            if isinstance(kwargs, dict):
                kwargs.pop("token", None)
            result = call_kw(model, m, args, kwargs, session)
        elif method == "list_models":
            result = _list_models()
        elif method == "list_modules":
            from .loader import module_list
            result = module_list()
        elif method == "import_csv":
            if session is None:
                raise ApiError("Authentication required", 401)
            result = _import_csv(params.get("model"), params.get("csv", ""))
            _audit(session, "import", params.get("model"), None)
        elif method == "ping":
            result = {"status": "ok"}
        elif method == "metrics":
            if session is None:
                raise ApiError("Authentication required", 401)
            result = _metrics()
        elif method == "chat_channels":
            if session is None:
                raise ApiError("Authentication required", 401)
            result = _chat_channels(session)
        elif method == "chat_messages":
            if session is None:
                raise ApiError("Authentication required", 401)
            result = _chat_messages(params.get("channel_id"),
                                    params.get("after", 0))
        elif method == "chat_send":
            if session is None:
                raise ApiError("Authentication required", 401)
            result = _chat_send(session, params.get("channel_id"),
                                params.get("body", ""))
        elif method == "my_menu":
            if session is None:
                raise ApiError("Authentication required", 401)
            result = _my_menu(session)
        elif method in ("export_csv", "export_xlsx"):
            if session is None:
                raise ApiError("Authentication required", 401)
            model = params.get("model")
            domain = params.get("domain", [])
            fn = _export_csv if method == "export_csv" else _export_xlsx
            result = fn(model, domain)
            _audit(session, "export", model, None)
        else:
            raise ApiError(f"Unknown method: {method}", -32601)
        return _ok(req_id, result)
    except ApiError as e:
        return _error(req_id, e.message, e.code)
    except Exception as e:
        return _error(req_id, str(e), 500)


def _chat_channels(session):
    Ch = registry.get("chat.channel")
    if Ch is None:
        return []
    ids = Ch.search([["active", "=", True]])
    out = []
    for ch in Ch.read(ids):
        out.append({"id": ch["id"], "name": ch.get("name"),
                    "type": ch.get("channel_type")})
    return out


def _chat_messages(channel_id, after=0):
    M = registry.get("chat.message")
    if M is None or not channel_id:
        return []
    ids = M.search([["channel_id", "=", channel_id], ["id", ">", int(after)]],
                   limit=200, order="id")
    out = []
    disp = registry.get("res.users").display_for(
        [m["user_id"] for m in M.read(ids, load=False) if m.get("user_id")]) \
        if ids else {}
    for m in M.read(ids, load=False):
        out.append({"id": m["id"], "user_id": m.get("user_id"),
                    "user": disp.get(m.get("user_id"), "?"),
                    "body": m.get("body"), "date": m.get("date")})
    return out


def _chat_send(session, channel_id, body):
    M = registry.get("chat.message")
    if M is None or not channel_id or not (body or "").strip():
        return None
    import datetime
    mid = M.create({"channel_id": channel_id, "user_id": session["user_id"],
                    "body": body.strip(),
                    "date": datetime.datetime.now().strftime("%H:%M")})
    _audit(session, "chat", "chat.message", mid)
    return mid


def _my_menu(session):
    User = registry.get("res.users")
    Group = registry.get("res.groups")
    if User is None or Group is None:
        return {"all": True, "apps": []}
    rec = User.read([session["user_id"]], load=False)[0]
    group_ids = rec.get("groups") or []
    if not group_ids:
        return {"all": False, "apps": []}
    apps = set()
    for grow in Group.read(group_ids, load=False):
        access = (grow.get("menu_access") or "").strip()
        if access == "all":
            return {"all": True, "apps": []}
        for token in access.split(","):
            token = token.strip()
            if token:
                apps.add(token)
    return {"all": False, "apps": sorted(apps)}


def _export_columns(cls):
    preferred = ["name", "ref", "code", "login", "state", "date", "date_order",
                 "partner_id", "product_id", "quantity", "amount_total"]
    cols = [c for c in preferred if c in cls._fields]
    for c in cls._fields:
        if len(cols) >= 10:
            break
        if c not in cols and c not in ("password", "datas", "description") \
                and not hasattr(cls._fields[c], "comodel"):
            cols.append(c)
    return cols


def _export_rows(model, domain, limit=10000):
    cls = _get_model(model)
    cols = _export_columns(cls)
    ids = cls.search(domain or [], limit=limit)
    recs = cls.read(ids) if ids else []
    disp = cls.display_for(ids) if ids else {}
    headers = [cls._fields[c].string or c for c in cols]
    rows = []
    for r in recs:
        row = []
        for c in cols:
            v = r.get(c)
            if v is None:
                row.append("")
            elif hasattr(cls._fields[c], "comodel"):
                row.append(r.get(c + "_display") or v)
            else:
                row.append(v)
        rows.append(row)
    return headers, rows


def _export_csv(model, domain):
    import base64
    headers, rows = _export_rows(model, domain)
    import csv as _csv
    import io
    buf = io.StringIO()
    w = _csv.writer(buf)
    w.writerow(headers)
    for row in rows:
        w.writerow(row)
    data = "\ufeff" + buf.getvalue()  # BOM for Excel UTF-8
    return {"filename": f"{model.replace('.', '_')}.csv",
            "content": base64.b64encode(data.encode("utf-8")).decode("ascii")}


def _export_xlsx(model, domain):
    import base64
    import io
    from openpyxl import Workbook
    headers, rows = _export_rows(model, domain)
    wb = Workbook()
    ws = wb.active
    ws.title = model.replace(".", "_")[:31]
    ws.append(headers)
    for row in rows:
        ws.append(row)
    for i, _ in enumerate(headers, start=1):
        ws.column_dimensions[chr(64 + i) if i <= 26 else "A"].width = 18
    buf = io.BytesIO()
    wb.save(buf)
    return {"filename": f"{model.replace('.', '_')}.xlsx",
            "content": base64.b64encode(buf.getvalue()).decode("ascii")}


def _metrics():
    from . import db
    now = time.time()
    _purge_sessions()
    counts = {}
    for name, cls in registry.models.items():
        try:
            counts[name] = cls.search_count([])
        except Exception:
            counts[name] = -1
    return {
        "uptime_seconds": int(now - _START_TIME),
        "backend": db.backend(),
        "active_sessions": _count_sessions(),
        "models": len(registry.models),
        "records": counts,
    }


def _purge_sessions():
    from . import db
    try:
        db.execute("DELETE FROM pyerp_session WHERE exp < ?", (time.time(),))
    except Exception:
        pass


def _count_sessions():
    from . import db
    try:
        r = db.query_one("SELECT COUNT(*) FROM pyerp_session")
        return int(r[0]) if r else 0
    except Exception:
        return 0


def _do_login(login, password):
    if not login or password is None:
        raise ApiError("Ø¨ÙŠØ§Ù†Ø§Øª Ø§Ù„Ø¯Ø®ÙˆÙ„ Ù…Ø·Ù„ÙˆØ¨Ø©", 400)
    now = time.time()
    rec = _LOGIN_FAILS.get(login)
    if rec and rec[2] and rec[2] > now:
        raise ApiError("ØªÙ… Ø­Ø¸Ø± Ø§Ù„Ø¯Ø®ÙˆÙ„ Ù…Ø¤Ù‚ØªØ§Ù‹. Ø­Ø§ÙˆÙ„ Ø¨Ø¹Ø¯ 5 Ø¯Ù‚Ø§Ø¦Ù‚", 429)
    User = registry.get("res.users")
    user = User.authenticate(login, password) if User else None
    if not user:
        if rec is None or now - rec[1] > _LOCK_SECONDS:
            rec = [0, now, 0]
        rec[0] += 1
        if rec[0] >= _MAX_FAILS:
            rec[2] = now + _LOCK_SECONDS
        _LOGIN_FAILS[login] = rec
        raise ApiError("Ø§Ø³Ù… Ø§Ù„Ù…Ø³ØªØ®Ø¯Ù… Ø£Ùˆ ÙƒÙ„Ù…Ø© Ø§Ù„Ù…Ø±ÙˆØ± ØºÙŠØ± ØµØ­ÙŠØ­Ø©", 401)
    _LOGIN_FAILS.pop(login, None)
    return user


def _login_result(user):
    tok = _new_session(user)
    return {"token": tok, "user": {"id": user["id"],
                                   "name": user.get("name"),
                                   "login": user.get("login"),
                                   "company_id": user.get("company_id"),
                                   "branch_id": user.get("branch_id")}}


def _import_csv(model, csv_text):
    """Import rows from CSV text (first line = field names)."""
    import csv as _csv
    import io
    cls = registry.get(model)
    if cls is None:
        raise ApiError(f"Unknown model: {model}", 404)
    reader = _csv.DictReader(io.StringIO(csv_text))
    created = 0
    errors = []
    from . import fields as f
    for i, row in enumerate(reader, start=2):
        vals = {}
        for k, v in row.items():
            if k is None:
                continue
            field = cls._fields.get(k)
            if field is None:
                continue
            if v in (None, ""):
                continue
            if isinstance(field, f.Integer):
                try: vals[k] = int(float(v))
                except Exception: vals[k] = None
            elif isinstance(field, f.Float):
                try: vals[k] = float(v)
                except Exception: vals[k] = None
            elif isinstance(field, f.Boolean):
                vals[k] = v.strip().lower() in ("1", "true", "Ù†Ø¹Ù…", "yes")
            else:
                vals[k] = v
        try:
            cls.create(vals)
            created += 1
        except Exception as e:
            errors.append(f"Ø³Ø·Ø± {i}: {e}")
    return {"created": created, "errors": errors}


def _list_models():
    out = []
    for name, cls in sorted(registry.models.items()):
        out.append({
            "model": name,
            "description": cls._description or name,
            "count": cls.search_count([]),
        })
    return out


def _ok(req_id, result):
    return dumps({"jsonrpc": "2.0", "id": req_id, "result": result})


def _error(req_id, message, code):
    return dumps({"jsonrpc": "2.0", "id": req_id,
                  "error": {"code": code, "message": message}})
