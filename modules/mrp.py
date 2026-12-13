"""Production module (الإنتاج).

Models:
  - mrp.workcenter       مركز العمل
  - mrp.bom              قائمة المواد (BOM)
  - mrp.bom.line         بند المادة
  - mrp.production       أمر الإنتاج
  - mrp.production.line  مكونات أمر الإنتاج
"""
import datetime
from erp.orm import BaseModel, registry
from erp import fields as f

manifest = {
    "name": "الإنتاج",
    "depends": ["stock"],
}


class MrpWorkcenter(BaseModel):
    _name = "mrp.workcenter"
    _description = "مركز العمل"
    name = f.Char(string="الاسم", required=True)
    code = f.Char(string="الرمز")
    labor_cost_per_hour = f.Float(string="تكلفة العمالة/ساعة", default=0.0)
    machine_cost_per_hour = f.Float(string="تكلفة التشغيل/ساعة", default=0.0)
    capacity = f.Float(string="الطاقة (وحدة/ساعة)", default=1.0)
    active = f.Boolean(string="نشط", default=True)
    _order = "name"

    @classmethod
    def cost_per_unit(cls, wc_id):
        wc = cls.read(wc_id, load=False)[0]
        cap = wc["capacity"] or 1.0
        return ((wc["labor_cost_per_hour"] or 0) + (wc["machine_cost_per_hour"] or 0)) / cap


class MrpBomLine(BaseModel):
    _name = "mrp.bom.line"
    _description = "بند قائمة المواد"
    bom_id = f.Many2one("mrp.bom", string="قائمة المواد", required=True)
    product_id = f.Many2one("product.product", string="المكوّن", required=True)
    quantity = f.Float(string="الكمية", default=0.0)
    scrap_factor = f.Float(string="نسبة الهدر (%)", default=0.0)
    lot_id = f.Many2one("stock.lot", string="الدفعة المطلوبة")
    _order = "id"


class MrpBom(BaseModel):
    """Bill of Materials: a finished product made from components."""
    _name = "mrp.bom"
    _description = "قائمة المواد (BOM)"
    name = f.Char(string="الاسم", required=True)
    product_id = f.Many2one("product.product", string="المنتج النهائي", required=True)
    version = f.Char(string="الإصدار", default="1.0")
    bom_type = f.Selection(
        [("normal", "عادي"), ("kit", "تجميع (Kit)")],
        string="النوع", default="normal")
    alt_bom_id = f.Many2one("mrp.bom", string="BOM البديل")
    quantity = f.Float(string="كمية الإنتاج", default=1.0)
    uom_id = f.Many2one("product.uom", string="وحدة القياس")
    workcenter_id = f.Many2one("mrp.workcenter", string="مركز العمل")
    cycle_time = f.Float(string="زمن الدورة (دقيقة)", default=0.0)
    total_cost = f.Float(string="التكلفة الإجمالية", default=0.0)
    active = f.Boolean(string="نشط", default=True)
    notes = f.Text(string="ملاحظات")
    line_ids = f.One2many("mrp.bom.line", "bom_id", string="المكوّنات")
    _order = "name"

    @classmethod
    def recompute_cost(cls, oid):
        """Delegate BOM pricing to the costing module."""
        return registry.get("cost.analysis").price_bom(oid)


class MrpProductionLine(BaseModel):
    _name = "mrp.production.line"
    _description = "مكوّن أمر الإنتاج"
    production_id = f.Many2one("mrp.production", string="أمر الإنتاج", required=True)
    product_id = f.Many2one("product.product", string="المكوّن", required=True)
    quantity = f.Float(string="الكمية", default=0.0)
    lot_id = f.Many2one("stock.lot", string="الدفعة")
    _order = "id"


class MrpRoutingStep(BaseModel):
    """A manufacturing step in the routing (عمليات التصنيع)."""
    _name = "mrp.routing.step"
    _description = "خطوة تصنيع"
    routing_id = f.Many2one("mrp.bom", string="قائمة المواد", required=True)
    name = f.Char(string="الاسم", required=True)
    workcenter_id = f.Many2one("mrp.workcenter", string="مركز العمل")
    duration = f.Float(string="المدة (دقيقة)", default=0.0)
    sequence = f.Integer(string="التسلسل", default=1)
    instructions = f.Text(string="التعليمات")
    _order = "sequence"


class MrpWorkorder(BaseModel):
    """A work order generated from a routing step for a production order."""
    _name = "mrp.workorder"
    _description = "أمر تشغيل"
    production_id = f.Many2one("mrp.production", string="أمر الإنتاج", required=True)
    name = f.Char(string="الاسم", required=True)
    workcenter_id = f.Many2one("mrp.workcenter", string="مركز العمل")
    duration = f.Float(string="المدة (دقيقة)", default=0.0)
    sequence = f.Integer(string="التسلسل", default=1)
    assigned_user = f.Many2one("res.users", string="المكلّف")
    state = f.Selection(
        [("pending", "انتظار"), ("in_progress", "جارٍ"), ("done", "مكتمل")],
        string="الحالة", default="pending")
    _order = "sequence"

    @classmethod
    def action_start(cls, oid):
        cls.write(oid, {"state": "in_progress"})
        return True

    @classmethod
    def action_done(cls, oid):
        cls.write(oid, {"state": "done"})
        return True


class MrpProduction(BaseModel):
    """Production order: consume components, produce finished good."""
    _name = "mrp.production"
    _description = "أمر الإنتاج"
    name = f.Char(string="المرجع", readonly=True)
    product_id = f.Many2one("product.product", string="المنتج", required=True)
    bom_id = f.Many2one("mrp.bom", string="قائمة المواد")
    quantity = f.Float(string="الكمية", default=1.0)
    lot_id = f.Many2one("stock.lot", string="دفعة المنتج النهائي")
    workcenter_id = f.Many2one("mrp.workcenter", string="مركز العمل")
    branch_id = f.Many2one("res.branch", string="الفرع")
    date_start = f.Date(string="تاريخ البدء")
    date_done = f.Date(string="تاريخ الانتهاء")
    state = f.Selection(
         [("draft", "مسودة"), ("confirmed", "مؤكد"),
          ("in_progress", "جارٍ"), ("done", "مكتمل"), ("cancel", "ملغى")],
        string="الحالة", default="draft")
    quality_state = f.Selection(
        [("none", "لا فحص"), ("passed", "ناجح"), ("failed", "فاشل")],
        string="حالة الجودة", default="none")
    note = f.Text(string="ملاحظات")
    line_ids = f.One2many("mrp.production.line", "production_id", string="المكوّنات")
    _order = "id desc"

    @classmethod
    def _next_name(cls):
        return cls._next_ref("MO/")

    @classmethod
    def create(cls, vals):
        if not vals.get("name"):
            vals["name"] = cls._next_name()
        if not vals.get("date_start"):
            vals["date_start"] = datetime.date.today().isoformat()
        return super().create(vals)

    @classmethod
    def action_confirm(cls, oid):
        """Explode BOM into component lines (with scrap), create work orders."""
        mo = cls.read(oid)[0]
        if mo.get("state") in ("done", "cancel"):
            raise ValueError("لا يمكن تأكيد أمر إنتاج مكتمل أو ملغي.")
        Line = registry.get("mrp.production.line")
        old = Line.search([("production_id", "=", oid)])
        if old:
            Line.unlink(old)
        oldwo = registry.get("mrp.workorder").search([("production_id", "=", oid)])
        if oldwo:
            registry.get("mrp.workorder").unlink(oldwo)
        if mo["bom_id"]:
            for lid in registry.get("mrp.bom.line").search([("bom_id", "=", mo["bom_id"])]):
                bl = registry.get("mrp.bom.line").read(lid, load=False)[0]
                base = (bl["quantity"] or 0) * (mo["quantity"] or 1)
                scrap = base * ((bl["scrap_factor"] or 0) / 100.0)
                q = base + scrap
                Line.create({"production_id": oid, "product_id": bl["product_id"],
                             "quantity": round(q, 3), "lot_id": bl["lot_id"]})
            # create work orders from the routing steps
            steps = registry.get("mrp.routing.step").search(
                [("routing_id", "=", mo["bom_id"])], order="sequence")
            for st in steps:
                s = registry.get("mrp.routing.step").read(st, load=False)[0]
                registry.get("mrp.workorder").create({
                    "production_id": oid, "name": s["name"],
                    "workcenter_id": s["workcenter_id"],
                    "duration": s["duration"], "sequence": s["sequence"],
                })
            # create quality inspections from the check points
            qdomain = [("active", "=", True)]
            if mo["bom_id"]:
                qdomain = [("active", "=", True), ("bom_id", "=", mo["bom_id"])]
            for qc in registry.get("quality.check").search(qdomain):
                registry.get("quality.inspection").create({
                    "production_id": oid, "check_id": qc, "result": "pass"})
        cls.write(oid, {"state": "confirmed"})
        return True

    @classmethod
    def action_start(cls, oid):
        cls.write(oid, {"state": "in_progress"})
        for wo in registry.get("mrp.workorder").search([("production_id", "=", oid)]):
            registry.get("mrp.workorder").write(wo, {"state": "in_progress"})
        return True

    @classmethod
    def action_done(cls, oid):
        """Consume components from stock (by lot) and produce the finished good."""
        mo = cls.read(oid)[0]
        if mo.get("state") in ("done", "cancel"):
            raise ValueError("تم إنهاء أو إلغاء أمر الإنتاج من قبل — لا يمكن تنفيذه مرة أخرى.")
        from modules.stock import _adjust_quant, _main_location_id
        loc = _main_location_id()
        mat_cost = 0.0
        for lid in registry.get("mrp.production.line").search([("production_id", "=", oid)]):
            ln = registry.get("mrp.production.line").read(lid, load=False)[0]
            comp = registry.get("product.product").read(ln["product_id"], load=False)[0]
            unit = comp.get("avg_cost") or comp.get("standard_price") or 0.0
            mat_cost += (ln["quantity"] or 0.0) * unit
            _adjust_quant(ln["product_id"], ln["lot_id"], loc,
                          -(ln["quantity"] or 0), unit, mo["name"])
        lot_id = mo.get("lot_id")
        if not lot_id:
            Lot = registry.get("stock.lot")
            found = Lot.search([("name", "=", mo["name"]),
                                ("product_id", "=", mo["product_id"])], limit=1)
            if found:
                lot_id = found[0]
            else:
                prod = registry.get("product.product").read(mo["product_id"], load=False)[0]
                exp = None
                if prod.get("shelf_days"):
                    exp = (datetime.date.today() +
                           datetime.timedelta(days=prod["shelf_days"])).isoformat()
                lot_id = Lot.create({
                    "name": mo["name"], "product_id": mo["product_id"],
                    "production_date": datetime.date.today().isoformat(),
                    "expiration_date": exp})
        mo_qty = mo["quantity"] or 0.0
        _adjust_quant(mo["product_id"], lot_id, loc, mo_qty,
                      (mat_cost / mo_qty) if mo_qty else 0.0, mo["name"])
        for wo in registry.get("mrp.workorder").search([("production_id", "=", oid)]):
            registry.get("mrp.workorder").write(wo, {"state": "done"})
        cls.write(oid, {"state": "done", "lot_id": lot_id,
                        "date_done": datetime.date.today().isoformat()})
        cls._sync_quality(oid)
        return True

    @classmethod
    def _sync_quality(cls, oid):
        """Aggregate inspection results into the order's quality state."""
        insp = registry.get("quality.inspection").search([("production_id", "=", oid)])
        if not insp:
            return
        failed = any(
            registry.get("quality.inspection").read(i, load=False)[0]["result"] == "fail"
            for i in insp)
        cls.write(oid, {"quality_state": "failed" if failed else "passed"})

    @classmethod
    def action_cancel(cls, oid):
        cls.write(oid, {"state": "cancel"})
        return True

    @classmethod
    def action_post_cost(cls, oid):
        """Post the production cost to accounting (via cost.analysis)."""
        return registry.get("cost.analysis").post_entry(oid)

    @classmethod
    def action_create_issue(cls, oid):
        """Create a production issue picking (صرف مواد للإنتاج) from the MO lines."""
        mo = cls.read(oid)[0]
        P = registry.get("stock.picking")
        pk = P.create({"picking_type": "production",
                       "origin": mo.get("name") or "MO",
                       "partner_id": mo.get("partner_id")})
        for lid in registry.get("mrp.production.line").search([("production_id", "=", oid)]):
            ln = registry.get("mrp.production.line").read(lid, load=False)[0]
            registry.get("stock.move").create({
                "picking_id": pk, "product_id": ln["product_id"],
                "product_uom_qty": ln["quantity"] or 0,
                "product_lot_id": ln.get("lot_id"),
                "uom_id": ln.get("uom_id"),
            })
        return pk

    @classmethod
    def plan(cls):
        """Auto-plan: create draft MOs for products below their reordering min
        at the rule's own location (branch carried from the rule warehouse)."""
        from modules.stock import _qty_at_location
        created = []
        for rid in registry.get("stock.reordering.rule").search([("active", "=", True)]):
            rule = registry.get("stock.reordering.rule").read(rid, load=False)[0]
            prod = registry.get("product.product").read(rule["product_id"], load=False)[0]
            on_hand = _qty_at_location(rule["product_id"], rule["location_id"]) \
                if rule.get("location_id") else (prod["qty_available"] or 0.0)
            if on_hand < (rule["product_min_qty"] or 0.0):
                bom = registry.get("mrp.bom").search(
                    [("product_id", "=", rule["product_id"])], limit=1)
                qty = (rule["product_max_qty"] or 0.0) - on_hand
                branch_id = None
                if rule.get("warehouse_id"):
                    wh = registry.get("stock.warehouse").read(
                        rule["warehouse_id"], load=False)
                    if wh:
                        branch_id = wh[0].get("branch_id")
                mo = cls.create({"product_id": rule["product_id"],
                                 "bom_id": bom[0] if bom else None,
                                 "quantity": round(qty, 2),
                                 "branch_id": branch_id,
                                 "workcenter_id": None})
                created.append(mo)
        return created


def _adjust(product_id, location_id, delta, lot_id=None):
    if not location_id:
        return
    Quant = registry.get("stock.quant")
    domain = [("product_id", "=", product_id), ("location_id", "=", location_id)]
    if lot_id:
        domain.append(("product_lot_id", "=", lot_id))
    existing = Quant.search(domain, limit=1)
    if existing:
        q = Quant.read(existing[0], load=False)[0]
        Quant.write(existing[0], {"quantity": (q["quantity"] or 0) + delta})
    elif delta:
        Quant.create({"product_id": product_id, "product_lot_id": lot_id,
                      "location_id": location_id, "quantity": delta})
    internal = registry.get("stock.location").search([("usage", "=", "internal")])
    total = 0.0
    for q in Quant.search([("product_id", "=", product_id), ("location_id", "in", internal)]):
        total += Quant.read(q, load=False)[0]["quantity"] or 0
    registry.get("product.product").write(product_id, {"qty_available": total})


def setup():
    if not MrpWorkcenter.search([], limit=1):
        MrpWorkcenter.create({"name": "المطبخ الرئيسي", "code": "KIT",
            "labor_cost_per_hour": 25.0, "machine_cost_per_hour": 15.0, "capacity": 20.0})
        MrpWorkcenter.create({"name": "التجهيز", "code": "PREP",
            "labor_cost_per_hour": 20.0, "machine_cost_per_hour": 5.0, "capacity": 30.0})
    if not registry.get("mrp.bom").search([], limit=1):
        prod = registry.get("product.product").search([], limit=1)
        wc = MrpWorkcenter.search([], limit=1)
        if prod:
            bom = MrpBom.create({"name": "BOM-طبق رئيسي", "product_id": prod[0],
                "quantity": 10, "workcenter_id": wc[0] if wc else None, "cycle_time": 60})
            registry.get("mrp.bom.line").create({"bom_id": bom, "product_id": prod[0],
                "quantity": 1, "scrap_factor": 5.0})
            wc2 = MrpWorkcenter.search([("code", "=", "PREP")], limit=1)
            MrpRoutingStep.create({"routing_id": bom, "name": "التجهيز",
                "workcenter_id": wc2[0] if wc2 else (wc[0] if wc else None),
                "duration": 20, "sequence": 1})
            MrpRoutingStep.create({"routing_id": bom, "name": "الطهي",
                "workcenter_id": wc[0] if wc else None, "duration": 40, "sequence": 2})