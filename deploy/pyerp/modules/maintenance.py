"""Maintenance module (الصيانة): equipment and requests."""
import datetime
from erp.orm import BaseModel, registry
from erp import fields as f

manifest = {
    "name": "الصيانة",
    "depends": ["mrp"],
}


class MaintenanceEquipment(BaseModel):
    """A machine/equipment (معدة/آلة)."""
    _name = "maintenance.equipment"
    _description = "معدة"
    name = f.Char(string="الاسم", required=True)
    code = f.Char(string="الرمز")
    workcenter_id = f.Many2one("mrp.workcenter", string="مركز العمل")
    active = f.Boolean(string="نشط", default=True)
    _order = "name"

class MaintenanceRequest(BaseModel):
    """A maintenance request (طلب صيانة)."""
    _name = "maintenance.request"
    _description = "طلب صيانة"
    name = f.Char(string="المرجع", readonly=True)
    equipment_id = f.Many2one("maintenance.equipment", string="المعدة", required=True)
    request_type = f.Selection(
        [("corrective", "تصحيحية"), ("preventive", "وقائية")],
        string="النوع", default="corrective")
    date = f.Date(string="التاريخ")
    state = f.Selection(
        [("draft", "مسودة"), ("open", "مفتوح"), ("done", "مكتمل")],
        string="الحالة", default="draft")
    note = f.Text(string="ملاحظات")
    _order = "id desc"

    @classmethod
    def create(cls, vals):
        if not vals.get("name"):
            vals["name"] = cls._next_ref("MR/")
        if not vals.get("date"):
            vals["date"] = datetime.date.today().isoformat()
        return super().create(vals)

    @classmethod
    def action_open(cls, oid):
        cls.write(oid, {"state": "open"})
        return True

    @classmethod
    def action_done(cls, oid):
        cls.write(oid, {"state": "done"})
        return True
