"""Field types for the PyERP ORM (Odoo-like).

Each field knows how to:
  - declare its SQL column type
  - serialize/deserialize values to/from JSON (web client)
  - validate/coerce incoming values
"""


class Field:
    sql_type = "TEXT"
    type_name = "char"

    def __init__(self, string=None, required=False, readonly=False,
                 default=None, help=None, select=False, compute=None, **kwargs):
        self.string = string
        self.required = required
        self.readonly = readonly
        self.default = default
        self.help = help
        self.select = select
        self.compute = compute
        self.kwargs = kwargs
        self.name = None  # set by the model metaclass

    def __set_name__(self, owner, name):
        self.name = name

    def column(self):
        parts = [self.sql_type]
        if self.required:
            parts.append("NOT NULL")
        return " ".join(parts)

    def default_value(self):
        return self.default() if callable(self.default) else self.default

    def to_db(self, value):
        return value

    def from_db(self, value):
        return value

    def to_json(self, value):
        return value

    def validate(self, value):
        if self.required and (value is None or value == ""):
            raise ValueError(f"Field {self.name} is required")
        return value

    def describe(self):
        return {
            "name": self.name,
            "type": self.type_name,
            "string": self.string or self.name,
            "required": self.required,
            "readonly": self.readonly,
            "select": self.select,
            "help": self.help or "",
            "compute": self.compute is not None,
        }


class Char(Field):
    sql_type = "TEXT"
    type_name = "char"


class Text(Field):
    sql_type = "TEXT"
    type_name = "text"


class Integer(Field):
    sql_type = "INTEGER"
    type_name = "integer"

    def to_db(self, value):
        return int(value) if value not in (None, "") else None

    def from_db(self, value):
        return int(value) if value is not None else None


class Float(Field):
    sql_type = "REAL"
    type_name = "float"

    def to_db(self, value):
        return float(value) if value not in (None, "") else None

    def from_db(self, value):
        return float(value) if value is not None else None


class Boolean(Field):
    sql_type = "INTEGER"
    type_name = "boolean"

    def to_db(self, value):
        return 1 if value else 0

    def from_db(self, value):
        return bool(value)


class Date(Field):
    sql_type = "TEXT"
    type_name = "date"


class DateTime(Field):
    sql_type = "TEXT"
    type_name = "datetime"


class Selection(Field):
    sql_type = "TEXT"
    type_name = "selection"

    def __init__(self, selection, **kwargs):
        super().__init__(**kwargs)
        self.selection = selection  # list of (value, label)

    def describe(self):
        d = super().describe()
        d["selection"] = self.selection
        return d


class Many2one(Field):
    sql_type = "INTEGER"
    type_name = "many2one"

    def __init__(self, comodel, **kwargs):
        super().__init__(**kwargs)
        self.comodel = comodel

    def to_db(self, value):
        return int(value) if value not in (None, "", 0) else None

    def from_db(self, value):
        return int(value) if value is not None else None

    def describe(self):
        d = super().describe()
        d["comodel"] = self.comodel
        return d


class One2many(Field):
    """Virtual field: inverse of a Many2one on the comodel."""
    type_name = "one2many"

    def __init__(self, comodel, inverse_name, **kwargs):
        super().__init__(**kwargs)
        self.comodel = comodel
        self.inverse_name = inverse_name
        self.readonly = True

    def describe(self):
        d = super().describe()
        d["comodel"] = self.comodel
        d["inverse_name"] = self.inverse_name
        return d


class Many2many(Field):
    type_name = "many2many"
    sql_type = "TEXT"  # stored as JSON list of ids in a column

    def __init__(self, comodel, **kwargs):
        super().__init__(**kwargs)
        self.comodel = comodel

    def to_db(self, value):
        import json
        return json.dumps(list(value or []))

    def from_db(self, value):
        import json
        if not value:
            return []
        try:
            return json.loads(value)
        except Exception:
            return []

    def describe(self):
        d = super().describe()
        d["comodel"] = self.comodel
        return d