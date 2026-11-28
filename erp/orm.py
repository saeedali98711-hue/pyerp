"""Odoo-like ORM: BaseModel, metaclass, and the global model registry."""
import json
from . import db
from . import fields as f


class ModelRegistry:
    def __init__(self):
        self.models = {}          # name -> model class
        self.modules = {}         # module_name -> module info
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
        if getattr(cls, "_name", None) and name != "BaseModel":
            registry.add_model(cls)
        return cls


class BaseModel(metaclass=BaseModelMeta):
    _name = None
    _description = ""
    _fields = {}
    _order = "id"

    # ----- schema -----
    @classmethod
    def _create_table(cls):
        if cls._name in registry._tables_created:
            return
        cols = [db.pk_column_sql()]
        for fname, field in cls._fields.items():
            if isinstance(field, f.One2many):
                continue  # virtual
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
    def _migrate_columns(cls):
        """Add any columns missing from an existing table (safe, no data loss)."""
        existing = {row["name"] for row in db.query_all(
            f'PRAGMA table_info("{cls._table()}")')}
        for fname, field in cls._fields.items():
            if isinstance(field, f.One2many) or fname == "id":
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
                if not isinstance(fl, f.One2many)]

    # ----- CRUD -----
    @classmethod
    def create(cls, vals):
        cls._ensure()
        vals = dict(vals)
        # apply defaults
        for fname, field in cls._fields.items():
            if fname not in vals and field.default is not None:
                vals[fname] = field.default_value()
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
        return new_id

    @classmethod
    def _row_to_record(cls, row):
        rec = {"id": row["id"]}
        for fname in cls._db_columns():
            field = cls._fields[fname]
            raw = row[fname]
            if isinstance(field, f.One2many):
                continue
            rec[fname] = field.from_db(raw)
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
    def search(cls, domain=None, limit=None, offset=0, order=None):
        cls._ensure()
        domain = domain or []
        where, params = cls._build_domain(domain)
        order = order or cls._order
        sql = f'SELECT * FROM "{cls._table()}"'
        if where:
            sql += " WHERE " + where
        sql += f' ORDER BY {order}'
        if limit:
            sql += f' LIMIT {int(limit)}'
        if offset:
            sql += f' OFFSET {int(offset)}'
        rows = db.query_all(sql, params)
        return [r["id"] for r in rows]

    @classmethod
    def _build_domain(cls, domain):
        clauses = []
        params = []
        for leaf in domain:
            if isinstance(leaf, (list, tuple)) and len(leaf) == 3:
                field, op, value = leaf
                if isinstance(value, bool):
                    value = int(value)
                col = f'"{field}"'
                if op == "=" and value is None:
                    clauses.append(f"{col} IS NULL")
                elif op == "!=" and value is None:
                    clauses.append(f"{col} IS NOT NULL")
                elif op == "=":
                    clauses.append(f"{col} = ?")
                    params.append(value)
                elif op == "!=":
                    clauses.append(f"{col} != ?")
                    params.append(value)
                elif op == "ilike":
                    clauses.append(f"{col} LIKE ?")
                    params.append(f"%{value}%")
                elif op == "like":
                    clauses.append(f"{col} LIKE ?")
                    params.append(value)
                elif op in (">", ">=", "<", "<="):
                    clauses.append(f"{col} {op} ?")
                    params.append(value)
                elif op == "in":
                    ph = ", ".join("?" * len(value))
                    clauses.append(f"{col} IN ({ph})")
                    params.extend(value)
                elif op == "!in":
                    ph = ", ".join("?" * len(value))
                    clauses.append(f"{col} NOT IN ({ph})")
                    params.extend(value)
                else:
                    clauses.append(f"{col} = ?")
                    params.append(value)
        return " AND ".join(clauses), params

    @classmethod
    def write(cls, ids, vals):
        cls._ensure()
        if isinstance(ids, int):
            ids = [ids]
        sets = []
        params = []
        for fname, value in vals.items():
            field = cls._fields.get(fname)
            if field is None or isinstance(field, f.One2many):
                continue
            sets.append(f'"{fname}" = ?')
            params.append(field.to_db(field.validate(value)))
        if not sets:
            return True
        params.extend(ids)
        ph = ", ".join("?" * len(ids))
        db.execute(
            f'UPDATE "{cls._table()}" SET {", ".join(sets)} WHERE id IN ({ph})',
            params)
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