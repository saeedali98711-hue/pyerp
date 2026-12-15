"""Integration module: mail outbox, payment gateways, shipping carriers."""
import datetime
from erp.orm import BaseModel, registry
from erp import fields as f

manifest = {
    "name": "التكامل",
    "depends": ["base", "account", "product"],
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
    def compute(cls, model, field="amount_total", group_field=None, ids=None):
        from erp.orm import registry
        M = registry.get(model)
        rows = M.read(ids if ids is not None else M.search([]), load=False)
        total = sum((r.get(field) or 0) for r in rows)
        by_company = {}
        by_branch = {}
        for r in rows:
            cid = r.get("company_id")
            by_company[cid] = by_company.get(cid, 0) + (r.get(field) or 0)
            if "branch_id" in M._fields:
                bid = r.get("branch_id")
                by_branch[bid] = by_branch.get(bid, 0) + (r.get(field) or 0)
        return {"total": round(total, 2), "count": len(rows),
                "by_company": by_company, "by_branch": by_branch}


