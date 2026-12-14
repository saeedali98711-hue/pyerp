"""Point of Sale module: POS session, order, order lines, payment."""
import datetime
from erp.orm import BaseModel, registry
from erp import fields as f

manifest = {
    "name": "نقطة البيع",
    "depends": ["stock", "account"],
}


class PosConfig(BaseModel):
    _name = "pos.config"
    _description = "إعدادات نقطة البيع"
    name = f.Char(string="الاسم", required=True)
    journal_id = f.Many2one("account.journal", string="يومية الدفع")
    company_id = f.Many2one("res.company", string="الشركة")
    active = f.Boolean(string="نشط", default=True)
    _order = "name"
    touch_mode = f.Boolean(string="وضع اللمس", default=False)
    barcode_scanner = f.Boolean(string="قارئ باركود", default=False)
    receipt_printer = f.Boolean(string="طابعة إيصال", default=False)


class PosSession(BaseModel):
    _name = "pos.session"
    _description = "جلسة نقطة البيع"
    name = f.Char(string="الجلسة", readonly=True)
    config_id = f.Many2one("pos.config", string="نقطة البيع", required=True)
    user_id = f.Many2one("res.users", string="المسؤول")
    branch_id = f.Many2one("res.branch", string="الفرع")
    start_at = f.DateTime(string="تاريخ البدء")
    stop_at = f.DateTime(string="تاريخ الإغلاق")
    cash_count = f.Float(string="النقد المعدود", default=0.0)
    cash_expected = f.Float(string="النقد المتوقع", default=0.0)
    state = f.Selection(
        [("opened", "مفتوحة"), ("closed", "مغلقة")],
        string="الحالة", default="opened")
    _order = "id desc"

    @classmethod
    def _next_name(cls):
        return cls._next_ref("SES/")

    @classmethod
    def create(cls, vals):
        if not vals.get("name"):
            vals["name"] = cls._next_name()
        return super().create(vals)

    @classmethod
    def cash_moves(cls, oid):
        """Total cash payments in this session."""
        total = 0.0
        for o in registry.get("pos.order").search([("session_id", "=", oid)]):
            for p in registry.get("pos.payment").search(
                    [("order_id", "=", o), ("method", "=", "cash")]):
                total += registry.get("pos.payment").read(p, load=False)[0]["amount"] or 0
        return round(total, 2)

    @classmethod
    def action_close(cls, oid):
        expected = cls.cash_moves(oid)
        cls.write(oid, {"cash_expected": expected,
                        "state": "closed",
                        "stop_at": datetime.datetime.now().isoformat(timespec="seconds")})
        return True


class PosOrderLine(BaseModel):
    _name = "pos.order.line"
    _description = "سطر نقطة البيع"
    order_id = f.Many2one("pos.order", string="الطلب", required=True)
    product_id = f.Many2one("product.product", string="المنتج", required=True)
    qty = f.Float(string="الكمية", default=1.0)
    lot_id = f.Many2one("stock.lot", string="الدفعة/التشغيلة")
    price_unit = f.Float(string="سعر الوحدة", default=0.0)
    discount = f.Float(string="الخصم (%)", default=0.0)
    tax_id = f.Many2one("account.tax", string="الضريبة")
    price_subtotal = f.Float(string="المجموع الفرعي", default=0.0)
    price_tax = f.Float(string="الضريبة", default=0.0)
    price_total = f.Float(string="الإجمالي", default=0.0)
    _order = "id"


class PosPayment(BaseModel):
    """A payment line for a POS order (cash/card)."""
    _name = "pos.payment"
    _description = "دفعة نقطة البيع"
    order_id = f.Many2one("pos.order", string="الطلب", required=True)
    amount = f.Float(string="المبلغ", default=0.0)
    method = f.Selection(
        [("cash", "نقدي"), ("card", "بطاقة"), ("other", "أخرى")],
        string="الطريقة", default="cash")
    journal_id = f.Many2one("account.journal", string="اليومية")
    _order = "id"


class PosOrder(BaseModel):
    _name = "pos.order"
    _description = "طلب نقطة البيع"
    name = f.Char(string="رقم الطلب", readonly=True)
    session_id = f.Many2one("pos.session", string="الجلسة", required=True)
    partner_id = f.Many2one("res.partner", string="العميل")
    branch_id = f.Many2one("res.branch", string="الفرع")
    user_id = f.Many2one("res.users", string="المسؤول")
    date_order = f.DateTime(string="التاريخ")
    amount_untaxed = f.Float(string="قبل الضريبة", default=0.0)
    amount_tax = f.Float(string="الضريبة", default=0.0)
    amount_total = f.Float(string="الإجمالي", default=0.0)
    amount_paid = f.Float(string="المدفوع", default=0.0)
    refund_id = f.Many2one("pos.order", string="المرتجع الأصلي")
    state = f.Selection(
        [("draft", "مسودة"), ("paid", "مدفوع"), ("done", "مُرحّل"),
         ("cancel", "ملغى")],
        string="الحالة", default="draft")
    lines = f.One2many("pos.order.line", "order_id", string="السطور")
    payment_ids = f.One2many("pos.payment", "order_id", string="المدفوعات")
    _order = "id desc"

    @classmethod
    def _next_name(cls):
        return cls._next_ref("POS/")

    @classmethod
    def create(cls, vals):
        if not vals.get("name"):
            vals["name"] = cls._next_name()
        if not vals.get("date_order"):
            vals["date_order"] = datetime.datetime.now().isoformat(timespec="seconds")
        if vals.get("session_id"):
            sess = registry.get("pos.session").read(vals["session_id"], load=False)
            if sess and sess[0].get("branch_id"):
                vals["branch_id"] = sess[0]["branch_id"]
        return super().create(vals)

    @classmethod
    def recompute(cls, oid):
        untaxed = tax = 0.0
        for lid in registry.get("pos.order.line").search([("order_id", "=", oid)]):
            ln = registry.get("pos.order.line").read(lid, load=False)[0]
            sub = ln["qty"] * ln["price_unit"] * (1 - (ln["discount"] or 0) / 100.0)
            tx = 0.0
            if ln["tax_id"]:
                t = registry.get("account.tax").read(ln["tax_id"], load=False)[0]
                tx = sub * (t["amount"] or 0) / 100.0
            registry.get("pos.order.line").write(lid, {
                "price_subtotal": round(sub, 2), "price_tax": round(tx, 2),
                "price_total": round(sub + tx, 2)})
            untaxed += sub
            tax += tx
        cls.write(oid, {"amount_untaxed": round(untaxed, 2),
                        "amount_tax": round(tax, 2),
                        "amount_total": round(untaxed + tax, 2)})

    @classmethod
    def action_pay(cls, oid):
        """Pay the remaining amount in cash (creates a payment line)."""
        order = cls.read(oid)[0]
        remaining = (order["amount_total"] or 0) - (order["amount_paid"] or 0)
        if remaining <= 0:
            raise ValueError("الطلب مدفوع بالكامل")
        cfg = registry.get("pos.config").search([], limit=1)
        journal = None
        if cfg:
            journal = registry.get("pos.config").read(cfg[0], load=False)[0]["journal_id"]
        registry.get("pos.payment").create({
            "order_id": oid, "amount": remaining, "method": "cash", "journal_id": journal})
        cls.write(oid, {"amount_paid": order["amount_total"], "state": "paid"})
        return True

    @classmethod
    def action_refund(cls, oid):
        """Create a refund order mirroring the original (كميات سالبة)."""
        orig = cls.read(oid)[0]
        if orig["state"] != "done":
            raise ValueError("الطلب يجب أن يكون مُرحّلاً أولاً")
        ref = cls.create({"session_id": orig["session_id"],
                          "partner_id": orig["partner_id"], "refund_id": oid,
                          "branch_id": orig.get("branch_id")})
        for lid in registry.get("pos.order.line").search([("order_id", "=", oid)]):
            ln = registry.get("pos.order.line").read(lid, load=False)[0]
            registry.get("pos.order.line").create({
                "order_id": ref, "product_id": ln["product_id"], "lot_id": ln.get("lot_id"),
                "qty": -(ln["qty"] or 0), "price_unit": ln["price_unit"],
                "discount": ln["discount"], "tax_id": ln["tax_id"]})
        cls.recompute(ref)
        return ref

    @classmethod
    def _sale_location(cls, order):
        """Stock source for a POS sale: the branch's own location when the
        branch received goods there, otherwise the main warehouse."""
        branch_id = order.get("branch_id")
        if branch_id:
            wh = registry.get("stock.warehouse").search(
                [("branch_id", "=", branch_id)], limit=1)
            if wh:
                loc = registry.get("stock.location").search(
                    [("warehouse_id", "=", wh[0]), ("usage", "=", "internal")], limit=1)
                if loc:
                    return loc[0]
        from modules.stock import _main_location_id
        return _main_location_id()

    @classmethod
    def action_done(cls, oid):
        """Post: deduct stock and create the invoice/accounting entry."""
        order = cls.read(oid)[0]
        if order.get("state") in ("done", "cancel"):
            raise ValueError("تم ترحيل أو إلغاء هذا الطلب من قبل — لا يمكن تنفيذه مرة أخرى.")
        from modules.stock import _adjust_quant
        internal_id = cls._sale_location(order)
        internal = [internal_id] if internal_id else []
        for lid in registry.get("pos.order.line").search([("order_id", "=", oid)]):
            ln = registry.get("pos.order.line").read(lid, load=False)[0]
            q = ln["qty"] or 0
            prod = registry.get("product.product").read(ln["product_id"], load=False)[0]
            from erp.orm import registry as _r
            Quant = _r.get("stock.quant")
            lot_id = ln.get("lot_id")
            if not lot_id and prod.get("tracking") in ("lot", "serial") and internal:
                cands = []
                for qid in Quant.search([("product_id", "=", ln["product_id"]),
                                         ("location_id", "=", internal[0])]):
                    qr = Quant.read(qid, load=False)[0]
                    if qr.get("product_lot_id") and (qr["quantity"] or 0) > 0:
                        exp = _r.get("stock.lot").read(
                            qr["product_lot_id"], load=False)[0].get("expiration_date") or "9999"
                        cands.append((exp, qr["product_lot_id"]))
                if cands:
                    cands.sort(key=lambda x: x[0])
                    lot_id = cands[0][1]
                    registry.get("pos.order.line").write(lid, {"lot_id": lot_id})
            _adjust_quant(ln["product_id"], lot_id,
                          internal[0] if internal else None, -q,
                          prod.get("avg_cost") or 0.0, order["name"])
        cls.write(oid, {"state": "done"})
        cls._post_accounting(oid)
        return True

    @classmethod
    def _post_accounting(cls, oid):
        """Create a posted sales entry for the POS order and sync the partner."""
        order = cls.read(oid)[0]
        total = order["amount_total"] or 0
        if total == 0:
            return None
        is_refund = total < 0
        amt = abs(total)
        journal = registry.get("account.journal").search([("type", "=", "sale")], limit=1)
        ar = registry.get("account.account").search([("code", "=", "1000")], limit=1)
        sales = registry.get("account.account").search([("code", "=", "4000")], limit=1)
        mv = registry.get("account.move").create({
            "name": registry.get("account.move")._next_ref("POS/"),
            "journal_id": journal[0] if journal else None,
            "partner_id": order["partner_id"],
            "branch_id": order.get("branch_id"),
            "date": datetime.datetime.now().isoformat(timespec="seconds")[:10],
            "ref": order["name"], "state": "posted", "move_type": "out_refund" if is_refund else "out_invoice",
        })
        if ar:
            registry.get("account.move.line").create({"move_id": mv, "account_id": ar[0],
                "partner_id": order["partner_id"], "name": "نقدية",
                "debit": (0 if is_refund else round(amt, 2)),
                "credit": (round(amt, 2) if is_refund else 0)})
        if sales:
            registry.get("account.move.line").create({"move_id": mv, "account_id": sales[0],
                "partner_id": order["partner_id"], "name": "مبيعات",
                "credit": (0 if is_refund else round(amt, 2)),
                "debit": (round(amt, 2) if is_refund else 0)})
        if order["partner_id"]:
            registry.get("res.partner").update_stats(order["partner_id"])
        return mv


def setup():
    if not PosConfig.search([], limit=1):
        cash = registry.get("account.journal").search([("type", "=", "cash")], limit=1)
        company = registry.get("res.company").search([], limit=1)
        PosConfig.create({"name": "المتجر الرئيسي",
            "journal_id": cash[0] if cash else None,
            "company_id": company[0] if company else None})