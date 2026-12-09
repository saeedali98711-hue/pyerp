"""CRM module: leads, stages, activities (simple pipeline)."""
import datetime
from erp.orm import BaseModel, registry
from erp import fields as f

manifest = {
    "name": "CRM",
    "depends": ["base"],
}


class CrmStage(BaseModel):
    _name = "crm.stage"
    _description = "مرحلة"
    name = f.Char(string="المرحلة", required=True)
    sequence = f.Integer(string="الترتيب", default=0)
    active = f.Boolean(string="نشط", default=True)
    _order = "sequence"


class CrmLead(BaseModel):
    _name = "crm.lead"
    _description = "فرصة"
    name = f.Char(string="العنوان", required=True)
    partner_id = f.Many2one("res.partner", string="العميل")
    email = f.Char(string="البريد")
    phone = f.Char(string="الهاتف")
    stage_id = f.Many2one("crm.stage", string="المرحلة")
    amount = f.Float(string="القيمة", default=0.0)
    probability = f.Float(string="الاحتمال %", default=0.0)
    date_deadline = f.Date(string="الموعد")
    state = f.Selection(
        [("draft", "جديد"), ("open", "مفتوح"),
         ("won", "مكسب"), ("lost", "خسارة")],
        string="الحالة", default="draft")
    active = f.Boolean(string="نشط", default=True)
    _order = "id desc"

    @classmethod
    def create(cls, vals):
        vals = dict(vals)
        if not vals.get("stage_id"):
            st = registry.get("crm.stage").search([], limit=1)
            if st:
                vals["stage_id"] = st[0]
        return super().create(vals)

    @classmethod
    def action_won(cls, oid):
        cls.write(oid, {"state": "won", "probability": 100.0})
        return True

    @classmethod
    def action_lost(cls, oid):
        cls.write(oid, {"state": "lost", "probability": 0.0})
        return True


def setup():
    if not registry.get("crm.stage").search([], limit=1):
        for i, n in enumerate(["جديد", "تواصل", "عرض سعر", "تفاوض", "مغلق"]):
            registry.get("crm.stage").create({"name": n, "sequence": i * 10})


class CrmActivity(BaseModel):
    _name = "crm.activity"
    _description = "نشاط"
    lead_id = f.Many2one("crm.lead", string="الفرصة", required=True)
    name = f.Char(string="الموضوع", required=True)
    type = f.Selection(
        [("call", "مكالمة"), ("mail", "بريد"), ("meeting", "اجتماع"),
         ("task", "مهمة")],
        string="النوع", default="call")
    date_due = f.Date(string="الموعد")
    done = f.Boolean(string="تم", default=False)
    note = f.Text(string="ملاحظات")
    _order = "date_due"
