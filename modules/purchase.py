"""Purchase module: requests for quotation, purchase orders, vendor bills."""
import datetime
from erp.orm import BaseModel, registry
from erp import fields as f

manifest = {
    "name": "المشتريات",
    "depends": ["account", "stock"],
}


class PurchasePricelistLine(BaseModel):
    _name = "purchase.pricelist.line"
    _description = "سطر قائمة أسعار المورد"
    pricelist_id = f.Many2one("purchase.pricelist", string="القائمة", required=True)
    product_id = f.Many2one("product.product", string="المنتج", required=True)
    price = f.Float(string="السعر", default=0.0)
    min_qty = f.Float(string="الحد الأدنى للكمية", default=0.0)
    _order = "product_id"


class PurchasePricelist(BaseModel):
    """Vendor pricelist: prices a supplier offers per product (قائمة أسعار المورد)."""
    _name = "purchase.pricelist"
    _description = "قائمة أسعار المورد"
    name = f.Char(string="الاسم", required=True)
    partner_id = f.Many2one("res.partner", string="المورد", required=True)
    currency_id = f.Many2one("res.currency", string="العملة")
    active = f.Boolean(string="نشط", default=True)
    line_ids = f.One2many("purchase.pricelist.line", "pricelist_id", string="الأسعار")
    _order = "name"

    @classmethod
    def price_for(cls, partner_id, product_id, qty=1.0):
        """Best matching price for a vendor+product at the given quantity."""
        best = None
        for lid in cls.search([("partner_id", "=", partner_id), ("active", "=", True)]):
            pl = cls.read(lid, load=False)[0]
            for line in registry.get("purchase.pricelist.line").search(
                    [("pricelist_id", "=", lid), ("product_id", "=", product_id)]):
                ln = registry.get("purchase.pricelist.line").read(line, load=False)[0]
                if qty >= (ln["min_qty"] or 0.0):
                    if best is None or ln["price"] < best:
                        best = ln["price"]
        return best


class PurchaseOrderLine(BaseModel):
    _name = "purchase.order.line"
    _description = "سطر أمر الشراء"
    order_id = f.Many2one("purchase.order", string="الأمر", required=True)
    product_id = f.Many2one("product.product", string="المنتج", required=True)
    name = f.Char(string="الوصف")
    product_qty = f.Float(string="الكمية", default=1.0)
    qty_received = f.Float(string="المستلم", default=0.0)
    qty_billed = f.Float(string="المفوتر", default=0.0)
    lot_id = f.Many2one("stock.lot", string="الدفعة (Lot)", string2="رقم الدفعة المستلمة")
    price_unit = f.Float(string="سعر الوحدة", default=0.0)
    discount = f.Float(string="الخصم (%)", default=0.0)
    tax_id = f.Many2one("account.tax", string="الضريبة")
    tax_ids = f.Many2many("account.tax", string="الضرائب")
    price_subtotal = f.Float(string="المجموع الفرعي", default=0.0)
    price_tax = f.Float(string="الضريبة", default=0.0)
    price_total = f.Float(string="الإجمالي", default=0.0)
    _order = "id"

    @classmethod
    def create(cls, vals):
        # auto-fill unit price from the vendor pricelist if not provided
        if not vals.get("price_unit") and vals.get("order_id") and vals.get("product_id"):
            order = registry.get("purchase.order").read(vals["order_id"], load=False)[0]
            price = registry.get("purchase.pricelist").price_for(
                order["partner_id"], vals["product_id"], vals.get("product_qty", 1.0))
            if price:
                vals["price_unit"] = price
        lid = super().create(vals)
        if vals.get("order_id"):
            registry.get("purchase.order")._recompute(vals["order_id"])
        return lid


class PurchaseOrder(BaseModel):
    _name = "purchase.order"
    _description = "أمر الشراء"
    name = f.Char(string="رقم الأمر", readonly=True)
    partner_id = f.Many2one("res.partner", string="المورد", required=True)
    date_order = f.Date(string="تاريخ الأمر")
    date_planned = f.Date(string="التاريخ المتوقع")
    company_id = f.Many2one("res.company", string="الشركة")
    branch_id = f.Many2one("res.branch", string="الفرع")
    user_id = f.Many2one("res.users", string="المسؤول")
    location_dest_id = f.Many2one("stock.location", string="موقع الاستلام")
    currency_id = f.Many2one("res.currency", string="العملة")
    state = f.Selection(
        [("draft", "طلب عرض سعر"), ("sent", "تم الإرسال"),
         ("purchase", "أمر شراء مؤكد"), ("done", "مغلق"),
         ("cancel", "ملغى")],
        string="الحالة", default="draft")
    amount_untaxed = f.Float(string="المبلغ قبل الضريبة", default=0.0)
    amount_tax = f.Float(string="الضرائب", default=0.0)
    amount_total = f.Float(string="الإجمالي", default=0.0)
    invoice_id = f.Many2one("account.move", string="فاتورة المورد")
    receipt_id = f.Many2one("stock.picking", string="إذن الاستلام")
    line_ids = f.One2many("purchase.order.line", "order_id", string="سطور الأمر")
    _order = "id desc"

    @classmethod
    def _next_name(cls):
        return cls._next_ref("P")

    @classmethod
    def create(cls, vals):
        if not vals.get("name"):
            vals["name"] = cls._next_name()
        if not vals.get("date_order"):
            vals["date_order"] = datetime.date.today().isoformat()
        if not vals.get("company_id"):
            c = registry.get("res.company").search([], limit=1)
            vals["company_id"] = c[0] if c else None
        if not vals.get("currency_id"):
            cur = registry.get("res.currency").search([("name", "=", "دولار أمريكي")], limit=1)
            vals["currency_id"] = cur[0] if cur else None
        return super().create(vals)

    @classmethod
    def _recompute(cls, oid):
        order = cls.read(oid, load=False)[0]
        lines = registry.get("purchase.order.line").search(
            [("order_id", "=", oid)], order="id")
        untaxed = tax = 0.0
        for lid in lines:
            ln = registry.get("purchase.order.line").read(lid, load=False)[0]
            sub = ln["price_unit"] * ln["product_qty"] * (1 - (ln["discount"] or 0) / 100.0)
            from modules.account import line_tax_amounts
            _tids = ln.get("tax_ids") or ([ln["tax_id"]] if ln.get("tax_id") else [])
            tx = sum(a for _i, _r, a in line_tax_amounts(order["partner_id"], _tids, sub))
            registry.get("purchase.order.line").write(lid, {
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
        cls.write(oid, {"state": "purchase"})
        cls._set_lead_time(oid)
        cls.action_create_receipt(oid)
        cls._recompute(oid)
        return True

    @classmethod
    def _set_lead_time(cls, oid):
        """Expected date = order date + max vendor lead time among lines."""
        order = cls.read(oid)[0]
        base = order["date_order"] or datetime.date.today().isoformat()
        max_lead = 0
        for lid in registry.get("purchase.order.line").search([("order_id", "=", oid)]):
            ln = registry.get("purchase.order.line").read(lid, load=False)[0]
            prod = registry.get("product.product").read(ln["product_id"], load=False)[0]
            max_lead = max(max_lead, prod["lead_time"] or 0)
        planned = (datetime.date.fromisoformat(base) +
                   datetime.timedelta(days=max_lead)).isoformat()
        cls.write(oid, {"date_planned": planned})
        return planned

    @classmethod
    def compare(cls, product_id=None):
        """RFQ comparison: prices across all vendors/orders (optionally per product)."""
        domain = [("state", "in", ["draft", "sent", "purchase"])]
        out = []
        for oid in cls.search(domain, order="id"):
            order = cls.read(oid, load=False)[0]
            vendor = registry.get("res.partner").read(order["partner_id"], load=False)[0]
            line_domain = [("order_id", "=", oid)]
            if product_id:
                line_domain.append(("product_id", "=", product_id))
            for lid in registry.get("purchase.order.line").search(line_domain):
                ln = registry.get("purchase.order.line").read(lid, load=False)[0]
                prod = registry.get("product.product").read(ln["product_id"], load=False)[0]
                out.append({
                    "product": prod["name"], "vendor": vendor["name"],
                    "order": order["name"], "quantity": ln["product_qty"],
                    "price": ln["price_unit"], "discount": ln["discount"],
                    "total": ln["price_total"], "date_planned": order["date_planned"],
                })
        out.sort(key=lambda x: (x["product"], x["price"]))
        return out

    @classmethod
    def recompute(cls, oid):
        cls._recompute(oid)
        return True

    @classmethod
    def action_cancel(cls, oid):
        cls.write(oid, {"state": "cancel"})
        return True

    @classmethod
    def action_create_receipt(cls, oid):
        """Create an incoming shipment (إذن استلام) from this order."""
        order = cls.read(oid)[0]
        if order["state"] not in ("purchase", "done"):
            raise ValueError("Order must be confirmed first")
        if order["receipt_id"]:
            return order["receipt_id"]
        Picking = registry.get("stock.picking")
        Move = registry.get("stock.move")
        pk = Picking.create({
            "partner_id": order["partner_id"],
            "picking_type": "incoming",
            "origin": order["name"],
            "branch_id": order.get("branch_id"),
            "location_dest_id": order.get("location_dest_id"),
        })
        sup = registry.get("stock.location").search([("usage", "=", "supplier")], limit=1)
        from modules.stock import _main_location_id
        dest_loc = order.get("location_dest_id") or _main_location_id()
        today = datetime.date.today().isoformat()
        for lid in registry.get("purchase.order.line").search([("order_id", "=", oid)]):
            ln = registry.get("purchase.order.line").read(lid, load=False)[0]
            mv = {
                "picking_id": pk,
                "product_id": ln["product_id"],
                "product_uom_qty": ln["product_qty"],
                "price_unit": ln["price_unit"],
                "location_id": sup[0] if sup else None,
                "location_dest_id": dest_loc,
                "name": f"استلام {order['name']}",
            }
            lot_id = ln.get("lot_id")
            if lot_id:
                mv["product_lot_id"] = lot_id
            else:
                prod = registry.get("product.product").read(ln["product_id"], load=False)[0]
                if prod.get("tracking") == "lot":
                    L = registry.get("stock.lot")
                    lname = "{}-{}-{}".format(order["name"], ln["product_id"], today.replace("-", ""))
                    found = L.search([("name", "=", lname)], limit=1)
                    if found:
                        lot_id = found[0]
                    else:
                        lot_id = L.create({
                            "name": lname,
                            "product_id": ln["product_id"],
                            "production_date": today,
                            "expiration_date": today,
                        })
                    mv["product_lot_id"] = lot_id
                    registry.get("purchase.order.line").write(lid, {"lot_id": lot_id})
            Move.create(mv)
        cls.write(oid, {"receipt_id": pk})
        return pk

    @classmethod
    def _ensure_infra(cls):
        j = registry.get("account.journal")
        if not j.search([("type", "=", "purchase")]):
            j.create({"name": "مشتريات", "code": "PUR", "type": "purchase"})
        a = registry.get("account.account")
        for code, name in (("2000", "ذمم الموردين"),
                           ("5000", "المشتريات")):
            if not a.search([("code", "=", code)]):
                a.create({"code": code, "name": name})

    @classmethod
    def _normalized_qtys(cls, line_qtys):
        wanted = {}
        for k, v in (line_qtys or {}).items():
            try:
                wanted[int(k)] = float(v)
            except (TypeError, ValueError):
                continue
        return wanted

    @classmethod
    def action_create_bill(cls, oid, line_qtys=None):
        """Create a vendor bill for received-but-unbilled quantities (3-way match).

        Only qty_received - qty_billed can be billed, optionally per line via
        line_qtys {line_id: qty} (capped at the received remainder). Repeated
        calls create additional partial bills; the order closes when every
        line is fully received and billed.
        """
        order = cls.read(oid)[0]
        if order["state"] not in ("purchase", "done"):
            raise ValueError("Order must be confirmed first")
        cls._ensure_infra()
        wanted = cls._normalized_qtys(line_qtys)
        to_bill = []
        for lid in registry.get("purchase.order.line").search([("order_id", "=", oid)]):
            ln = registry.get("purchase.order.line").read(lid, load=False)[0]
            remaining = (ln["qty_received"] or 0.0) - (ln["qty_billed"] or 0.0)
            q = min(wanted.get(lid, remaining), remaining)
            if q > 0:
                to_bill.append((ln, q))
        if not to_bill:
            raise ValueError("لا توجد كميات مستلمة غير مفوترة")
        AccMove = registry.get("account.move")
        AccMoveLine = registry.get("account.move.line")
        journal = registry.get("account.journal").search(
            [("type", "=", "purchase")], limit=1)
        from modules.account import company_account_id as _cac, line_tax_amounts as _lta
        _ap = _cac(order.get("company_id"), "payable_account_id", "2000")
        _exp = _cac(order.get("company_id"), "expense_account_id", "6000")
        _tax = _cac(order.get("company_id"), "tax_account_id", "2100")
        if _exp:
            _FP = registry.get("account.fiscal.position")
            if _FP:
                _mapped = _FP.map_account_for_partner(order["partner_id"], _exp)
                _exp = _mapped or _exp
        total = 0.0
        for ln, q in to_bill:
            sub = ln["price_unit"] * q * (1 - (ln["discount"] or 0) / 100.0)
            _tids = ln.get("tax_ids") or ([ln["tax_id"]] if ln.get("tax_id") else [])
            total += sub + sum(a for _i, _r, a in _lta(order["partner_id"], _tids, sub))
        bill_id = AccMove.create({
            "name": cls._next_name().replace("P", "BILL"),
            "journal_id": journal[0] if journal else None,
            "partner_id": order["partner_id"],
            "company_id": order.get("company_id"),
            "branch_id": order.get("branch_id"),
            "date": datetime.date.today().isoformat(),
            "ref": order["name"], "state": "posted", "move_type": "in_invoice",
        })
        for ln, q in to_bill:
            sub = ln["price_unit"] * q * (1 - (ln["discount"] or 0) / 100.0)
            _tids = ln.get("tax_ids") or ([ln["tax_id"]] if ln.get("tax_id") else [])
            if _exp:
                AccMoveLine.create({"move_id": bill_id, "account_id": _exp,
                    "partner_id": order["partner_id"], "name": ln["name"] or "بضاعة",
                    "product_id": ln.get("product_id"),
                    "debit": round(sub, 2)})
            for _tid, _trec, _tamt in _lta(order["partner_id"], _tids, sub):
                _tacc = _trec.get("account_id") or _tax
                if _tamt and _tacc:
                    AccMoveLine.create({"move_id": bill_id, "account_id": _tacc,
                        "partner_id": order["partner_id"], "name": "ضريبة",
                        "debit": _tamt})
            registry.get("purchase.order.line").write(
                ln["id"], {"qty_billed": round((ln["qty_billed"] or 0) + q, 4)})
        if _ap:
            AccMoveLine.create({"move_id": bill_id, "account_id": _ap,
                "partner_id": order["partner_id"], "name": "فاتورة مورد",
                "credit": round(total, 2)})
        fully = all(
            (lambda r: (r["qty_billed"] or 0) >= (r["product_qty"] or 0)
             and (r["qty_received"] or 0) >= (r["product_qty"] or 0))(
                registry.get("purchase.order.line").read(l, load=False)[0])
            for l in registry.get("purchase.order.line").search([("order_id", "=", oid)]))
        cls.write(oid, {"invoice_id": bill_id, "state": "done" if fully else order["state"]})
        registry.get("res.partner").update_stats(order["partner_id"])
        return bill_id

    @classmethod
    def action_create_credit_note(cls, oid, line_qtys=None):
        """Create a posted in_refund mirroring billed quantities (full or partial).

        Quantities are capped at qty_billed and qty_billed is decremented so
        the goods can be re-billed.
        """
        order = cls.read(oid)[0]
        if not order["invoice_id"]:
            raise ValueError("لا توجد فاتورة مورد لإصدار إشعار دائن عليها")
        AccMove = registry.get("account.move")
        orig = AccMove.read(order["invoice_id"], load=False)[0]
        if orig.get("state") != "posted" or orig.get("move_type") != "in_invoice":
            raise ValueError("يمكن إنشاء إشعار دائن من فاتورة مورد مرحّلة فقط")
        cls._ensure_infra()
        wanted = cls._normalized_qtys(line_qtys)
        to_refund = []
        for lid in registry.get("purchase.order.line").search([("order_id", "=", oid)]):
            ln = registry.get("purchase.order.line").read(lid, load=False)[0]
            billed = ln["qty_billed"] or 0.0
            q = min(wanted.get(lid, billed), billed)
            if q > 0:
                to_refund.append((ln, q))
        if not to_refund:
            raise ValueError("لا توجد كميات مفوترة لإصدار إشعار دائن بها")
        from modules.account import company_account_id as _cac, line_tax_amounts as _lta
        _ap = _cac(order.get("company_id"), "payable_account_id", "2000")
        _exp = _cac(order.get("company_id"), "expense_account_id", "6000")
        _tax = _cac(order.get("company_id"), "tax_account_id", "2100")
        if _exp:
            _FP = registry.get("account.fiscal.position")
            if _FP:
                _mapped = _FP.map_account_for_partner(order["partner_id"], _exp)
                _exp = _mapped or _exp
        total = 0.0
        for ln, q in to_refund:
            sub = ln["price_unit"] * q * (1 - (ln["discount"] or 0) / 100.0)
            _tids = ln.get("tax_ids") or ([ln["tax_id"]] if ln.get("tax_id") else [])
            total += sub + sum(a for _i, _r, a in _lta(order["partner_id"], _tids, sub))
        AccMoveLine = registry.get("account.move.line")
        note_id = AccMove.create({
            "name": cls._next_name().replace("P", "RBILL"),
            "journal_id": orig["journal_id"],
            "partner_id": order["partner_id"],
            "company_id": orig.get("company_id"),
            "branch_id": orig.get("branch_id") or order.get("branch_id"),
            "date": datetime.date.today().isoformat(),
            "ref": orig.get("name"), "state": "posted", "move_type": "in_refund",
            "reversed_entry_id": order["invoice_id"],
        })
        for ln, q in to_refund:
            sub = ln["price_unit"] * q * (1 - (ln["discount"] or 0) / 100.0)
            _tids = ln.get("tax_ids") or ([ln["tax_id"]] if ln.get("tax_id") else [])
            if _exp:
                AccMoveLine.create({"move_id": note_id, "account_id": _exp,
                    "partner_id": order["partner_id"], "name": ln["name"] or "مرتجع",
                    "credit": round(sub, 2)})
            for _tid, _trec, _tamt in _lta(order["partner_id"], _tids, sub):
                _tacc = _trec.get("account_id") or _tax
                if _tamt and _tacc:
                    AccMoveLine.create({"move_id": note_id, "account_id": _tacc,
                        "partner_id": order["partner_id"], "name": "ضريبة مرتجع",
                        "credit": _tamt})
            registry.get("purchase.order.line").write(
                ln["id"], {"qty_billed": round((ln["qty_billed"] or 0) - q, 4)})
        if _ap:
            AccMoveLine.create({"move_id": note_id, "account_id": _ap,
                "partner_id": order["partner_id"], "name": "إشعار دائن مورد",
                "debit": round(total, 2)})
        if order["state"] == "done":
            cls.write(oid, {"state": "purchase"})
        registry.get("res.partner").update_stats(order["partner_id"])
        return note_id