"""Quality module (الجودة): control points and inspections."""
import datetime
from erp.orm import BaseModel, registry
from erp import fields as f

manifest = {
    "name": "الجودة",
    "depends": ["mrp"],
}


class QualityCheck(BaseModel):
    """A quality control point (نقطة فحص جودة)."""
    _name = "quality.check"
    _description = "نقطة فحص الجودة"
    name = f.Char(string="الاسم", required=True)
    product_id = f.Many2one("product.product", string="المنتج")
    bom_id = f.Many2one("mrp.bom", string="قائمة المواد")
    test_type = f.Selection(
        [("pass", "نجاح/فشل"), ("measure", "قياس")],
        string="النوع", default="pass")
    min_value = f.Float(string="الحد الأدنى", default=0.0)
    max_value = f.Float(string="الحد الأعلى", default=0.0)
    active = f.Boolean(string="نشط", default=True)
    _order = "name"

class QualityInspection(BaseModel):
    """A quality inspection result for a production order (فحص جودة)."""
    _name = "quality.inspection"
    _description = "نتيجة فحص الجودة"
    name = f.Char(string="المرجع", readonly=True)
    production_id = f.Many2one("mrp.production", string="أمر الإنتاج", required=True)
    check_id = f.Many2one("quality.check", string="نقطة الفحص", required=True)
    measured = f.Float(string="القياس", default=0.0)
    result = f.Selection(
        [("pass", "ناجح"), ("fail", "فاشل")],
        string="النتيجة", default="pass")
    date = f.Date(string="التاريخ")
    _order = "id desc"

    @classmethod
    def create(cls, vals):
        if not vals.get("name"):
            vals["name"] = cls._next_ref("QC/")
        if not vals.get("date"):
            vals["date"] = datetime.date.today().isoformat()
        return super().create(vals)

    @classmethod
    def evaluate(cls, oid):
        """Auto pass/fail based on the check's min/max for measure type."""
        ins = cls.read(oid, load=False)[0]
        chk = registry.get("quality.check").read(ins["check_id"], load=False)[0]
        if chk["test_type"] == "measure":
            v = ins["measured"] or 0
            ok = (v >= (chk["min_value"] or 0)) and (v <= (chk["max_value"] or 0))
            cls.write(oid, {"result": "pass" if ok else "fail"})
        return cls.read(oid, load=False)[0]["result"]
