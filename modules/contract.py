"""Contract module: simple contracts with lines and renewal."""
import datetime
from erp.orm import BaseModel, registry
from erp import fields as f

manifest = {
    "name": "العقود",
    "depends": ["base"],
}


class Contract(BaseModel):
    _name = "contract.contract"
    _description = "عقد"
    name = f.Char(string="رقم العقد", required=True)
    partner_id = f.Many2one("res.partner", string="العميل", required=True)
    date_start = f.Date(string="تاريخ البداية")
    date_end = f.Date(string="تاريخ النهاية")
    amount = f.Float(string="القيمة", default=0.0)
    paid = f.Float(string="المدفوع", default=0.0)
    state = f.Selection(
        [("draft", "مسودة"), ("open", "ساري"),
         ("done", "منتهي"), ("cancel", "ملغى")],
        string="الحالة", default="draft")
    note = f.Text(string="ملاحظات")
    _order = "id desc"

    @classmethod
    def create(cls, vals):
        vals = dict(vals)
        if not vals.get("name"):
            vals["name"] = "C/{}".format(cls.search_count([]) + 1)
        if not vals.get("date_start"):
            vals["date_start"] = datetime.date.today().isoformat()
        return super().create(vals)

    @classmethod
    def action_open(cls, oid):
        cls.write(oid, {"state": "open"})
        return True

    @classmethod
    def action_close(cls, oid):
        cls.write(oid, {"state": "done"})
        return True

    @classmethod
    def remaining(cls, oid):
        c = cls.read(oid)[0]
        return round((c["amount"] or 0) - (c["paid"] or 0), 2)