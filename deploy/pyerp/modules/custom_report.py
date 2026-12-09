"""Custom report builder: user-defined list reports over any model."""
import json
from erp.orm import BaseModel, registry
from erp import fields as f

manifest = {
    "name": "التقارير المخصصة",
    "depends": ["base"],
}


class CustomReport(BaseModel):
    _name = "custom.report"
    _description = "تقرير مخصص"
    name = f.Char(string="اسم التقرير", required=True)
    model = f.Char(string="النموذج", required=True)
    domain = f.Text(string="الشروط (JSON)")
    columns = f.Text(string="الأعمدة (JSON)")
    limit = f.Integer(string="الحد", default=100)
    _order = "id desc"

    @classmethod
    def run(cls, oid):
        r = cls.read(oid)[0]
        model = r["model"]
        try:
            domain = json.loads(r["domain"] or "[]")
        except Exception:
            domain = []
        try:
            cols = json.loads(r["columns"] or "[]")
        except Exception:
            cols = []
        ids = registry.get(model).search(domain, limit=r["limit"] or 100)
        rows = registry.get(model).read(ids, load=False)
        if cols:
            rows = [{c: row.get(c) for c in cols} for row in rows]
        return rows