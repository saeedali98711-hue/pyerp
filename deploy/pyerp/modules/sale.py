"""Sales module: quotations, sales orders, order lines, invoicing."""
import datetime
from erp.orm import BaseModel, registry
from erp import fields as f

manifest = {
    "name": "المبيعات",
    "depends": ["account"],
}


class SaleOrderLine(BaseModel):
    _name = "sale.order.line"
    _description = "سطر أمر البيع"
    order_id = f.Many2one("sale.order", string="الأمر", required=True)
    product_id = f.Many2one("product.product", string="المنتج", required=True)
    name = f.Char(string="الوصف")
    product_uom_qty = f.Float(string="الكمية", default=1.0)
    price_unit = f.Float(string="سعر الوحدة", default=0.0)
    tax_id = f.Many2one("account.tax", string="الضريبة")
    discount = f.Float(string="الخصم (%)", default=0.0)
    price_subtotal = f.Float(string="المجموع الفرعي", default=0.0)
    price_tax = f.Float(string="الضريبة", default=0.0)
    price_total = f.Float(string="الإجمالي", default=0.0)
    qty_invoiced = f.Float(string="المفوتر", default=0.0)
    qty_delivered = f.Float(string="المشحون", default=0.0)
    _order = "id"

    @classmethod
    def create(cls, vals):
        if not vals.get("price_unit") and vals.get("order_id") and vals.get("product_id"):
            order = registry.get("sale.order").read(vals["order_id"], load=False)[0]
            price = registry.get("product.pricelist").price_for(
                order["pricelist_id"], vals["product_id"], vals.get("product_uom_qty", 1.0))
            if price is not None:
                vals["price_unit"] = price
        return super().create(vals)


class SaleOrder(BaseModel):
    _name = "sale.order"
    _description = "أمر البيع"
    name = f.Char(string="رقم الأمر", readonly=True)
    partner_id = f.Many2one("res.partner", string="العميل", required=True)
    date_order = f.Date(string="تاريخ الأمر")
    company_id = f.Many2one("res.company", string="الشركة")
    branch_id = f.Many2one("res.branch", string="الفرع")
    currency_id = f.Many2one("res.currency", string="العملة")
    pricelist_id = f.Many2one("product.pricelist", string="قائمة الأسعار")
    state = f.Selection(
        [("draft", "عرض سعر"), ("sent", "تم الإرسال"),
         ("sale", "أمر بيع مؤكد"), ("done", "مغلق"), ("cancel", "ملغى")],
        string="الحالة", default="draft")
    amount_untaxed = f.Float(string="المبلغ قبل الضريبة", default=0.0)
    amount_tax = f.Float(string="الضرائب", default=0.0)
    amount_total = f.Float(string="الإجمالي", default=0.0)
    invoice_id = f.Many2one("account.move", string="الفاتورة")
    delivery_id = f.Many2one("stock.picking", string="إذن الشحن")
    invoice_status = f.Selection(
        [("no", "لا يوجد"), ("to_invoice", "قيد الفوترة"),
         ("invoiced", "مفوتر بالكامل")],
        string="حالة الفاتورة", default="no")
    note = f.Text(string="الشروط والأحكام")
    line_ids = f.One2many("sale.order.line", "order_id", string="سطور الأمر")
    _order = "id desc"

    # ----- actions -----
    @classmethod
    def _next_name(cls):
        return cls._next_ref("S")

    @classmethod
    def create(cls, vals):
        if not vals.get("name"):
            vals["name"] = cls._next_name()
        if not vals.get("date_order"):
            vals["date_order"] = datetime.date.today().isoformat()
        if "company_id" not in vals or not vals.get("company_id"):
            c = registry.get("res.company").search([], limit=1)
            vals["company_id"] = c[0] if c else None
        if not vals.get("currency_id"):
            cur = registry.get("res.currency").search([("name", "=", "دولار أمريكي")], limit=1)
            vals["currency_id"] = cur[0] if cur else None
        return super().create(vals)

    @classmethod
    def _recompute(cls, oid):
        order = cls.read(oid)[0]
        lines = registry.get("sale.order.line").search(
            [("order_id", "=", oid)], order="id")
        untaxed = tax = 0.0
        for lid in lines:
            ln = registry.get("sale.order.line").read(lid, load=False)[0]
            sub = ln["price_unit"] * ln["product_uom_qty"]
            sub = sub - (sub * (ln["discount"] or 0) / 100.0)
            tx = 0.0
            if ln["tax_id"]:
                t = registry.get("account.tax").read(ln["tax_id"], load=False)[0]
                tx = sub * (t["amount"] or 0) / 100.0
            registry.get("sale.order.line").write(lid, {
                "price_subtotal": round(sub, 2),
                "price_tax": round(tx, 2),
                "price_total": round(sub + tx, 2),
            })
            untaxed += sub
            tax += tx
        cls.write(oid, {
            "amount_untaxed": round(untaxed, 2),
            "amount_tax": round(tax, 2),
            "amount_total": round(untaxed + tax, 2),
        })

    @classmethod
    def action_confirm(cls, oid):
        cls.write(oid, {"state": "sale", "invoice_status": "to_invoice"})
        cls.action_create_delivery(oid)
        return True

    @classmethod
    def action_cancel(cls, oid):
        cls.write(oid, {"state": "cancel"})
        return True

    @classmethod
    def recompute(cls, oid):
        cls._recompute(oid)
        return True

    @classmethod
    def action_create_delivery(cls, oid):
        """Create an outgoing shipment (إذن شحن) from this order."""
        order = cls.read(oid)[0]
        if order["state"] not in ("sale", "done"):
            raise ValueError("Order must be confirmed first")
        if order["delivery_id"]:
            return order["delivery_id"]
        Picking = registry.get("stock.picking")
        Move = registry.get("stock.move")
        pk = Picking.create({
            "partner_id": order["partner_id"],
            "picking_type": "outgoing",
            "origin": order["name"],
        })
        internal = registry.get("stock.location").search([("usage", "=", "internal")], limit=1)
        customer = registry.get("stock.location").search([("usage", "=", "customer")], limit=1)
        for lid in registry.get("sale.order.line").search([("order_id", "=", oid)]):
            ln = registry.get("sale.order.line").read(lid, load=False)[0]
            Move.create({
                "picking_id": pk,
                "product_id": ln["product_id"],
                "product_uom_qty": ln["product_uom_qty"],
                "price_unit": ln["price_unit"],
                "location_id": internal[0] if internal else None,
                "location_dest_id": customer[0] if customer else None,
                "name": f"شحن {order['name']}",
            })
        cls.write(oid, {"delivery_id": pk})
        return pk

    @classmethod
    def _ensure_infra(cls):
        j = registry.get("account.journal")
        if not j.search([("type", "=", "sale")]):
            j.create({"name": "مبيعات", "code": "SALE", "type": "sale"})
        a = registry.get("account.account")
        for code, name in (("1200", "ذمم العملاء"),
                           ("4000", "المبيعات"),
                           ("2100", "ضريبة مستحقة")):
            if not a.search([("code", "=", code)]):
                a.create({"code": code, "name": name})

    @classmethod
    def action_create_invoice(cls, oid, line_qtys=None):
        cls._ensure_infra()
        """Create an invoice for remaining (or specified) quantities.

        line_qtys: optional dict {line_id: qty} for partial invoicing.
        """
        order = cls.read(oid)[0]
        if order["state"] not in ("sale", "done"):
            raise ValueError("Order must be confirmed before invoicing")
        AccMove = registry.get("account.move")
        AccMoveLine = registry.get("account.move.line")
        journal = registry.get("account.journal").search([("type", "=", "sale")], limit=1)
        ar = registry.get("account.account").search([("code", "=", "1200")], limit=1)
        sales = registry.get("account.account").search([("code", "=", "4000")], limit=1)
        tax_acc = registry.get("account.account").search([("code", "=", "2100")], limit=1)

        # determine quantities to invoice per line
        to_invoice = []  # (line rec, qty)
        for lid in registry.get("sale.order.line").search([("order_id", "=", oid)]):
            ln = registry.get("sale.order.line").read(lid, load=False)[0]
            remaining = (ln["product_uom_qty"] or 0) - (ln["qty_invoiced"] or 0)
            if line_qtys and lid in line_qtys:
                q = min(line_qtys[lid], remaining)
            else:
                q = remaining
            if q > 0:
                to_invoice.append((ln, q))
        if not to_invoice:
            raise ValueError("No remaining quantity to invoice")

        total = 0.0
        for ln, q in to_invoice:
            sub = ln["price_unit"] * q * (1 - (ln["discount"] or 0) / 100.0)
            tx = 0.0
            if ln["tax_id"]:
                t = registry.get("account.tax").read(ln["tax_id"], load=False)[0]
                tx = sub * (t["amount"] or 0) / 100.0
            total += sub + tx

        inv_id = AccMove.create({
            "name": cls._next_name().replace("S", "INV"),
            "journal_id": journal[0] if journal else None,
            "partner_id": order["partner_id"],
            "date": datetime.date.today().isoformat(),
            "ref": order["name"], "state": "posted", "amount_total": round(total, 2),
        })
        for ln, q in to_invoice:
            sub = ln["price_unit"] * q * (1 - (ln["discount"] or 0) / 100.0)
            tx = 0.0
            if ln["tax_id"]:
                t = registry.get("account.tax").read(ln["tax_id"], load=False)[0]
                tx = sub * (t["amount"] or 0) / 100.0
            if sales:
                AccMoveLine.create({"move_id": inv_id, "account_id": sales[0],
                    "partner_id": order["partner_id"], "name": ln["name"] or "بضاعة",
                    "credit": round(sub, 2)})
            if tx and tax_acc:
                AccMoveLine.create({"move_id": inv_id, "account_id": tax_acc[0],
                    "partner_id": order["partner_id"], "name": "ضريبة", "credit": round(tx, 2)})
            registry.get("sale.order.line").write(
                ln["id"], {"qty_invoiced": (ln["qty_invoiced"] or 0) + q})
        if ar:
            AccMoveLine.create({"move_id": inv_id, "account_id": ar[0],
                "partner_id": order["partner_id"], "name": "فاتورة", "debit": round(total, 2)})

        # update invoice status
        o = cls.read(oid, load=False)[0]
        fully = all(
            (registry.get("sale.order.line").read(l, load=False)[0]["qty_invoiced"] or 0)
            >= (registry.get("sale.order.line").read(l, load=False)[0]["product_uom_qty"] or 0)
            for l in registry.get("sale.order.line").search([("order_id", "=", oid)]))
        cls.write(oid, {"invoice_id": inv_id,
                        "invoice_status": "invoiced" if fully else "to_invoice",
                        "state": "done" if fully else o["state"]})
        registry.get("res.partner").update_stats(order["partner_id"])
        return inv_id

    @classmethod
    def action_register_payment(cls, oid, amount=None):
        """Register an inbound payment against the order's invoice."""
        order = cls.read(oid)[0]
        if not order["invoice_id"]:
            raise ValueError("No invoice to pay")
        if amount is None:
            amount = order["amount_total"]
        journal = registry.get("account.journal").search([("type", "=", "cash")], limit=1) \
            or registry.get("account.journal").search([], limit=1)
        pay = registry.get("account.payment").create({
            "name": cls._next_name().replace("S", "PAY"),
            "partner_id": order["partner_id"],
            "journal_id": journal[0] if journal else None,
            "date": datetime.date.today().isoformat(),
            "amount": amount, "payment_type": "inbound", "state": "posted",
        })
        return pay