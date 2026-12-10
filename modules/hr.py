"""Human Resources module (الموارد البشرية).

Models:
  - hr.department     الإدارة/القسم
  - hr.employee       الموظف
  - hr.attendance     الحضور والانصراف
  - hr.leave          طلبات الإجازات
  - hr.payslip        قسيمة الراتب
"""
import datetime
from erp.orm import BaseModel, registry
from erp import fields as f

manifest = {
    "name": "الموارد البشرية",
    "depends": ["base", "mrp"],
}


class HrDepartment(BaseModel):
    _name = "hr.department"
    _description = "الإدارة"
    name = f.Char(string="الاسم", required=True)
    manager_id = f.Many2one("hr.employee", string="المدير")
    active = f.Boolean(string="نشط", default=True)
    _order = "name"


class HrEmployee(BaseModel):
    _name = "hr.employee"
    _description = "الموظف"
    name = f.Char(string="الاسم", required=True)
    employee_code = f.Char(string="رقم الموظف")
    job_title = f.Char(string="المسمى الوظيفي")
    department_id = f.Many2one("hr.department", string="القسم")
    user_id = f.Many2one("res.users", string="المستخدم المرتبط")
    parent_id = f.Many2one("hr.employee", string="المدير المباشر")
    work_email = f.Char(string="البريد الإلكتروني")
    work_phone = f.Char(string="الهاتف")
    hire_date = f.Date(string="تاريخ التعيين")
    salary = f.Float(string="الراتب الأساسي", default=0.0)
    active = f.Boolean(string="نشط", default=True)
    notes = f.Text(string="ملاحظات")
    _order = "name"


class HrAttendance(BaseModel):
    _name = "hr.attendance"
    _description = "الحضور والانصراف"
    employee_id = f.Many2one("hr.employee", string="الموظف", required=True)
    check_in = f.DateTime(string="الحضور")
    check_out = f.DateTime(string="الانصراف")
    worked_hours = f.Float(string="ساعات العمل", default=0.0)
    date = f.Date(string="التاريخ")
    _order = "id desc"

    @classmethod
    def create(cls, vals):
        if not vals.get("date"):
            vals["date"] = datetime.date.today().isoformat()
        return super().create(vals)


class HrLeave(BaseModel):
    _name = "hr.leave"
    _description = "طلب إجازة"
    name = f.Char(string="السبب", required=True)
    employee_id = f.Many2one("hr.employee", string="الموظف", required=True)
    leave_type = f.Selection(
        [("annual", "سنوية"), ("sick", "مرضية"),
         ("unpaid", "بدون راتب"), ("emergency", "طارئة")],
        string="النوع", default="annual")
    date_from = f.Date(string="من", required=True)
    date_to = f.Date(string="إلى", required=True)
    days = f.Float(string="عدد الأيام", default=0.0)
    state = f.Selection(
        [("draft", "مسودة"), ("confirm", "موافقة"), ("done", "معتمدة"), ("cancel", "مرفوضة")],
        string="الحالة", default="draft")
    _order = "id desc"

    @classmethod
    def action_confirm(cls, oid):
        cls.write(oid, {"state": "confirm"})
        return True

    @classmethod
    def action_done(cls, oid):
        cls.write(oid, {"state": "done"})
        return True


class HrPayslip(BaseModel):
    _name = "hr.payslip"
    _description = "قسيمة الراتب"
    name = f.Char(string="الرقم", readonly=True)
    employee_id = f.Many2one("hr.employee", string="الموظف", required=True)
    date_from = f.Date(string="من")
    date_to = f.Date(string="إلى")
    basic = f.Float(string="الراتب الأساسي", default=0.0)
    allowances = f.Float(string="البدلات", default=0.0)
    deductions = f.Float(string="الاستقطاعات", default=0.0)
    net = f.Float(string="الصافي", default=0.0)
    state = f.Selection(
        [("draft", "مسودة"), ("done", "معتمدة")],
        string="الحالة", default="draft")
    _order = "id desc"

    @classmethod
    def _next_name(cls):
        return cls._next_ref("PAY/")

    @classmethod
    def create(cls, vals):
        if not vals.get("name"):
            vals["name"] = cls._next_name()
        if not vals.get("basic") and vals.get("employee_id"):
            emp = registry.get("hr.employee").read(vals["employee_id"], load=False)[0]
            vals["basic"] = emp["salary"] or 0.0
        vals["net"] = (vals.get("basic", 0) or 0) + (vals.get("allowances", 0) or 0) - (vals.get("deductions", 0) or 0)
        return super().create(vals)

    @classmethod
    def action_done(cls, oid):
        cls.write(oid, {"state": "done"})
        return True


def setup():
    if not HrDepartment.search([], limit=1):
        HrDepartment.create({"name": "المطبخ"})
        HrDepartment.create({"name": "الخدمة"})
        HrDepartment.create({"name": "الإدارة"})
    if not HrEmployee.search([], limit=1):
        HrEmployee.create({"name": "أحمد علي", "job_title": "شيف",
            "department_id": HrDepartment.search([("name", "=", "المطبخ")], limit=1)[0],
            "salary": 8000.0, "hire_date": "2023-01-01"})
        HrEmployee.create({"name": "محمد حسن", "job_title": "كابتن",
            "department_id": HrDepartment.search([("name", "=", "الخدمة")], limit=1)[0],
            "salary": 6000.0, "hire_date": "2023-06-01"})


class MrpTimesheet(BaseModel):
    """Actual labor hours logged against a work order (سجل ساعات العمل)."""
    _name = "mrp.timesheet"
    _description = "سجل ساعات العمل"
    production_id = f.Many2one("mrp.production", string="أمر الإنتاج", required=True)
    workorder_id = f.Many2one("mrp.workorder", string="أمر التشغيل")
    user_id = f.Many2one("res.users", string="الموظف")
    workcenter_id = f.Many2one("mrp.workcenter", string="مركز العمل")
    hours = f.Float(string="الساعات", default=0.0)
    date = f.Date(string="التاريخ")
    _order = "id"

