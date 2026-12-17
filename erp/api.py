"""JSON-RPC style API dispatch (Odoo-like call_kw).

Exposes generic CRUD + custom methods to the web client.
"""
import datetime
import json
import secrets
import time
from . import db
from .orm import registry

# token -> {"user_id", "login", "exp"}
_SESSIONS = {}
_SESSION_TTL = 12 * 3600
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


def _new_session(user_rec):
    tok = secrets.token_hex(24)
    _SESSIONS[tok] = {"user_id": user_rec["id"],
                      "login": user_rec.get("login"),
                      "exp": time.time() + _SESSION_TTL}
    return tok


def _session_user(token):
    s = _SESSIONS.get(token)
    if not s:
        return None
    if s["exp"] < time.time():
        _SESSIONS.pop(token, None)
        return None
    s["exp"] = time.time() + _SESSION_TTL
    return s




def _model_rights(session):
    """Return {model: [read, write, create, unlink]} for the session's groups."""
    if not session:
        return {}
    rec = _session_user_rec(session)
    if not rec:
        return {}
    Group = registry.get("res.groups")
    if Group is None:
        return {}
    rights = {}
    for gid in rec.get("groups") or []:
        g = Group.read([gid], load=False)[0]
        raw = (g.get("model_access") or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue
        for model, val in data.items():
            if isinstance(val, dict):
                cur = rights.setdefault(model, [False, False, False, False])
                for i, key in enumerate(("read", "write", "create", "unlink")):
                    cur[i] = cur[i] or bool(val.get(key))
            elif isinstance(val, (list, tuple)):
                cur = rights.setdefault(model, [False, False, False, False])
                for i in range(min(4, len(val))):
                    cur[i] = cur[i] or bool(val[i])
    return rights


_METHOD_INDEX = {"read": 0, "write": 1, "create": 2, "unlink": 3}
_READONLY_CUSTOM_PREFIXES = ("get_", "is_", "check_", "trial_", "profit_",
                             "balance_", "general_", "cash_", "aging",
                             "dashboard", "home", "analytics", "by_",
                             "name_search", "display_for", "fields_get",
                             "search", "read_", "traceability", "totp_now", "totp_verify")


def _can(session, model, method):
    if not session:
        return False
    if _is_admin(session):
        return True
    rights = _model_rights(session)
    entry = rights.get(model)
    if entry is None:
        return False
    idx = _METHOD_INDEX.get(method)
    if idx is not None:
        return entry[idx]
    if method.startswith(_READONLY_CUSTOM_PREFIXES):
        return entry[0]
    return entry[1]


def _audit(session, action, model, ids, data=None):
    try:
        A = registry.get("audit.log")
        if A is None or not session:
            return
        if isinstance(ids, (list, tuple)):
            ids_s = ",".join(str(i) for i in ids)
        else:
            ids_s = str(ids)
        if isinstance(data, dict):
            data = {k: v for k, v in data.items()
                    if k not in ("password", "totp_secret")}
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
        return False
    Group = registry.get("res.groups")
    rec = _session_user_rec(session)
    if not rec or Group is None:
        return False
    for gid in rec.get("groups") or []:
        g = Group.read([gid], load=False)[0]
        if (g.get("menu_access") or "").strip() == "all":
            return True
    return False


def _session_company(session):
    rec = _session_user_rec(session)
    return rec.get("company_id") if rec else None


def _session_branch(session):
    rec = _session_user_rec(session)
    return rec.get("branch_id") if rec else None


_BRANCH_EXEMPT = {"res.users"}

# Line/detail models that carry no branch_id themselves: their visibility
# follows the branch of the parent document (order / picking / move ...).
_PARENT_BRANCH = {
    "sale.order.line": ("sale.order", "order_id"),
    "purchase.order.line": ("purchase.order", "order_id"),
    "pos.order.line": ("pos.order", "order_id"),
    "pos.payment": ("pos.order", "order_id"),
    "account.move.line": ("account.move", "move_id"),
    "account.payment.allocation": ("account.move", "move_id"),
    "account.bank.statement.line": ("account.move", "move_id"),
    "stock.requisition.line": ("stock.requisition", "requisition_id"),
    "stock.inventory.line": ("stock.inventory", "inventory_id"),
}


def _branch_loc_ids(br):
    Wh = registry.get("stock.warehouse")
    Loc = registry.get("stock.location")
    if Wh is None or Loc is None or not br:
        return []
    whs = Wh.search([("branch_id", "=", br)])
    if not whs:
        return []
    return Loc.search([("warehouse_id", "in", whs)])


def _parent_branch_ids(parent_model, br):
    P = registry.get(parent_model)
    if P is None or not br:
        return []
    return P.search([("branch_id", "=", br)])


def _allowed_picking_ids(br):
    Pk = registry.get("stock.picking")
    if Pk is None or not br:
        return set()
    out = set(Pk.search([("branch_id", "=", br)]))
    locs = _branch_loc_ids(br)
    if locs:
        out |= set(Pk.search([("location_dest_id", "in", locs)]))
        out |= set(Pk.search([("location_id", "in", locs)]))
    return out


def _branch_scope_ids(model, br):
    """Ids of `model` records visible to branch `br`, or None if the model
    is global (no branch dimension)."""
    cls = registry.get(model)
    if cls is None or not br or model in _BRANCH_EXEMPT:
        return None
    if "branch_id" in cls._fields:
        return set(cls.search([("branch_id", "=", br)]))
    if model in _PARENT_BRANCH:
        pm, fk = _PARENT_BRANCH[model]
        pids = _parent_branch_ids(pm, br)
        if not pids:
            return set()
        return set(cls.search([(fk, "in", pids)]))
    if model in ("stock.quant", "stock.inventory"):
        locs = _branch_loc_ids(br)
        if not locs:
            return set()
        return set(cls.search([("location_id", "in", locs)]))
    if model == "stock.move":
        pids = _allowed_picking_ids(br)
        out = set(cls.search([("picking_id", "in", list(pids))])) if pids else set()
        locs = _branch_loc_ids(br)
        if locs:
            out |= set(cls.search([("location_dest_id", "in", locs)]))
            out |= set(cls.search([("location_id", "in", locs)]))
        return out
    return None


def _validate_vals_scope(model, vals, br):
    """Reject create/write values that attach a record to another branch."""
    if model in _PARENT_BRANCH:
        pm, fk = _PARENT_BRANCH[model]
        v = (vals or {}).get(fk)
        if v:
            try:
                vi = int(v)
            except (TypeError, ValueError):
                raise ApiError("مرجع السطر غير صالح", 403)
            if vi not in _parent_branch_ids(pm, br):
                raise ApiError("لا يمكن ربط السطر بطلب يخص فرعاً آخر", 403)
    elif model in ("stock.quant", "stock.inventory"):
        v = (vals or {}).get("location_id")
        if v and int(v) not in _branch_loc_ids(br):
            raise ApiError("لا يمكن استخدام مخزن فرع آخر", 403)
    elif model == "stock.move":
        pv = (vals or {}).get("picking_id")
        if pv:
            if int(pv) not in _allowed_picking_ids(br):
                raise ApiError("لا يمكن إضافة حركة لإذن نقل فرع آخر", 403)
        else:
            locs = _branch_loc_ids(br)
            src = (vals or {}).get("location_id")
            dst = (vals or {}).get("location_dest_id")
            if src and dst and int(src) not in locs and int(dst) not in locs:
                raise ApiError("لا يمكن إنشاء حركة مخزون خارج فرعك", 403)


def _assert_branch_record(model, res_id, session):
    if not session or _is_admin(session) or not model or res_id in (None, ""):
        return
    br = _session_branch(session)
    if not br:
        return
    allowed = _branch_scope_ids(model, br)
    if allowed is not None:
        try:
            rid = int(res_id)
        except (TypeError, ValueError):
            raise ApiError("سجل غير صالح", 400)
        if rid not in allowed:
            raise ApiError("لا تملك صلاحية على سجل فرع آخر", 403)


def _scope_domain(model, domain, session):
    cls = registry.get(model)
    if cls is None:
        return list(domain or [])
    out = list(domain or [])
    if "company_id" in cls._fields and model not in _COMPANY_EXEMPT \
            and not _is_admin(session):
        comp = _session_company(session)
        if comp:
            out.append(("company_id", "=", comp))
    if "branch_id" in cls._fields and model not in _BRANCH_EXEMPT \
            and not _is_admin(session):
        br = _session_branch(session)
        if br:
            out.append(("branch_id", "=", br))
    elif model not in _BRANCH_EXEMPT and not _is_admin(session):
        br = _session_branch(session)
        if br:
            if model in _PARENT_BRANCH:
                pm, fk = _PARENT_BRANCH[model]
                out.append((fk, "in", _parent_branch_ids(pm, br)))
            elif model in ("stock.quant", "stock.inventory"):
                out.append(("location_id", "in", _branch_loc_ids(br)))
            elif model == "stock.move":
                out.append(("id", "in", list(_branch_scope_ids(model, br) or set())))
    return out




def _field_rights(session):
    if not session:
        return {}
    rec = _session_user_rec(session)
    Group = registry.get("res.groups")
    if not rec or Group is None:
        return {}
    out = {}
    for gid in rec.get("groups") or []:
        g = Group.read([gid], load=False)[0]
        raw = (g.get("field_access") or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue
        for model, fields in (data or {}).items():
            out.setdefault(model, {}).update(fields or {})
    return out


def _hide_fields(session, model, recs):
    rights = _field_rights(session).get(model)
    if not rights:
        return recs
    for r in recs:
        for fname, mode in rights.items():
            if mode in ("hide", "readonly") and fname in r:
                r.pop(fname, None)
    return recs


def _deny_fields(session, model, vals):
    rights = _field_rights(session).get(model)
    if not rights:
        return vals
    return {k: v for k, v in vals.items()
            if rights.get(k) not in ("hide", "readonly")}


def _rule_domains(session, model):
    Rule = registry.get("record.rule")
    if Rule is None or _is_admin(session):
        return []
    rec = _session_user_rec(session)
    gids = [str(g) for g in (rec.get("groups") or [])] if rec else []
    out = []
    for rid in Rule.search([]):
        r = Rule.read(rid, load=False)[0]
        if r["model"] != model:
            continue
        if not r["global_rule"]:
            allowed = [str(x) for x in (r["groups"] or [])]
            if not any(g in allowed for g in gids):
                continue
        try:
            dom = json.loads(r["domain"] or "[]")
        except Exception:
            dom = []
        out.append(dom)
    return out


def _allowed_ids(model, base_domain, session):
    cls = registry.get(model)
    domains = _rule_domains(session, model)
    if not domains:
        return None
    allowed = set()
    for dom in domains:
        try:
            allowed.update(cls.search(list(base_domain) + list(dom)))
        except Exception:
            pass
    return allowed


def _restrict_ids(model, ids, session):
    """Filter ids by company scope and record rules (read/write/unlink)."""
    cls = registry.get(model)
    if isinstance(ids, int) or (isinstance(ids, str) and ids.lstrip("-").isdigit()):
        ids = [ids]
    out = []
    for _i in (ids or []):
        if isinstance(_i, str) and _i.lstrip("-").isdigit():
            _i = int(_i)
        out.append(_i)
    if not _is_admin(session) and cls is not None \
            and "company_id" in cls._fields and model not in _COMPANY_EXEMPT:
        allowed = set(cls.search(_scope_domain(model, [], session)))
        out = [i for i in out if i in allowed]
    if not _is_admin(session) and cls is not None:
        br = _session_branch(session)
        if br:
            allowed_branch = _branch_scope_ids(model, br)
            if allowed_branch is not None:
                out = [i for i in out if i in allowed_branch]
    allowed = _allowed_ids(model, [], session)
    if allowed is not None:
        out = [i for i in out if i in allowed]
    return out


def call_kw(model, method, args, kwargs, session=None):
    """Dispatch a call to a model method (generic or custom).

    Mutating calls run inside a DB transaction: all-or-nothing.
    """
    if method in ("read", "search", "search_count", "fields_get",
                  "display_for", "name_search"):
        return _call_kw_inner(model, method, args, kwargs, session)
    with db.transaction():
        return _call_kw_inner(model, method, args, kwargs, session)


def _call_kw_inner(model, method, args, kwargs, session=None):
    cls = _get_model(model)
    kwargs = kwargs or {}
    if not _can(session, model, method):
        raise ApiError(f"لا تملك صلاحية {method} على {model}", 403)

    if method == "create":
        vals = _deny_fields(session, model, dict(args[0]))
        if not _is_admin(session):
            if "company_id" in cls._fields and model not in _COMPANY_EXEMPT:
                comp = _session_company(session)
                if comp:
                    vals["company_id"] = comp
            br = _session_branch(session)
            if br:
                # Force the session branch: a branch user must never be able
                # to create records (orders, pickings, invoices...) for
                # another branch by passing branch_id explicitly.
                if "branch_id" in cls._fields and model not in _BRANCH_EXEMPT:
                    vals["branch_id"] = br
                _validate_vals_scope(model, vals, br)
        if "user_id" in cls._fields and not vals.get("user_id") and session:
            vals["user_id"] = session.get("user_id")
        new_id = cls.create(vals)
        _FIELDS_CACHE.pop(model, None)
        _audit(session, "create", model, new_id, vals)
        return new_id
    if method == "read":
        ids = _restrict_ids(model, args[0], session)
        fields = kwargs.get("fields")
        recs = cls.read(ids)
        if fields:
            recs = [{k: v for k, v in r.items() if k in fields or k == "id"}
                    for r in recs]
        for r in recs:
            r.pop("password", None)
            r.pop("totp_secret", None)
        return _hide_fields(session, model, recs)
    if method == "search":
        domain = _scope_domain(model, args[0] if args else [], session)
        allowed = _allowed_ids(model, domain, session)
        if allowed is not None:
            domain = list(domain) + [("id", "in", list(allowed))]
        return cls.search(domain, limit=kwargs.get("limit"),
                          offset=kwargs.get("offset", 0),
                          order=kwargs.get("order"))
    if method == "search_count":
        domain = _scope_domain(model, args[0] if args else [], session)
        allowed = _allowed_ids(model, domain, session)
        if allowed is not None:
            domain = list(domain) + [("id", "in", list(allowed))]
        return cls.search_count(domain)
    if method == "write":
        ids = args[0]
        if isinstance(ids, int):
            ids = [ids]
        ids = _restrict_ids(model, ids, session)
        vals = _deny_fields(session, model, dict(args[1]))
        if not _is_admin(session):
            # A branch user must never move a record to another branch
            # (or out of its company) by writing branch_id/company_id.
            vals.pop("branch_id", None)
            vals.pop("company_id", None)
            _br = _session_branch(session)
            if _br:
                _validate_vals_scope(model, vals, _br)
        ok = cls.write(ids, vals)
        _FIELDS_CACHE.pop(model, None)
        _audit(session, "write", model, ids, vals)
        return ok
    if method == "unlink":
        ids = args[0]
        if isinstance(ids, int):
            ids = [ids]
        ids = _restrict_ids(model, ids, session)
        ok = cls.unlink(ids)
        _audit(session, "unlink", model, ids)
        return ok
    if method == "fields_get":
        cached = _FIELDS_CACHE.get(model)
        if cached is not None:
            return cached
        out = cls.fields_get()
        if not _is_admin(session):
            out.pop("password", None)
            out.pop("totp_secret", None)
        _FIELDS_CACHE[model] = out
        return out
    if method == "display_for":
        return cls.display_for(_restrict_ids(model, args[0], session))
    if method == "name_search":
        term = args[0] if args else ""
        if "name" in cls._fields:
            domain = _scope_domain(model, [("name", "ilike", term)], session)
        else:
            domain = _scope_domain(model, [], session)
        allowed = _allowed_ids(model, domain, session)
        if allowed is not None:
            domain = list(domain) + [("id", "in", list(allowed))]
        ids = cls.search(domain, limit=kwargs.get("limit", 50))
        return cls.display_for(ids)

    # custom method on the model
    def _as_int(v):
        try:
            return int(v)
        except (TypeError, ValueError):
            return -1
    _sess_branch = _session_branch(session) if session else None
    _main_branch = None
    _BranchM = registry.get("res.branch")
    if _BranchM is not None:
        _mb = _BranchM.search([("code", "=", "MAIN")], limit=1)
        if _mb:
            _main_branch = _as_int(_mb[0])
    if _main_branch is not None:
        _is_branch_session = bool(_sess_branch) and _as_int(_sess_branch) != _main_branch
    else:
        _is_branch_session = bool(_sess_branch) and not _is_admin(session)
    if model == "stock.picking" and method == "action_receive_confirm":
        _ok_receive = bool(session) and bool(args) and \
            _as_int(args[0]) in [_as_int(x) for x in _restrict_ids(model, args[:1], session)]
        if _ok_receive and not _is_admin(session):
            _pk = cls.read([_as_int(args[0])], load=False)
            _pk_branch = _pk[0].get("branch_id") if _pk else None
            ptype = _pk[0].get("picking_type") if _pk else None
            _sess_br = _as_int(_sess_branch) if _sess_branch else None
            if ptype == "incoming":
                # استلام خامات أولية من موردين: المخزن الرئيسي (لا فرع) أو فرع MAIN
                _ok_receive = (_sess_br is None or _sess_br == _main_branch) and \
                              (_pk_branch is None or _pk_branch == _main_branch)
            elif ptype == "internal":
                # حلّ فرع الوجهة من مستودع الوجهة إذا لم يُحدّد على الإذن
                if not _pk_branch and _pk and _pk[0].get("location_dest_id"):
                    _locs = registry.get("stock.location").read(
                        _pk[0]["location_dest_id"], load=False)
                    if _locs and _locs[0].get("warehouse_id"):
                        _whs = registry.get("stock.warehouse").read(
                            _locs[0]["warehouse_id"], load=False)
                        _pk_branch = _whs[0].get("branch_id") if _whs else None
                if _pk_branch and _sess_br == _pk_branch:
                    # الفرع يستلم توريداً وارداً إلى فرعه
                    _ok_receive = True
                elif (_sess_br is None or _sess_br == _main_branch):
                    # المخزن الرئيسي يستلم مرتجعاً من فرع (內部 من فرع إلى الرئيسي)
                    _ok_receive = True
                else:
                    _ok_receive = False
        if not _ok_receive:
            raise ApiError("استلام التوريدة للأدمن أو لمستخدم الفرع المستلم نفسه فقط", 403)
    elif _is_branch_session and model == "stock.picking" and \
            method in ("action_done", "action_confirm", "action_reserve", "action_cancel"):
        raise ApiError("الفرع لا يعتمد أذون النقل بنفسه — المخزن الرئيسي يجهّز التوريدة، والفرع يؤكد الاستلام من شاشة المسح فقط", 403)
    elif _is_branch_session and model == "stock.requisition" and \
            method in ("action_fulfill", "action_create_production", "action_create_delivery"):
        raise ApiError("تجهيز وإنتاج توريدات الفروع من المخزن الرئيسي والإنتاج — الفرع يرسل الطلب فقط ثم يستلم الوارد بالمسح", 403)
    # --- generic branch isolation for record actions + report scoping ---
    _REPORT_SCOPED = ("home", "analytics", "by_branch", "dashboard", "aging",
                      "aging_payables", "trial_balance", "profit_loss",
                      "balance_sheet", "general_ledger", "cash_flow")
    if model == "account.report" and method in _REPORT_SCOPED:
        if session and not _is_admin(session) and _sess_branch:
            kwargs = dict(kwargs)
            kwargs["branch_id"] = _sess_branch
    elif session and not _is_admin(session) and _sess_branch and args and \
            (method.startswith("action_") or method in ("recompute", "cash_moves")):
        _allowed = _branch_scope_ids(model, _sess_branch)
        if _allowed is not None:
            _first = args[0]
            _cand = list(_first) if isinstance(_first, (list, tuple)) else [_first]
            for _x in _cand:
                try:
                    _xi = int(_x)
                except (TypeError, ValueError):
                    break
                if _xi not in _allowed:
                    raise ApiError("لا تملك صلاحية تنفيذ عمليات على سجل يخص فرعاً آخر", 403)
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

        if method in ("login", "authenticate"):
            user = _do_login(params.get("login"), params.get("password"), params.get("code"))
            return _ok(req_id, _login_result(user))

        if method == "sessions_list":
            if session is None:
                raise ApiError("Authentication required", 401)
            if not _is_admin(session):
                raise ApiError("Not allowed", 403)
            now = time.time()
            out = []
            for tok, s in list(_SESSIONS.items()):
                exp = s.get("exp", 0)
                out.append({"token": tok[:8] + "\u2026", "user_id": s.get("user_id"),
                            "login": s.get("login"), "exp": exp,
                            "left": int(exp - now)})
            result = out
        elif method == "session_revoke":
            if session is None:
                raise ApiError("Authentication required", 401)
            if not _is_admin(session):
                raise ApiError("Not allowed", 403)
            tok = params.get("token", "")
            _SESSIONS.pop(tok, None)
            result = True
        elif method == "call_kw":
            model = params.get("model")
            m = params.get("method")
            args = params.get("args", [])
            kwargs = params.get("kwargs", {})
            if not model and m in ("login", "authenticate"):
                a0 = args[0] if args and isinstance(args[0], dict) else {}
                user = _do_login(params.get("login") or a0.get("login"),
                                 params.get("password") or a0.get("password"),
                                 params.get("code") or a0.get("code"))
                return _ok(req_id, _login_result(user))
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
            if not _can(session, params.get("model"), "create"):
                raise ApiError("لا تملك صلاحية الاستيراد على هذا النموذج", 403)
            with db.transaction():
                result = _import_csv(params.get("model"), params.get("csv", ""), session)
            _audit(session, "import", params.get("model"), None)
        elif method == "ping":
            result = {"status": "ok"}
        elif method == "metrics":
            if session is None:
                raise ApiError("Authentication required", 401)
            if not _is_admin(session):
                raise ApiError("Not allowed", 403)
            result = _metrics()
        elif method == "read_group":
            if session is None:
                raise ApiError("Authentication required", 401)
            if not _can(session, params.get("model"), "read"):
                raise ApiError("لا تملك صلاحية القراءة على هذا النموذج", 403)
            _domain = _scope_domain(params.get("model"), params.get("domain", []), session)
            _allowed = _allowed_ids(params.get("model"), _domain, session)
            if _allowed is not None:
                _domain = list(_domain) + [("id", "in", list(_allowed))]
            result = _read_group(params.get("model"), _domain,
                                 params.get("groupby"), params.get("aggregate", []))
        elif method == "global_search":
            if session is None:
                raise ApiError("Authentication required", 401)
            result = _global_search(params.get("query", ""), params.get("limit", 5), session)
        elif method == "filters_list":
            if session is None:
                raise ApiError("Authentication required", 401)
            result = _filters_list(params.get("model"), session)
        elif method == "filters_save":
            if session is None:
                raise ApiError("Authentication required", 401)
            result = _filters_save(params.get("model"), params.get("name"),
                                   params.get("domain"), params.get("context"),
                                   params.get("sort"), params.get("is_default"), session)
        elif method == "filters_delete":
            if session is None:
                raise ApiError("Authentication required", 401)
            result = _filters_delete(params.get("filter_id"), session)
        elif method == "chatter_post":
            if session is None:
                raise ApiError("Authentication required", 401)
            _assert_branch_record(params.get("model"), params.get("res_id"), session)
            result = _chatter_post(params.get("model"), params.get("res_id"),
                                   params.get("body"), params.get("message_type"),
                                   params.get("parent_id"), session)
        elif method == "chatter_fetch":
            if session is None:
                raise ApiError("Authentication required", 401)
            _assert_branch_record(params.get("model"), params.get("res_id"), session)
            result = _chatter_fetch(params.get("model"), params.get("res_id"),
                                    params.get("limit", 50))
        elif method == "activity_create":
            if session is None:
                raise ApiError("Authentication required", 401)
            _assert_branch_record(params.get("model"), params.get("res_id"), session)
            result = _activity_create(params.get("model"), params.get("res_id"),
                                      params.get("activity_type"), params.get("summary"),
                                      params.get("note"), params.get("date_deadline"),
                                      params.get("user_id"), session)
        elif method == "activity_fetch":
            if session is None:
                raise ApiError("Authentication required", 401)
            _assert_branch_record(params.get("model"), params.get("res_id"), session)
            result = _activity_fetch(params.get("model"), params.get("res_id"))
        elif method == "activity_done":
            if session is None:
                raise ApiError("Authentication required", 401)
            result = _activity_done(params.get("activity_id"), session)
        elif method == "activity_types":
            if session is None:
                raise ApiError("Authentication required", 401)
            result = _activity_types()
        elif method == "report_render":
            if session is None:
                raise ApiError("Authentication required", 401)
            result = _report_render(params.get("report_name"), params.get("ids", []), session)
        elif method == "report_templates":
            if session is None:
                raise ApiError("Authentication required", 401)
            result = _report_templates(params.get("model"), session)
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
        elif method == "export_pdf":
            if session is None:
                raise ApiError("Authentication required", 401)
            if not _can(session, params.get("model"), "read"):
                raise ApiError("لا تملك صلاحية القراءة على هذا النموذج", 403)
            _domain = _scope_domain(params.get("model"), params.get("domain", []), session)
            _allowed = _allowed_ids(params.get("model"), _domain, session)
            if _allowed is not None:
                _domain = list(_domain) + [("id", "in", list(_allowed))]
            result = _export_pdf(params.get("model"), _domain)
            _audit(session, "export", params.get("model"), None)
        elif method == "consolidated":
            if session is None:
                raise ApiError("Authentication required", 401)
            if not _can(session, params.get("model"), "read"):
                raise ApiError("لا تملك صلاحية القراءة على هذا النموذج", 403)
            _cm = registry.get(params.get("model"))
            _cids = _cm.search(_scope_domain(params.get("model"), [], session)) if _cm else []
            result = registry.get("report.consolidated").compute(
                params.get("model"), params.get("field", "amount_total"), ids=_cids)
        elif method in ("export_csv", "export_xlsx"):
            if session is None:
                raise ApiError("Authentication required", 401)
            if not _can(session, params.get("model"), "read"):
                raise ApiError("لا تملك صلاحية القراءة على هذا النموذج", 403)
            model = params.get("model")
            domain = _scope_domain(model, params.get("domain", []), session)
            _allowed = _allowed_ids(model, domain, session)
            if _allowed is not None:
                domain = list(domain) + [("id", "in", list(_allowed))]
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


def _safe_report_name(expr, record):
    """Evaluate a print_report_name expression without eval().

    Whitelist only: string/number constants, `object` field access
    (object.name, object['name']), '+' and '%' string composition,
    tuples and str(). Anything else returns None (fallback filename).
    """
    import ast

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float)):
            return node.value
        if isinstance(node, ast.Name) and node.id == "object":
            return record
        if isinstance(node, ast.Attribute):
            base = ev(node.value)
            if isinstance(base, dict) and node.attr in base:
                return base[node.attr]
            raise ValueError("field not allowed")
        if isinstance(node, ast.Subscript):
            base = ev(node.value)
            return base[ev(node.slice)]
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
            left, right = ev(node.left), ev(node.right)
            return left + right if isinstance(node.op, ast.Add) else left % right
        if isinstance(node, ast.Tuple):
            return tuple(ev(e) for e in node.elts)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id == "str" and len(node.args) == 1 and not node.keywords:
            return str(ev(node.args[0]))
        raise ValueError("expression not allowed")

    try:
        val = ev(ast.parse(str(expr), mode="eval"))
    except Exception:
        return None
    return str(val) if val is not None else None


def _global_search(query, limit=5, session=None):
    """Global search across all models - returns grouped results."""
    if not query or len(query) < 2:
        return {"models": []}
    query = query.strip()
    out = {"models": []}
    # Models to search (name, description, key fields)
    searchable = [
        ("res.partner", "جهات الاتصال", ["name", "ref", "email", "phone"]),
        ("product.product", "المنتجات", ["name", "default_code", "barcode"]),
        ("sale.order", "أوامر البيع", ["name", "partner_id", "client_order_ref"]),
        ("purchase.order", "أوامر الشراء", ["name", "partner_id", "origin"]),
        ("stock.picking", "أذونات النقل", ["name", "origin", "partner_id"]),
        ("account.move", "الفواتير/القيود", ["name", "ref", "partner_id"]),
        ("mrp.production", "أوامر الإنتاج", ["name", "origin", "product_id"]),
        ("res.users", "المستخدمين", ["name", "login", "email"]),
        ("stock.lot", "الدفعات/التشغيلة", ["name", "ref", "product_id"]),
        ("hr.employee", "الموظفين", ["name", "work_email", "work_phone"]),
    ]
    for model_name, label, fields in searchable:
        cls = registry.get(model_name)
        if not cls:
            continue
        if not _can(session, model_name, "read"):
            continue
        # Build domain: OR on all fields
        domain = []
        for f in fields:
            if f in cls._fields:
                domain = [["|"] + domain + [[f, "ilike", query]]] if domain else [[f, "ilike", query]]
        if not domain:
            continue
        domain = _scope_domain(model_name, domain, session)
        allowed = _allowed_ids(model_name, domain, session)
        if allowed is not None:
            domain = list(domain) + [("id", "in", list(allowed))]
        try:
            ids = cls.search(domain, limit=limit)
            if not ids:
                continue
            recs = cls.read(ids, load=False)
            display = cls.display_for(ids)
            items = []
            for r in recs:
                items.append({
                    "id": r["id"],
                    "display": display.get(r["id"], r.get("name") or f"#{r['id']}"),
                    "url": f"/web#model={model_name}&id={r['id']}",
                })
            out["models"].append({
                "model": model_name,
                "label": label,
                "count": len(items),
                "items": items,
            })
        except Exception:
            continue
    return out


def _filters_list(model, session):
    Filters = registry.get("ir.filters")
    if not Filters:
        return {"filters": []}
    uid = session["user_id"]
    domain = [["model", "=", model], ["user_id", "=", uid]]
    ids = Filters.search(domain, order="is_default desc, name")
    recs = Filters.read(ids, load=False)
    return {"filters": recs}


def _filters_save(model, name, domain, context, sort, is_default, session):
    Filters = registry.get("ir.filters")
    if not Filters:
        raise ApiError("Filters model not available", 500)
    uid = session["user_id"]
    # If setting as default, unset other defaults for this model/user
    if is_default:
        existing = Filters.search([["model", "=", model], ["user_id", "=", uid], ["is_default", "=", True]])
        if existing:
            Filters.write(existing, {"is_default": False})
    vals = {
        "name": name,
        "model": model,
        "domain": domain or "[]",
        "context": context or "{}",
        "sort": sort or "[]",
        "user_id": uid,
        "is_default": is_default or False,
    }
    # Check if filter with same name/model/user exists
    exist = Filters.search([["model", "=", model], ["name", "=", name], ["user_id", "=", uid]])
    if exist:
        Filters.write(exist, vals)
        return {"id": exist[0], "created": False}
    fid = Filters.create(vals)
    return {"id": fid, "created": True}


def _filters_delete(filter_id, session):
    Filters = registry.get("ir.filters")
    if not Filters:
        raise ApiError("Filters model not available", 500)
    uid = session["user_id"]
    # Verify ownership
    rec = Filters.read([filter_id], load=False)
    if not rec or rec[0]["user_id"] != uid:
        raise ApiError("Not found", 404)
    Filters.unlink([filter_id])
    return True


# --- Chatter (mail.message) ---
def _chatter_post(model, res_id, body, message_type, parent_id, session):
    Msg = registry.get("mail.message")
    if not Msg:
        raise ApiError("Chatter not available", 500)
    # Get current user's partner
    User = registry.get("res.users")
    user = User.read([session["user_id"]], load=False)[0]
    author_id = user.get("partner_id")
    vals = {
        "model": model,
        "res_id": int(res_id),
        "body": body or "",
        "message_type": message_type or "comment",
        "author_id": author_id,
        "parent_id": parent_id,
    }
    mid = Msg.create(vals)
    return {"id": mid}


def _chatter_fetch(model, res_id, limit):
    Msg = registry.get("mail.message")
    if not Msg:
        return {"messages": []}
    ids = Msg.search([["model", "=", model], ["res_id", "=", int(res_id)]], limit=limit, order="id desc")
    msgs = Msg.read(ids, load=False)
    # Enrich with author name
    Partner = registry.get("res.partner")
    if Partner and msgs:
        author_ids = [m.get("author_id") for m in msgs if m.get("author_id")]
        if author_ids:
            authors = Partner.read(author_ids, load=False)
            author_map = {a["id"]: a.get("name", "") for a in authors}
            for m in msgs:
                m["author_name"] = author_map.get(m.get("author_id"), "")
    return {"messages": msgs}


# --- Activities (mail.activity) ---
def _activity_create(model, res_id, activity_type, summary, note, date_deadline, user_id, session):
    Act = registry.get("mail.activity")
    if not Act:
        raise ApiError("Activities not available", 500)
    uid = user_id or session["user_id"]
    vals = {
        "activity_type": activity_type or "todo",
        "summary": summary,
        "note": note or "",
        "model": model,
        "res_id": int(res_id),
        "user_id": uid,
        "date_deadline": date_deadline or fields.Date.today(),
    }
    aid = Act.create(vals)
    return {"id": aid}


def _activity_fetch(model, res_id):
    Act = registry.get("mail.activity")
    if not Act:
        return {"activities": []}
    ids = Act.search([["model", "=", model], ["res_id", "=", int(res_id)], ["state", "=", "planned"]], order="date_deadline")
    acts = Act.read(ids, load=False)
    # Enrich with user name and activity type info
    User = registry.get("res.users")
    ActType = registry.get("mail.activity.type")
    if acts:
        user_ids = [a.get("user_id") for a in acts if a.get("user_id")]
        if user_ids:
            users = User.read(user_ids, load=False)
            user_map = {u["id"]: u.get("name", "") for u in users}
            for a in acts:
                a["user_name"] = user_map.get(a.get("user_id"), "")
    if ActType and acts:
        type_ids = [a.get("activity_type") for a in acts]  # This is selection, not many2one
        # activity_type is a selection field, not many2one
    return {"activities": acts}


def _activity_done(activity_id, session):
    Act = registry.get("mail.activity")
    if not Act:
        raise ApiError("Activities not available", 500)
    rec = Act.read([int(activity_id)], load=False)
    if rec and not _is_admin(session) and rec[0].get("user_id") != session.get("user_id"):
        _br = _session_branch(session)
        _allowed = _branch_scope_ids(rec[0].get("model"), _br) if _br else None
        try:
            _rid = int(rec[0].get("res_id") or -1)
        except (TypeError, ValueError):
            _rid = -1
        if _allowed is None or _rid not in _allowed:
            raise ApiError("لا تملك صلاحية إغلاق نشاط مستخدم آخر", 403)
    Act.write([int(activity_id)], {"state": "done"})
    return True


def _activity_types():
    ActType = registry.get("mail.activity.type")
    if not ActType:
        return {"types": []}
    ids = ActType.search([])
    types = ActType.read(ids, load=False)
    return {"types": types}


def _report_render(report_name: str, ids: list, session):
    """Render a QWeb report for given record IDs."""
    ReportModel = registry.get("ir.actions.report")
    QWebModel = registry.get("ir.qweb")
    if not ReportModel or not QWebModel:
        raise ApiError("Report engine not available", 500)
    
    # Get report definition
    report_ids = ReportModel.search([["report_name", "=", report_name]])
    if not report_ids:
        raise ApiError(f"Report not found: {report_name}", 404)
    report = ReportModel.read(report_ids)[0]
    
    # Get template
    template_ids = QWebModel.search([["key", "=", report_name]])
    if not template_ids:
        raise ApiError(f"Template not found: {report_name}", 404)
    template = QWebModel.read(template_ids)[0]
    
    # Get model class
    model_name = report["model"]
    ModelClass = registry.get(model_name)
    if not ModelClass:
        raise ApiError(f"Model not found: {model_name}", 404)
    
    from .printing import _resolve_lines

    if not _is_admin(session) and not _can(session, model_name, "read"):
        raise ApiError("لا تملك صلاحية قراءة هذا النموذج", 403)
    ids = _restrict_ids(model_name, ids or [], session)
    if not ids:
        raise ApiError("لا توجد سجلات متاحة لفرعك في هذا التقرير", 403)

    # Read records with display fields (default load=True)
    records = ModelClass.read(ids)
    # Resolve line IDs so QWeb templates ($doc.order_line etc.) render complete rows
    for r in records:
        _resolve_lines(model_name, r)
        # Resolve partner_id/user_id to full records so QWeb templates can access $doc.partner_id.street etc.
        if r.get("partner_id"):
            Partner = registry.get("res.partner")
            try:
                r["partner_id"] = Partner.read([r["partner_id"]])[0]
            except Exception:
                pass
        if r.get("user_id"):
            User = registry.get("res.users")
            try:
                r["user_id"] = User.read([r["user_id"]])[0]
            except Exception:
                pass
        # Resolve product_id_display on every line so QWeb templates show
        # the product/name instead of a blank cell on printed docs.
        Product = registry.get("product.product")
        _pcache = {}
        for _fld in ("line_ids", "lines", "move_ids"):
            _lns = r.get(_fld)
            if isinstance(_lns, list):
                for _l in _lns:
                    if isinstance(_l, dict) and _l.get("product_id"):
                        pid = _l["product_id"]
                        if isinstance(pid, (list, tuple)):
                            pid = pid[0] if pid else None
                        if pid and pid not in _pcache:
                            try:
                                _pr = Product.read([pid], load=False)[0]
                                _pcache[pid] = _pr.get("name") or ""
                            except Exception:
                                _pcache[pid] = ""
                        if not _l.get("product_id_display"):
                            _l["product_id_display"] = _pcache.get(pid, "")
                        if not _l.get("product_name"):
                            _l["product_name"] = _l.get("product_id_display") or _l.get("name") or ""
    if not records:
        raise ApiError("No records found", 404)
    
    # Prepare render context
    user_id = session["user_id"]
    User = registry.get("res.users")
    user = User.read([user_id])[0]
    company_id = user.get("company_id")
    Company = registry.get("res.company")
    company = Company.read([company_id])[0] if company_id else {}
    
    if report.get("multi"):
        values = {"docs": records, "doc_ids": ids, "doc_model": model_name}
    else:
        values = {"doc": records[0], "doc_ids": ids, "doc_model": model_name}
    
    values.update({
        "user": user,
        "company": company,
        "report": report,
    })
    
    # Import and use qweb engine
    from . import qweb
    engine = qweb.QWebEngine({
        "ir.qweb": QWebModel,
        "ir.actions.report": ReportModel,
        model_name: ModelClass,
        "res.users": User,
        "res.company": Company,
        "user": user,
        "company": company,
    })
    try:
        engine.load_template(report_name, template["arch"])
        html = engine.render(report_name, values)
    except Exception:
        html = ""
    
    # If PDF, convert to PDF
    if report.get("report_type") == "qweb-pdf":
        pdf_bytes = qweb.build_pdf_from_html(html, report.get("paperformat_id"), values)
        import base64
        filename = report_name.replace(".", "_") + ".pdf"
        if report.get("print_report_name"):
            safe_name = _safe_report_name(report["print_report_name"],
                                          records[0] if records else {})
            if safe_name:
                filename = safe_name + ".pdf"
        return {
            "content": base64.b64encode(pdf_bytes).decode("ascii"),
            "filename": filename,
            "content_type": "application/pdf"
        }
    
    return {"html": html, "content_type": "text/html"}


def _report_templates(model: str, session):
    """List available report templates for a model."""
    QWebModel = registry.get("ir.qweb")
    ReportModel = registry.get("ir.actions.report")
    if not QWebModel or not ReportModel:
        return {"templates": []}
    
    # Find reports for this model
    report_ids = ReportModel.search([["model", "=", model]])
    reports = ReportModel.read(report_ids, load=False)
    
    # Get templates
    template_keys = [r["report_name"] for r in reports]
    templates = []
    for key in template_keys:
        t_ids = QWebModel.search([["key", "=", key]])
        if t_ids:
            t = QWebModel.read(t_ids, load=False)[0]
            templates.append({
                "key": key,
                "name": t["name"],
                "model": t["model"],
            })
    return {"templates": templates}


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
        # No groups: allow all apps by default
        return {"all": True, "apps": []}
    apps = set()
    for grow in Group.read(group_ids, load=False):
        access = (grow.get("menu_access") or "").strip()
        if access == "all":
            return {"all": True, "apps": []}
        for token in access.split(","):
            token = token.strip()
            if token:
                apps.add(token)
    if not apps:
        # Groups exist but no menu_access tokens: allow all apps
        return {"all": True, "apps": []}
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


def _export_pdf(model, domain):
    from . import pdf
    headers, rows = _export_rows(model, domain)
    return pdf.build(model, [("السجلات", rows)]).hex()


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
        "active_sessions": len(_SESSIONS),
        "models": len(registry.models),
        "records": counts,
    }


def _read_group(model_name, domain, groupby, aggregate):
    cls = registry.get(model_name)
    if cls is None:
        raise ApiError(f"Unknown model: {model_name}", 404)
    agg = [(a[0], a[1]) for a in aggregate if isinstance(a, (list, tuple)) and len(a) == 2]
    return cls.read_group(domain=domain, groupby=groupby, aggregate=agg)


def _purge_sessions():
    now = time.time()
    for tok in [t for t, s in _SESSIONS.items() if s["exp"] < now]:
        _SESSIONS.pop(tok, None)


def _do_login(login, password, code=None):
    if not login or password is None:
        raise ApiError("بيانات الدخول مطلوبة", 400)
    now = time.time()
    rec = _LOGIN_FAILS.get(login)
    if rec and rec[2] and rec[2] > now:
        raise ApiError("تم حظر الدخول مؤقتاً. حاول بعد 5 دقائق", 429)
    User = registry.get("res.users")
    user = User.authenticate(login, password) if User else None
    if not user:
        if rec is None or now - rec[1] > _LOCK_SECONDS:
            rec = [0, now, 0]
        rec[0] += 1
        if rec[0] >= _MAX_FAILS:
            rec[2] = now + _LOCK_SECONDS
        _LOGIN_FAILS[login] = rec
        raise ApiError("اسم المستخدم أو كلمة المرور غير صحيحة", 401)
    _LOGIN_FAILS.pop(login, None)
    if user.get("totp_enabled"):
        User = registry.get("res.users")
        if not code or not User.totp_verify(user.get("totp_secret"), code):
            raise ApiError("رمز التحقق الثنائي (2FA) غير صحيح", 401)
    return user


def _login_result(user):
    tok = _new_session(user)
    return {"token": tok, "user": {"id": user["id"],
                                   "name": user.get("name"),
                                   "login": user.get("login"),
                                   "company_id": user.get("company_id"),
                                   "branch_id": user.get("branch_id")}}


def _import_csv(model, csv_text, session=None):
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
                vals[k] = v.strip().lower() in ("1", "true", "نعم", "yes")
            else:
                vals[k] = v
        try:
            if session and not _is_admin(session):
                _br = _session_branch(session)
                if _br:
                    if "branch_id" in cls._fields and model not in _BRANCH_EXEMPT:
                        vals["branch_id"] = _br
                    _validate_vals_scope(model, vals, _br)
                if "company_id" in cls._fields and model not in _COMPANY_EXEMPT:
                    _comp = _session_company(session)
                    if _comp:
                        vals["company_id"] = _comp
            cls.create(vals)
            created += 1
        except Exception as e:
            errors.append(f"سطر {i}: {e}")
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