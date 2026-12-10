"""Contract module: simple contracts with lines and renewal."""
import datetime
from erp.orm import BaseModel, registry
from erp import fields as f

manifest = {
    "name": "العقود",
    "depends": ["base", "account", "product"],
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
            vals["name"] = cls._next_ref("C/")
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


class ContractRecurring(BaseModel):
    _name = "contract.recurring"
    _description = "فوترة دورية"
    name = f.Char(string="الاسم", required=True)
    partner_id = f.Many2one("res.partner", string="العميل", required=True)
    product_id = f.Many2one("product.product", string="المنتج", required=True)
    qty = f.Float(string="الكمية", default=1.0)
    price = f.Float(string="السعر", default=0.0)
    interval = f.Selection([("month", "شهري"), ("quarter", "ربع سنوي"), ("year", "سنوي")],
                           string="الدورية", default="month")
    next_date = f.Date(string="الفاتورة التالية")
    active = f.Boolean(string="نشط", default=True)
    _order = "next_date"

    @classmethod
    def action_generate(cls, oid):
        import datetime
        r = cls.read(oid, load=False)[0]
        amount = round((r.get("qty") or 0) * (r.get("price") or 0), 2)
        Acc = registry.get("account.account")
        Journal = registry.get("account.journal")
        Prod = registry.get("product.product")

        def _acc_by_code(code):
            found = Acc.search([("code", "=", code)], limit=1,) if Acc else []
            if found:
                return found[0]
            any_ids = Acc.search([], limit=1) if Acc else []
            return any_ids[0] if any_ids else None

        prod_name = r.get("name") or ""
        if Prod is not None and r.get("product_id"):
            prec = Prod.read([r["product_id"]], load=False)
            if prec:
                prod_name = prec[0].get("name") or prod_name
        journals = Journal.search([], limit=1) if Journal else []
        ar_id = _acc_by_code("1200")
        income_id = _acc_by_code("4000")
        lines = []
        if amount and ar_id and income_id:
            lines = [
                (0, 0, {"account_id": ar_id, "name": prod_name, "debit": amount}),
                (0, 0, {"account_id": income_id, "name": prod_name, "credit": amount}),
            ]
        inv = registry.get("account.move").create({
            "journal_id": journals[0] if journals else None,
            "partner_id": r["partner_id"],
            "date": datetime.date.today().isoformat(),
            "amount_total": amount,
            "line_ids": lines,
        })
        d = {"month": 30, "quarter": 91, "year": 365}[r["interval"]]
        cls.write(oid, {"next_date": (datetime.date.today() + datetime.timedelta(days=d)).isoformat()})
        return inv

    @classmethod
    def action_run_due(cls):
        import datetime
        today = datetime.date.today().isoformat()
        due = cls.search([("active", "=", True), ("next_date", "<=", today)])
        for oid in due:
            cls.action_generate(oid)
        return len(due)

