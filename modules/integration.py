"""Integration module: mail outbox, payment gateways, shipping carriers."""
import datetime
from erp.orm import BaseModel, registry
from erp import fields as f

manifest = {
    "name": "التكامل",
    "depends": ["base"],
}


class IntegrationConfig(BaseModel):
    _name = "integration.config"
    _description = "إعدادات التكامل"
    smtp_host = f.Char(string="SMTP Host")
    smtp_port = f.Integer(string="SMTP Port", default=587)
    smtp_user = f.Char(string="المستخدم")
    smtp_pass = f.Char(string="كلمة المرور")
    smtp_from = f.Char(string="المرسل")
    wa_token = f.Char(string="واتساب توكن")
    wa_phone_id = f.Char(string="واتساب Phone ID")
    _order = "id"


class MailMail(BaseModel):
    _name = "mail.mail"
    _description = "بريد صادر"
    partner_id = f.Many2one("res.partner", string="المرسل إليه")
    subject = f.Char(string="الموضوع")
    body = f.Text(string="النص")
    channel = f.Selection(
        [("mail", "بريد"), ("whatsapp", "واتساب")],
        string="القناة", default="mail")
    state = f.Selection(
        [("outbox", "قيد الإرسال"), ("sent", "تم الإرسال")],
        string="الحالة", default="outbox")
    date = f.Char(string="التاريخ")
    _order = "id desc"

    @classmethod
    def create(cls, vals):
        vals = dict(vals)
        if not vals.get("date"):
            vals["date"] = datetime.datetime.now().isoformat(timespec="seconds")
        return super().create(vals)

    @classmethod
    def action_send(cls, oid):
        import smtplib
        from email.mime.text import MIMEText
        m = cls.read(oid)[0]
        cfg = registry.get("integration.config").search([], limit=1)
        cfg = registry.get("integration.config").read(cfg[0], load=False)[0] if cfg else {}
        if m["channel"] == "mail" and cfg.get("smtp_host") and m.get("partner_id"):
            partner = registry.get("res.partner").read(m["partner_id"], load=False)[0]
            if partner.get("email"):
                msg = MIMEText(m.get("body") or "", "plain", "utf-8")
                msg["Subject"] = m.get("subject") or ""
                msg["From"] = cfg.get("smtp_from") or cfg.get("smtp_user")
                msg["To"] = partner["email"]
                try:
                    with smtplib.SMTP(cfg["smtp_host"], int(cfg.get("smtp_port") or 587)) as srv:
                        srv.starttls()
                        if cfg.get("smtp_user"):
                            srv.login(cfg["smtp_user"], cfg.get("smtp_pass") or "")
                        srv.send_message(msg)
                except Exception:
                    pass
        if m["channel"] == "whatsapp" and cfg.get("wa_token") and cfg.get("wa_phone_id") and m.get("partner_id"):
            partner = registry.get("res.partner").read(m["partner_id"], load=False)[0]
            phone = (partner.get("phone") or "").replace(" ", "").replace("-", "").lstrip("+")
            if phone:
                import urllib.request, json as _json
                url = "https://graph.facebook.com/v18.0/%s/messages" % cfg["wa_phone_id"]
                payload = {"messaging_product": "whatsapp", "to": phone, "type": "text", "text": {"body": m.get("body") or ""}}
                req = urllib.request.Request(url, data=_json.dumps(payload).encode("utf-8"), headers={"Authorization": "Bearer " + cfg["wa_token"], "Content-Type": "application/json"})
                try:
                    urllib.request.urlopen(req, timeout=15)
                except Exception:
                    pass
        cls.write(oid, {"state": "sent"})
        return True


class PaymentGateway(BaseModel):
    _name = "payment.gateway"
    _description = "بوابة دفع"
    name = f.Char(string="الاسم", required=True)
    provider = f.Char(string="المزود")
    active = f.Boolean(string="نشط", default=True)
    fee_percent = f.Float(string="العمولة %", default=0.0)
    mode = f.Selection([("test", "تجريبي"), ("live", "فعلي")],
                       string="الوضع", default="test")
    secret = f.Char(string="المفتاح السري")
    _order = "name"


class PaymentTransaction(BaseModel):
    _name = "payment.transaction"
    _description = "معاملة دفع"
    gateway_id = f.Many2one("payment.gateway", string="البوابة")
    partner_id = f.Many2one("res.partner", string="العميل")
    amount = f.Float(string="المبلغ", default=0.0)
    fee = f.Float(string="العمولة", default=0.0)
    reference = f.Char(string="المرجع")
    provider_ref = f.Char(string="مرجع المزود")
    state = f.Selection(
        [("draft", "مسودة"), ("authorized", "مصرح"),
         ("done", "ناجح"), ("failed", "فاشل")],
        string="الحالة", default="draft")
    date = f.Char(string="التاريخ")
    _order = "id desc"

    @classmethod
    def action_authorize(cls, oid):
        cls.write(oid, {"state": "authorized"})
        return True

    @classmethod
    def action_capture(cls, oid):
        t = cls.read(oid)[0]
        fee = round((t["amount"] or 0) * ((t["gateway_id"] and registry.get("payment.gateway").read(t["gateway_id"], load=False)[0]["fee_percent"] or 0) / 100.0), 2)
        cls.write(oid, {"state": "done", "fee": fee,
                        "provider_ref": "TXN{}".format(oid)})
        return True


class ShippingCarrier(BaseModel):
    _name = "shipping.carrier"
    _description = "شركة شحن"
    name = f.Char(string="الاسم", required=True)
    tracking_url = f.Char(string="رابط التتبع")
    active = f.Boolean(string="نشط", default=True)
    _order = "name"


class ShippingShipment(BaseModel):
    _name = "shipping.shipment"
    _description = "شحنة"
    carrier_id = f.Many2one("shipping.carrier", string="الناقل")
    partner_id = f.Many2one("res.partner", string="العميل")
    tracking = f.Char(string="رقم التتبع")
    amount = f.Float(string="التكلفة", default=0.0)
    state = f.Selection(
        [("draft", "مسودة"), ("shipped", "تم الشحن"), ("delivered", "تم التسليم")],
        string="الحالة", default="draft")
    _order = "id desc"

    @classmethod
    def action_ship(cls, oid):
        import secrets
        cls.write(oid, {"state": "shipped",
                        "tracking": "TRK" + secrets.token_hex(5).upper()})
        return True

    @classmethod
    def action_deliver(cls, oid):
        cls.write(oid, {"state": "delivered"})
        return True

class AccountBank(BaseModel):
    _name = "account.bank"
    _description = "الحسابات البنكية"
    name = f.Char(string="البنك", required=True)
    account_number = f.Char(string="رقم الحساب")
    iban = f.Char(string="IBAN")
    balance = f.Float(string="الرصيد")
    currency_id = f.Many2one("res.currency", string="العملة")
    active = f.Boolean(string="نشط", default=True)
    _order = "name"


class AccountBankStatement(BaseModel):
    _name = "account.bank.statement"
    _description = "كشف حساب بنكي"
    name = f.Char(string="الاسم", required=True)
    bank_id = f.Many2one("account.bank", string="الحساب", required=True)
    date = f.Date(string="التاريخ", default=lambda: __import__("datetime").date.today().isoformat())
    balance_start = f.Float(string="الرصيد الافتتاحي")
    balance_end = f.Float(string="الرصيد الختامي")
    state = f.Selection([("draft", "مسودة"), ("posted", "مرحل")],
                        string="الحالة", default="draft")
    line_ids = f.One2many("account.bank.statement.line", "statement_id", string="السطور")
    _order = "id desc"

    @classmethod
    def action_import(cls, oid, rows):
        import datetime
        st = cls.read(oid, load=False)[0]
        bal = st.get("balance_start") or 0.0
        for r in rows or []:
            amt = float(r.get("amount") or 0)
            bal += amt
            registry.get("account.bank.statement.line").create({
                "statement_id": oid, "date": r.get("date") or datetime.date.today().isoformat(),
                "label": r.get("label") or "", "amount": amt,
            })
        cls.write(oid, {"balance_end": round(bal, 3)})
        return True

    @classmethod
    def action_parse_mt940(cls, oid, text):
        import re, datetime
        rows = []
        for ln in (text or "").splitlines():
            m = re.match(r":61:\d{6}(D|C)([\d,]+)", ln.strip())
            if m:
                amt = float(m.group(2).replace(",", "."))
                if m.group(1) == "D":
                    amt = -amt
                rows.append({"date": datetime.date.today().isoformat(),
                             "label": ln.strip(), "amount": amt})
        return cls.action_import(oid, rows)

    @classmethod
    def action_post(cls, oid):
        cls.write(oid, {"state": "posted"})
        return True


class AccountBankStatementLine(BaseModel):
    _name = "account.bank.statement.line"
    _description = "سطر كشف بنكي"
    statement_id = f.Many2one("account.bank.statement", string="الكشف", required=True)
    date = f.Date(string="التاريخ")
    label = f.Char(string="البيان")
    amount = f.Float(string="المبلغ")
    reconciled = f.Boolean(string="مطابق", default=False)
    move_id = f.Many2one("account.move", string="القيد")
    partner_id = f.Many2one("res.partner", string="الشريك")
    _order = "id"

    @classmethod
    def action_reconcile(cls, oid, move_id=None):
        vals = {"reconciled": True}
        if move_id:
            vals["move_id"] = move_id
        cls.write(oid, vals)
        return True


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


class MailMessage(BaseModel):
    _name = "mail.message"
    _description = "رسالة"
    model = f.Char(string="النموذج", required=True)
    res_id = f.Integer(string="رقم السجل", required=True)
    author_id = f.Many2one("res.users", string="الكاتب")
    body = f.Text(string="النص")
    message_type = f.Selection([("comment", "تعليق"), ("note", "ملاحظة"), ("email", "بريد")],
                              string="النوع", default="comment")
    date = f.DateTime(string="التاريخ")
    _order = "id desc"

    @classmethod
    def post(cls, model, res_id, body, author_id=None, message_type="comment"):
        import datetime
        return cls.create({"model": model, "res_id": res_id, "body": body,
                           "author_id": author_id, "message_type": message_type,
                           "date": datetime.datetime.now().isoformat()})


class ApprovalWorkflow(BaseModel):
    _name = "approval.workflow"
    _description = "سير اعتماد"
    model = f.Char(string="النموذج", required=True)
    res_id = f.Integer(string="السجل", required=True)
    state = f.Selection([("pending", "قيد الاعتماد"),
                          ("approved", "معتمد"), ("rejected", "مرفوض")],
                        string="الحالة", default="pending")
    approver_id = f.Many2one("res.users", string="المعتمد")
    note = f.Text(string="ملاحظة")
    _order = "id desc"

    @classmethod
    def action_approve(cls, oid, approver_id=None, note=None):
        cls.write(oid, {"state": "approved", "approver_id": approver_id, "note": note})
        return True

    @classmethod
    def action_reject(cls, oid, approver_id=None, note=None):
        cls.write(oid, {"state": "rejected", "approver_id": approver_id, "note": note})
        return True


class ConsolidatedReport(BaseModel):
    _name = "report.consolidated"
    _description = "تقرير موحد"
    _auto = False

    @classmethod
    def compute(cls, model, field="amount_total", group_field=None):
        from erp.orm import registry
        M = registry.get(model)
        rows = M.read(M.search([]), load=False)
        total = sum((r.get(field) or 0) for r in rows)
        by_company = {}
        for r in rows:
            cid = r.get("company_id")
            by_company[cid] = by_company.get(cid, 0) + (r.get(field) or 0)
        return {"total": round(total, 2), "count": len(rows), "by_company": by_company}


