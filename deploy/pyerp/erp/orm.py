"""Odoo-like ORM: BaseModel, metaclass, and the global model registry."""
import json
import threading
from . import db
from . import fields as f


class ModelRegistry:
    def __init__(self):
        self.models = {}          # name -> model class
        self.modules = {}         # module_name -> module info
        self._tables_created = set()

    def reset(self):
        self.models = {}
        self.modules = {}
        self._tables_created = set()

    def add_model(self, cls):
        self.models[cls._name] = cls
        return cls

    def get(self, name):
        return self.models.get(name)

    def create_tables(self):
        for cls in list(self.models.values()):
            cls._create_table()

    def register_module(self, name, info):
        self.modules[name] = info


registry = ModelRegistry()
_REF_COUNTERS = {}


class BaseModelMeta(type):
    def __new__(mcs, name, bases, attrs):
        # collect fields from the class and its bases
        fields_dict = {}
        for base in bases:
            fields_dict.update(getattr(base, "_fields", {}))
        for key, val in list(attrs.items()):
            if isinstance(val, f.Field):
                fields_dict[key] = val
                attrs.pop(key)
        cls = super().__new__(mcs, name, bases, attrs)
        cls._fields = fields_dict
        for key, val in fields_dict.items():
            if val.name is None:
                val.__set_name__(cls, key)
        if getattr(cls, "_name", None) and name != "BaseModel":
            registry.add_model(cls)
        return cls


class BaseModel(metaclass=BaseModelMeta):
    _name = None
    _description = ""
    _fields = {}
    _order = "id"
    _sql_constraints = []  # list of (name, sql, message)
    _ref_lock = threading.Lock()
    _ref_counter_ready = False

    @classmethod
    def _next_ref(cls, prefix, digits=5):
        """التالي لمرجع تلقائي مثل S00001 أو IN/00012: أكبر رقم موجود للبادئة + 1.

        Atomic in-process: the counter lives in memory under a lock and
        is persisted best-effort on a dedicated autocommit connection.
        The existing-names scan (which also sees the caller's own
        uncommitted rows) keeps allocation ahead of seeded/imported
        data across restarts, so uniqueness holds even when the
        counter write is deferred behind a locked database.
        """
        import re
        with cls._ref_lock:
            mx = 0
            ids = cls.search([])
            if ids:
                try:
                    recs = cls.read(ids, load=False)
                except Exception:
                    recs = cls.read(ids)
                pat = re.compile(r"^" + re.escape(prefix) + r"(\d+)$")
                for r in recs:
                    m = pat.match(str(r.get("name") or "").strip())
                    if m:
                        mx = max(mx, int(m.group(1)))
            key = f"{cls._name}:{prefix}"
            nxt = max(mx, _REF_COUNTERS.get(key, 0)) + 1
            _REF_COUNTERS[key] = nxt
            try:
                db.execute_counter(
                    'CREATE TABLE IF NOT EXISTS "ref_counter" '
                    '("prefix" TEXT PRIMARY KEY, "value" INTEGER)')
                row = db.query_counter_one(
                    'SELECT "value" FROM "ref_counter" WHERE "prefix" = ?', (key,))
                if row:
                    if int(row["value"] or 0) < nxt:
                        db.execute_counter(
                            'UPDATE "ref_counter" SET "value" = ? WHERE "prefix" = ?',
                            (nxt, key))
                else:
                    db.execute_counter(
                        'INSERT INTO "ref_counter" ("prefix", "value") VALUES (?, ?)',
                        (key, nxt))
            except Exception:
                pass
            return f"{prefix}{nxt:0{digits}d}"

    # ----- schema -----
    @classmethod
    def _create_table(cls):
        if cls._name in registry._tables_created:
            return
        cols = [db.pk_column_sql()]
        for fname, field in cls._fields.items():
            if isinstance(field, f.One2many) or getattr(field, "compute", None):
                continue  # virtual / computed
            cols.append(f'"{fname}" {field.column()}')
        sql = f'CREATE TABLE IF NOT EXISTS "{cls._table()}" ({", ".join(cols)})'
        db.execute(sql)
        registry._tables_created.add(cls._name)
        cls._migrate_columns()
        cls._create_indexes()

    # columns that benefit from an index across most models
    HOT_COLUMNS = {
        "login", "ref", "name", "code", "state", "date", "date_order",
        "partner_id", "product_id", "user_id", "company_id", "currency_id",
        "move_id", "invoice_id", "picking_id", "production_id", "bom_id",
        "employee_id", "department_id", "account_id", "journal_id",
        "create_date", "write_date",
    }

    @classmethod
    def _create_indexes(cls):
        for fname in cls._db_columns():
            if fname in cls.HOT_COLUMNS:
                idx = f"idx_{cls._table()}_{fname}"
                try:
                    db.execute(f'CREATE INDEX IF NOT EXISTS "{idx}" '
                               f'ON "{cls._table()}" ("{fname}")')
                except Exception:
                    pass

    @classmethod
    def _check_constraints(cls, vals, record_ids):
        """التحقق من القيود المعرفة في _sql_constraints قبل الحفظ."""
        if not cls._sql_constraints:
            return
        # جلب السجلات الحالية للمقارنة (للاستثناء الذاتي في التحديث)
        existing = {}
        if record_ids:
            ph = ", ".join("?" * len(record_ids))
            rows = db.query_all(
                f'SELECT * FROM "{cls._table()}" WHERE id IN ({ph})', list(record_ids))
            existing = {row["id"]: dict(row) for row in rows}
        for name, sql, message in cls._sql_constraints:
            # دعم نمط بسيط: "UNIQUE(col1, col2)"
            m = __import__("re").match(
                r'UNIQUE\s*\((.+)\)', sql, __import__("re").IGNORECASE)
            if not m:
                continue
            cols = [c.strip().strip('"') for c in m.group(1).split(",")]
            # بناء قيم البحث من vals، مع fall-back للسجل الحالي
            domain = []
            for c in cols:
                if c in vals:
                    domain.append((c, "=", vals[c]))
                elif record_ids and len(record_ids) == 1:
                    cur = existing.get(record_ids[0], {}).get(c)
                    if cur is not None:
                        domain.append((c, "=", cur))
            if not domain:
                continue
            ids = cls.search(domain)
            # استبعاد السجل نفسه عند التحديث
            if record_ids:
                ids = [i for i in ids if i not in record_ids]
            if ids:
                raise ValueError(message or f"قيد مكرر: {name}")

    @classmethod
    def _migrate_columns(cls):
        """Add any columns missing from an existing table (safe, no data loss)."""
        existing = {row["name"] for row in db.query_all(
            f'PRAGMA table_info("{cls._table()}")')}
        for fname, field in cls._fields.items():
            if isinstance(field, f.One2many) or fname == "id" or getattr(field, "compute", None):
                continue
            if fname not in existing:
                coltype = field.column().replace(" NOT NULL", "")
                db.execute(f'ALTER TABLE "{cls._table()}" '
                           f'ADD COLUMN "{fname}" {coltype}')

    @classmethod
    def _table(cls):
        return cls._name.replace(".", "_")

    # ----- helpers -----
    @classmethod
    def _ensure(cls):
        cls._create_table()

    @classmethod
    def _db_columns(cls):
        return [n for n, fl in cls._fields.items()
                if not isinstance(fl, f.One2many) and not getattr(fl, "compute", None)]

    # ----- CRUD -----
    @classmethod
    def create(cls, vals):
        cls._ensure()
        vals = dict(vals)
        # apply defaults
        for fname, field in cls._fields.items():
            if fname not in vals and field.default is not None:
                vals[fname] = field.default_value()
        # check sql constraints
        cls._check_constraints(vals, None)
        columns = []
        params = []
        for fname in cls._db_columns():
            if fname in vals:
                field = cls._fields[fname]
                columns.append(f'"{fname}"')
                params.append(field.to_db(field.validate(vals[fname])))
        if columns:
            sql = f'INSERT INTO "{cls._table()}" ({", ".join(columns)}) VALUES ({", ".join("?" * len(columns))})'
            cur = db.execute(sql, params)
            new_id = cur.lastrowid
        else:
            cur = db.execute(f'INSERT INTO "{cls._table()}" DEFAULT VALUES')
            new_id = cur.lastrowid
        for fname, field in cls._fields.items():
            if isinstance(field, f.One2many) and fname in vals \
                    and vals[fname] is not None:
                cls._apply_o2m(new_id, fname, field, vals[fname])
        return new_id

    @classmethod
    def _apply_o2m(cls, rec_id, fname, field, commands):
        """Apply Odoo-style one2many commands [(0,0,{...}), (1,id,{...}),
        (2,id,0), (4,id,0), (5,0,0), (6,0,[ids])] or plain dicts."""
        child = registry.get(field.comodel)
        if child is None:
            return
        if isinstance(commands, dict):
            commands = [commands]
        for cmd in commands or []:
            if isinstance(cmd, dict):
                v = dict(cmd)
                v[field.inverse_name] = rec_id
                child.create(v)
                continue
            if not isinstance(cmd, (list, tuple)) or len(cmd) < 2:
                continue
            op, cid = cmd[0], cmd[1]
            cvals = cmd[2] if len(cmd) > 2 and isinstance(cmd[2], dict) else {}
            if op == 0:
                v = dict(cvals)
                v[field.inverse_name] = rec_id
                child.create(v)
            elif op == 1:
                child.write(cid, cvals)
            elif op == 2:
                child.unlink(cid if isinstance(cid, (list, tuple)) else [cid])
            elif op == 4:
                child.write(cid, {field.inverse_name: rec_id})
            elif op == 5:
                for kid in child.search([(field.inverse_name, "=", rec_id)]):
                    child.unlink(kid)
            elif op == 6:
                keep = set(cid or [])
                for kid in child.search([(field.inverse_name, "=", rec_id)]):
                    if kid not in keep:
                        child.unlink(kid)
                for kid in keep:
                    child.write(kid, {field.inverse_name: rec_id})

    @classmethod
    def _row_to_record(cls, row):
        rec = {"id": row["id"]}
        for fname in cls._db_columns():
            field = cls._fields[fname]
            raw = row[fname]
            if isinstance(field, f.One2many):
                continue
            rec[fname] = field.from_db(raw)
        # computed fields
        for fname, field in cls._fields.items():
            if getattr(field, "compute", None):
                rec[fname] = getattr(cls, field.compute)(rec)
        return rec

    @classmethod
    def read(cls, ids, load=True):
        cls._ensure()
        if isinstance(ids, int):
            ids = [ids]
        if not ids:
            return []
        placeholders = ", ".join("?" * len(ids))
        rows = db.query_all(
            f'SELECT * FROM "{cls._table()}" WHERE id IN ({placeholders})', ids)
        result = [cls._row_to_record(r) for r in rows]
        if load:
            cls._load_relational_batch(result)
        return result

    @classmethod
    def _load_relational_batch(cls, recs):
        if not recs:
            return
        ids = [r["id"] for r in recs]
        ph = ", ".join("?" * len(ids))
        # one2many: one query per field
        for fname, field in cls._fields.items():
            if isinstance(field, f.One2many):
                child = registry.get(field.comodel)
                if not child:
                    continue
                inv = field.inverse_name
                rows = db.query_all(
                    f'SELECT id, "{inv}" AS pid FROM "{child._table()}" '
                    f'WHERE "{inv}" IN ({ph})', ids)
                grouped = {}
                for row in rows:
                    grouped.setdefault(row["pid"], []).append(row["id"])
                for r in recs:
                    r[fname] = grouped.get(r["id"], [])
        # many2one: batch per comodel
        many = {}
        for fname, field in cls._fields.items():
            if isinstance(field, f.Many2one):
                many.setdefault(field.comodel, []).append(fname)
        for comodel, fnames in many.items():
            comp = registry.get(comodel)
            if not comp:
                continue
            ref_ids = set()
            for r in recs:
                for fn in fnames:
                    if r.get(fn):
                        ref_ids.add(r[fn])
            if not ref_ids:
                continue
            rph = ", ".join("?" * len(ref_ids))
            rows = db.query_all(
                f'SELECT * FROM "{comp._table()}" WHERE id IN ({rph})',
                list(ref_ids))
            disp = {row["id"]: comp._display_of(row) for row in rows}
            for r in recs:
                for fn in fnames:
                    if r.get(fn):
                        r[fn + "_display"] = disp.get(r[fn])

        # many2many: load related ids per field (stored as JSON list)
        for fname, field in cls._fields.items():
            if isinstance(field, f.Many2many):
                comodel = registry.get(field.comodel)
                if not comodel:
                    continue
                for r in recs:
                    val = r.get(fname)
                    if val:
                        r[fname] = val  # already deserialized list of ids
                        try:
                            rel_rows = db.query_all(
                                f'SELECT * FROM "{comodel._table()}" WHERE id IN '
                                f'({",".join("?" * len(val))})', list(val))
                            r[fname + "_display"] = [
                                comodel._display_of(row) for row in rel_rows
                            ]
                        except Exception:
                            r[fname + "_display"] = [str(i) for i in val]

    @classmethod
    def _load_relational(cls, rec):
        for fname, field in cls._fields.items():
            if isinstance(field, f.One2many):
                child = registry.get(field.comodel)
                if child:
                    inv = field.inverse_name
                    rows = db.query_all(
                        f'SELECT id FROM "{child._table()}" WHERE "{inv}" = ?',
                        (rec["id"],))
                    rec[fname] = [r["id"] for r in rows]
            elif isinstance(field, f.Many2one) and rec.get(fname):
                comp = registry.get(field.comodel)
                if comp:
                    r = db.query_one(
                        f'SELECT * FROM "{comp._table()}" WHERE id = ?',
                        (rec[fname],))
                    if r:
                        rec[fname + "_display"] = comp._display_of(r)

    @classmethod
    def _display_of(cls, row):
        # use a field named 'name' if present else id
        if "name" in cls._fields and row["name"] is not None:
            return row["name"]
        if "ref" in cls._fields and row["ref"] is not None:
            return row["ref"]
        return str(row["id"])

    @classmethod
    def _order_sql(cls, order):
        """Whitelist-validate an ORDER BY spec (SQL-injection guard)."""
        parts = []
        for chunk in str(order or "id").split(","):
            toks = chunk.strip().split()
            if not toks:
                continue
            fname = toks[0]
            direction = "ASC"
            if len(toks) > 1:
                direction = toks[1].upper()
                if direction not in ("ASC", "DESC"):
                    raise ValueError(f"اتجاه ترتيب غير صالح: {toks[1]}")
            if len(toks) > 2:
                raise ValueError(f"مواصفة ترتيب غير صالحة: {chunk}")
            field = cls._fields.get(fname)
            if fname != "id" and (field is None or isinstance(field, f.One2many)
                                  or getattr(field, "compute", None)):
                raise ValueError(f"حقل ترتيب غير معروف: {fname}")
            parts.append(f'"{fname}" {direction}')
        return ", ".join(parts) or '"id" ASC'

    @classmethod
    def search(cls, domain=None, limit=None, offset=0, order=None):
        cls._ensure()
        domain = domain or []
        where, params = cls._build_domain(domain)
        order = order or cls._order
        sql = f'SELECT * FROM "{cls._table()}"'
        if where:
            sql += " WHERE " + where
        sql += f' ORDER BY {cls._order_sql(order)}'
        if limit:
            sql += f' LIMIT {int(limit)}'
        if offset:
            sql += f' OFFSET {int(offset)}'
        rows = db.query_all(sql, params)
        return [r["id"] for r in rows]

    @classmethod
    def _build_domain(cls, domain):
        """Build WHERE clause from an Odoo-style domain.

        Supports flat leaf lists (implicit AND) plus prefix operators
        | & ! in both stream form (["|"], leaf, leaf) and embedded form
        (["|", leaf, leaf]) as used by the web UI search.
        """
        params = []
        tokens = list(domain or [])
        OPS = ("=", "!=", "ilike", "like", ">", ">=", "<", "<=", "in", "!in")

        def leaf_sql(leaf):
            field, op, value = leaf
            if field != "id" and field not in cls._fields:
                raise ValueError(f"حقل بحث غير معروف: {field}")
            if isinstance(value, bool):
                value = int(value)
            col = f'"{field}"'
            if op == "=" and value is None:
                return f"{col} IS NULL"
            if op == "!=" and value is None:
                return f"{col} IS NOT NULL"
            if op == "=":
                params.append(value)
                return f"{col} = ?"
            if op == "!=":
                params.append(value)
                return f"{col} != ?"
            if op == "ilike":
                params.append(f"%{value}%")
                return f"CAST({col} AS TEXT) LIKE ?"
            if op == "like":
                params.append(value)
                return f"CAST({col} AS TEXT) LIKE ?"
            if op in (">", ">=", "<", "<="):
                params.append(value)
                return f"{col} {op} ?"
            if op == "in":
                if not value:
                    return "1 = 0"
                ph = ", ".join("?" * len(value))
                params.extend(value)
                return f"{col} IN ({ph})"
            if op == "!in":
                if not value:
                    return "1 = 1"
                ph = ", ".join("?" * len(value))
                params.extend(value)
                return f"{col} NOT IN ({ph})"
            params.append(value)
            return f"{col} = ?"

        def is_leaf(tok):
            return isinstance(tok, (list, tuple)) and len(tok) == 3 \
                and isinstance(tok[0], str) and tok[0] not in ("|", "&", "!") \
                and isinstance(tok[1], str) and tok[1] in OPS

        pos = [0]

        def parse_expr(stream=None):
            # embedded form: ["|", A, B] / ["!", A], A/B leaves or nested
            if stream is not None:
                if is_leaf(stream):
                    return leaf_sql(stream)
                op = stream[0]
                if op == "!":
                    return f"NOT ({parse_expr(stream[1])})"
                return f"({parse_expr(stream[1])} {'OR' if op == '|' else 'AND'} {parse_expr(stream[2])})"
            if pos[0] >= len(tokens):
                return "1 = 1"
            tok = tokens[pos[0]]
            pos[0] += 1
            if isinstance(tok, str) and tok in ("|", "&", "!"):
                if tok == "!":
                    return f"NOT ({parse_expr()})"
                return f"({parse_expr()} {'OR' if tok == '|' else 'AND'} {parse_expr()})"
            if isinstance(tok, (list, tuple)) and tok and tok[0] in ("|", "&", "!"):
                if len(tok) == 1:  # stream form ["|"]
                    if tok[0] == "!":
                        return f"NOT ({parse_expr()})"
                    return f"({parse_expr()} {'OR' if tok[0] == '|' else 'AND'} {parse_expr()})"
                if len(tok) == 3:
                    return parse_expr(tok)
                if len(tok) == 2 and tok[0] == "!":
                    return f"NOT ({parse_expr(tok[1])})"
            if is_leaf(tok):
                return leaf_sql(tok)
            return "1 = 1"

        clauses = []
        while pos[0] < len(tokens):
            clauses.append(parse_expr())
        return " AND ".join(f"({c})" for c in clauses), params

    @classmethod
    def write(cls, ids, vals):
        cls._ensure()
        if isinstance(ids, int):
            ids = [ids]
        # check sql constraints (skip fields not being changed)
        cls._check_constraints(vals, ids)
        sets = []
        params = []
        for fname, value in vals.items():
            field = cls._fields.get(fname)
            if field is None or isinstance(field, f.One2many) \
                    or getattr(field, "compute", None):
                continue
            sets.append(f'"{fname}" = ?')
            params.append(field.to_db(field.validate(value)))
        if sets:
            params.extend(ids)
            ph = ", ".join("?" * len(ids))
            db.execute(
                f'UPDATE "{cls._table()}" SET {", ".join(sets)} WHERE id IN ({ph})',
                params)
        for fname, field in cls._fields.items():
            if isinstance(field, f.One2many) and fname in vals \
                    and vals[fname] is not None:
                for rid in ids:
                    cls._apply_o2m(rid, fname, field, vals[fname])
        return True

    @classmethod
    def unlink(cls, ids):
        cls._ensure()
        if isinstance(ids, int):
            ids = [ids]
        ph = ", ".join("?" * len(ids))
        db.execute(f'DELETE FROM "{cls._table()}" WHERE id IN ({ph})', ids)
        return True

    @classmethod
    def fields_get(cls):
        out = {}
        for fname, field in cls._fields.items():
            out[fname] = field.describe()
        return out

    @classmethod
    def search_count(cls, domain=None):
        return len(cls.search(domain))

    # ----- server-side grouping (Odoo-like read_group) -----
    @classmethod
    def read_group(cls, domain=None, groupby=None, aggregate=None):
        """
        groupby: field name to group by
        aggregate: list of (field, operator) e.g. [("amount_total","sum"), ("id","count")]
        Returns list of {groupby: value, __count: n, field__op: value, ...}
        """
        cls._ensure()
        domain = domain or []
        where, params = cls._build_domain(domain)
        sql = f'SELECT * FROM "{cls._table()}"'
        if where:
            sql += " WHERE " + where
        sql += f' ORDER BY {cls._order_sql(cls._order)}'
        rows = db.query_all(sql, params)
        recs = [cls._row_to_record(r) for r in rows]
        if not groupby:
            # single group: aggregate all
            out = {}
            out["__count"] = len(recs)
            if aggregate:
                for fname, op in aggregate:
                    vals = [r.get(fname) or 0 for r in recs]
                    out[fname + "__" + op] = cls._agg(op, vals)
            return [out]
        groups = {}
        for r in recs:
            key = r.get(groupby)
            groups.setdefault(key, []).append(r)
        out = []
        for key, group_recs in groups.items():
            item = {groupby: key, "__count": len(group_recs)}
            if aggregate:
                for fname, op in aggregate:
                    vals = [rr.get(fname) or 0 for rr in group_recs]
                    item[fname + "__" + op] = cls._agg(op, vals)
            out.append(item)
        out.sort(key=lambda x: str(x.get(groupby) or ""))
        return out

    @staticmethod
    def _agg(op, vals):
        if not vals:
            return 0
        if op == "count":
            return len(vals)
        if op == "sum":
            return sum(vals)
        if op == "avg":
            return sum(vals) / len(vals)
        if op == "min":
            return min(vals)
        if op == "max":
            return max(vals)
        return 0

    # ----- display -----
    @classmethod
    def display_for(cls, ids):
        if isinstance(ids, int):
            ids = [ids]
        if not ids:
            return {}
        ph = ", ".join("?" * len(ids))
        rows = db.query_all(
            f'SELECT * FROM "{cls._table()}" WHERE id IN ({ph})', ids)
        return {row["id"]: cls._display_of(row) for row in rows}