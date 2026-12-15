"""Base module: company, currency, country, res.partner base, res.users, settings.

This is the foundation every other module depends on.
"""
from erp.orm import BaseModel, registry
from erp import fields as f
import hashlib
import secrets
import base64
import hmac
import struct
import time

manifest = {
    "name": "الأساس",
    "depends": [],
}


class IrModelData(BaseModel):
    """Registry of models available (for the web client sidebar)."""
    _name = "ir.model"
    _description = "النموذج"
    name = f.Char(string="اسم النموذج")
    model = f.Char(string="الاسم التقني", required=True)


class ResCompany(BaseModel):
    _name = "res.company"
    _description = "الشركة"
    name = f.Char(string="اسم الشركة", required=True, default="شركتي")
    currency_id = f.Many2one("res.currency", string="العملة")
    country_id = f.Many2one("res.country", string="الدولة")
    email = f.Char(string="البريد الإلكتروني")
    phone = f.Char(string="الهاتف")
    address = f.Text(string="العنوان")
    website = f.Char(string="الموقع الإلكتروني")
    lock_date = f.Date(string="تاريخ القفل")
    vat = f.Char(string="الرقم الضريبي")
    receivable_account_id = f.Many2one("account.account", string="حساب العملاء")
    payable_account_id = f.Many2one("account.account", string="حساب الموردين")
    income_account_id = f.Many2one("account.account", string="حساب الإيرادات")
    expense_account_id = f.Many2one("account.account", string="حساب المصروفات")
    stock_account_id = f.Many2one("account.account", string="حساب المخزون")
    production_account_id = f.Many2one("account.account", string="حساب تكلفة الإنتاج")
    tax_account_id = f.Many2one("account.account", string="حساب الضرائب")
    active = f.Boolean(string="نشط", default=True)


class ResCurrency(BaseModel):
    _name = "res.currency"
    _description = "العملة"
    name = f.Char(string="الاسم", required=True)
    symbol = f.Char(string="الرمز")
    rate = f.Float(string="سعر الصرف", default=1.0)


class ResCountry(BaseModel):
    _name = "res.country"
    _description = "الدولة"
    name = f.Char(string="الاسم", required=True)
    code = f.Char(string="الرمز")


class ResPartnerCategory(BaseModel):
    """A tag/segment for contacts (تصنيف)."""
    _name = "res.partner.category"
    _description = "تصنيف جهة الاتصال"
    name = f.Char(string="الاسم", required=True)
    color = f.Integer(string="اللون", default=0)
    active = f.Boolean(string="نشط", default=True)
    _order = "name"


class ResPartner(BaseModel):
    _name = "res.partner"
    _description = "جهة الاتصال"
    name = f.Char(string="الاسم", required=True)
    ref = f.Char(string="المرجع")
    company_type = f.Selection(
        [("person", "فرد"), ("company", "شركة")],
        string="النوع", default="person")
    parent_id = f.Many2one("res.partner", string="جهة الاتصال الأم")
    child_ids = f.One2many("res.partner", "parent_id", string="جهات الاتصال التابعة")
    category_ids = f.Many2many("res.partner.category", string="التصنيفات")
    email = f.Char(string="البريد الإلكتروني")
    phone = f.Char(string="الهاتف")
    mobile = f.Char(string="المحمول")
    street = f.Char(string="الشارع")
    street2 = f.Char(string="الشارع ٢")
    city = f.Char(string="المدينة")
    zip = f.Char(string="الرمز البريدي")
    country_id = f.Many2one("res.country", string="الدولة")
    fiscal_position_id = f.Many2one("account.fiscal.position", string="الوضع الضريبي")
    vat = f.Char(string="الرقم الضريبي")
    customer = f.Boolean(string="عميل", default=True)
    supplier = f.Boolean(string="مورد", default=False)
    credit_limit = f.Float(string="حد الائتمان", default=0.0)
    payment_terms = f.Char(string="شروط الدفع")
    total_invoiced = f.Float(string="إجمالي الفواتير", default=0.0)
    total_paid = f.Float(string="إجمالي المدفوع", default=0.0)
    balance = f.Float(string="الرصيد", default=0.0)
    active = f.Boolean(string="نشط", default=True)
    notes = f.Text(string="ملاحظات")
    property_product_pricelist = f.Char(string="قائمة الأسعار (مرجع)")
    _order = "name"

    @classmethod
    def update_stats(cls, oid):
        """Recompute invoiced/paid/balance for a contact from posted moves/payments."""
        invoiced = paid = 0.0
        for mid in registry.get("account.move").search(
                [("partner_id", "=", oid), ("state", "=", "posted")]):
            mv = registry.get("account.move").read(mid, load=False)[0]
            # signed total: refunds (out_refund/in_refund) reduce the balance
            signed = mv.get("amount_total_signed")
            if signed is None:
                signed = mv["amount_total"] or 0
                if mv.get("move_type") in ("out_refund", "in_refund"):
                    signed = -signed
            invoiced += signed or 0
        for pid in registry.get("account.payment").search(
                [("partner_id", "=", oid), ("state", "=", "posted")]):
            paid += registry.get("account.payment").read(pid, load=False)[0]["amount"] or 0
        cls.write(oid, {"total_invoiced": round(invoiced, 2),
                        "total_paid": round(paid, 2),
                        "balance": round(invoiced - paid, 2)})
        return invoiced - paid


class ResBranch(BaseModel):
    _name = "res.branch"
    _description = "الفرع"
    name = f.Char(string="الاسم", required=True)
    code = f.Char(string="الرمز")
    company_id = f.Many2one("res.company", string="الشركة")
    active = f.Boolean(string="نشط", default=True)
    _order = "name"

    @classmethod
    def action_setup_branch(cls, bid):
        """Create the branch warehouse + its main internal location if missing."""
        b = cls.read(bid, load=False)[0]
        WH = registry.get("stock.warehouse")
        wh_ids = WH.search([("branch_id", "=", bid)], limit=1)
        if wh_ids:
            warehouse_id, created_wh = wh_ids[0], False
        else:
            warehouse_id = WH.create({
                "name": "مستودع " + b["name"],
                "code": "WH-" + str(b.get("code") or bid).upper(),
                "branch_id": bid,
                "company_id": b.get("company_id"),
            })
            created_wh = True
        LOC = registry.get("stock.location")
        loc_ids = LOC.search([("warehouse_id", "=", warehouse_id),
                              ("usage", "=", "internal")], limit=1)
        if loc_ids:
            location_id, created_loc = loc_ids[0], False
        else:
            wh = WH.read(warehouse_id, load=False)[0]
            location_id = LOC.create({
                "name": "المخزن الرئيسي",
                "complete_name": (wh["name"] or "") + " / المخزن الرئيسي",
                "usage": "internal",
                "warehouse_id": warehouse_id,
            })
            created_loc = True
        return {"warehouse_id": warehouse_id, "location_id": location_id,
                "created_warehouse": created_wh, "created_location": created_loc}

    @classmethod
    def action_create_branch_full(cls, vals):
        """Wizard: create a branch + its employee user, login and permissions."""
        import json as _json
        vals = vals or {}
        name = (vals.get("name") or "").strip()
        login = (vals.get("login") or "").strip()
        password = vals.get("password") or ""
        if not name:
            raise ValueError("اسم الفرع مطلوب.")
        if not login:
            raise ValueError("اسم دخول مستخدم الفرع مطلوب.")
        if len(str(password)) < 6:
            raise ValueError("كلمة المرور قصيرة — 6 أحرف على الأقل.")
        code = (vals.get("code") or "").strip() or login.upper()
        if cls.search([("code", "=", code)], limit=1):
            raise ValueError("رمز الفرع مستخدم من قبل: " + code)
        if registry.get("res.users").search([("login", "=", login)], limit=1):
            raise ValueError("اسم الدخول مستخدم من قبل: " + login)
        can_sell = bool(vals.get("can_sell", True))
        can_shortage = bool(vals.get("can_shortage", True))
        can_receive = vals.get("can_receive")
        can_receive = can_shortage if can_receive is None else bool(can_receive)
        can_stock = bool(vals.get("can_stock_view", False))
        if not can_sell and not can_shortage and not can_receive:
            raise ValueError("اختر صلاحية واحدة على الأقل للفرع (بيع أو طلبات أو استلام).")

        def acc(r=False, w=False, c=False):
            return {"read": r, "write": w, "create": c, "unlink": False}

        rights = {
            "product.product": acc(r=True),
            "res.branch": acc(r=True),
            "res.partner": acc(r=True),
            "account.tax": acc(r=True),
            "account.journal": acc(r=True),
        }
        apps = []
        if can_sell or can_shortage or can_receive:
            apps.append("pos")
        if can_sell:
            rights.update({
                "pos.order": acc(True, True, True),
                "pos.order.line": acc(True, True, True),
                "pos.payment": acc(True, True, True),
                "pos.session": acc(True, True, True),
                "pos.config": acc(r=True),
            })
        if can_shortage:
            rights.update({
                "stock.requisition": acc(True, True, True),
                "stock.requisition.line": acc(True, True, True),
                "stock.location": acc(r=True),
            })
        if can_receive:
            rights.update({
                "stock.picking": acc(True, True, False),
                "stock.move": acc(r=True),
                "stock.lot": acc(r=True),
                "stock.location": acc(r=True),
            })
        if can_stock:
            apps.append("inventory")
            rights.update({
                "stock.quant": acc(r=True),
                "stock.warehouse": acc(r=True),
                "stock.move": acc(r=True),
                "stock.picking": acc(r=True),
                "stock.reordering.rule": acc(r=True),
            })
        Comp = registry.get("res.company")
        company_id = vals.get("company_id") or (Comp.search([], limit=1) or [None])[0]
        bid = cls.create({"name": name, "code": code, "company_id": company_id})
        gid = registry.get("res.groups").create({
            "name": "فرع " + name,
            "menu_access": ",".join(apps),
            "model_access": _json.dumps(rights, ensure_ascii=False),
        })
        uid = registry.get("res.users").create({
            "name": vals.get("employee_name") or ("موظف فرع " + name),
            "login": login,
            "branch_id": bid,
            "company_id": company_id,
            "groups": [gid],
        })
        registry.get("res.users").set_password(uid, password)
        setup = cls.action_setup_branch(bid)
        return {"branch_id": bid, "user_id": uid, "group_id": gid, "login": login,
                "warehouse_id": setup["warehouse_id"], "location_id": setup["location_id"]}


class ResUser(BaseModel):
    _name = "res.users"
    _description = "المستخدم"
    name = f.Char(string="الاسم", required=True)
    login = f.Char(string="اسم الدخول", required=True)
    password = f.Char(string="كلمة المرور")
    email = f.Char(string="البريد الإلكتروني")
    company_id = f.Many2one("res.company", string="الشركة")
    branch_id = f.Many2one("res.branch", string="الفرع")
    active = f.Boolean(string="نشط", default=True)
    groups = f.Many2many("res.groups", string="المجموعات")
    totp_secret = f.Char(string="مفتاح 2FA")
    totp_enabled = f.Boolean(string="2FA مفعّل", default=False)
    _order = "name"

    # ----- TOTP (RFC 6238) -----
    @classmethod
    def totp_now(cls, secret, step=30, digits=6, offset=0):
        if not secret:
            return ""
        try:
            key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
        except Exception:
            return ""
        counter = int(time.time() // step) + offset
        msg = struct.pack(">Q", counter)
        h = hmac.new(key, msg, hashlib.sha1).digest()
        o = h[-1] & 0x0F
        code = (struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
        return str(code).zfill(digits)

    @classmethod
    def totp_verify(cls, secret, code, window=1):
        if not secret or not code:
            return False
        code = str(code).strip()
        for i in range(-window, window + 1):
            if cls.totp_now(secret, offset=i) == code:
                return True
        return False

    @classmethod
    def totp_provision(cls, user_id):
        secret = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
        cls.write(user_id, {"totp_secret": secret, "totp_enabled": True})
        return secret

    # ----- password hashing (pbkdf2_sha256) -----
    _ITERATIONS = 260000

    @classmethod
    def hash_password(cls, plain):
        if not plain:
            return ""
        salt = secrets.token_hex(16)
        dk = hashlib.pbkdf2_hmac("sha256", plain.encode("utf-8"),
                                 salt.encode("utf-8"), cls._ITERATIONS)
        return f"pbkdf2_sha256${cls._ITERATIONS}${salt}${dk.hex()}"

    @classmethod
    def check_password(cls, stored, plain):
        if not stored or not plain:
            return False
        if stored.startswith("pbkdf2_sha256$"):
            try:
                _, iters, salt, hexhash = stored.split("$", 3)
                dk = hashlib.pbkdf2_hmac("sha256", plain.encode("utf-8"),
                                         salt.encode("utf-8"), int(iters))
                return secrets.compare_digest(dk.hex(), hexhash)
            except Exception:
                return False
        # plaintext is never accepted here; authenticate() migrates legacy
        # rows transparently (hash-on-login) after a one-time verify
        return False

    @classmethod
    def _policy(cls, pw):
        if not pw or len(pw) < 8:
            return "كلمة المرور يجب ألا تقل عن 8 أحرف"
        if not any(c.isdigit() for c in pw):
            return "يجب أن تحتوي كلمة المرور على رقم واحد على الأقل"
        if not any(c.isalpha() for c in pw):
            return "يجب أن تحتوي كلمة المرور على حرف واحد على الأقل"
        return None

    @classmethod
    def create(cls, vals):
        vals = dict(vals)
        if vals.get("password") and not str(vals["password"]).startswith("pbkdf2_sha256$"):
            err = cls._policy(vals["password"])
            if err:
                raise ValueError(err)
            vals["password"] = cls.hash_password(vals["password"])
        return super().create(vals)

    @classmethod
    def write(cls, ids, vals):
        vals = dict(vals)
        if vals.get("password") and not str(vals["password"]).startswith("pbkdf2_sha256$"):
            err = cls._policy(vals["password"])
            if err:
                raise ValueError(err)
            vals["password"] = cls.hash_password(vals["password"])
        return super().write(ids, vals)

    @classmethod
    def set_password(cls, oid, password):
        err = cls._policy(password)
        if err:
            raise ValueError(err)
        return cls.write(oid, {"password": password})

    @classmethod
    def authenticate(cls, login, password):
        ids = cls.search([("login", "=", login)], limit=1)
        if not ids:
            return None
        rec = cls.read(ids, load=False)[0]
        if not rec.get("active", True):
            return None
        stored = rec.get("password") or ""
        if cls.check_password(stored, password):
            return rec
        # legacy plaintext row: verify once, then migrate to a pbkdf2 hash
        if stored and not stored.startswith("pbkdf2_sha256$") \
                and password and secrets.compare_digest(stored, password):
            try:
                cls.write(ids[0], {"password": password})
                return cls.read(ids, load=False)[0]
            except Exception:
                return None
        return None


class AuditLog(BaseModel):
    _name = "audit.log"
    _description = "سجل التدقيق"
    user_id = f.Many2one("res.users", string="المستخدم")
    action = f.Char(string="العملية", required=True)
    model = f.Char(string="النموذج")
    res_id = f.Text(string="السجلات")
    data = f.Text(string="التفاصيل")
    date = f.Char(string="التاريخ")
    _order = "id desc"


class ResGroups(BaseModel):
    _name = "res.groups"
    _description = "مجموعة صلاحيات"
    name = f.Char(string="الاسم", required=True)
    code = f.Char(string="الرمز")
    menu_access = f.Text(string="الصلاحيات")
    model_access = f.Text(string="صلاحيات النماذج")
    field_access = f.Text(string="صلاحيات الحقول")


class IrAttachment(BaseModel):
    _name = "ir.attachment"
    _description = "مرفق"
    name = f.Char(string="اسم الملف", required=True)
    datas = f.Text(string="البيانات (base64)")
    mimetype = f.Char(string="النوع")
    res_model = f.Char(string="النموذج")
    res_id = f.Integer(string="رقم السجل")


def setup():
    # seed default data on first run
    from erp import db
    import json

    def _rights(write_models, read_models=(), no_unlink=()):
        out = {}
        for m in read_models:
            out[m] = {"read": True, "write": False, "create": False,
                      "unlink": False}
        for m in write_models:
            out[m] = {"read": True, "write": True, "create": True,
                      "unlink": m not in no_unlink}
        return out

    _common_read = ["res.company", "res.currency", "res.country",
                    "account.report", "mail.activity.type"]
    _common_write = ["mail.message", "mail.activity", "ir.attachment"]
    _templates = {
        "محاسب": _rights(
            ["account.account", "account.journal", "account.tax",
             "account.move", "account.move.line", "account.payment",
             "account.bank.statement", "account.bank.statement.line",
             "account.fiscal.position", "account.analytic.account",
             "account.full.reconcile", "account.bank",
             "sale.order", "sale.order.line",
             "purchase.order", "purchase.order.line",
             "res.partner", "contract.contract", "contract.recurring",
             "payment.transaction", "shipping.shipment"]
            + _common_write,
            ["product.product", "product.template", "product.category",
             "product.uom", "stock.picking", "stock.move", "stock.quant",
             "stock.location", "mrp.production", "report.consolidated",
             "stock.report", "ir.filters"] + _common_read,
            no_unlink=["account.move", "account.move.line",
                       "account.payment", "account.bank.statement"]),
        "أمين مخزن": _rights(
            ["stock.warehouse", "stock.location", "stock.lot",
             "stock.quant", "stock.move", "stock.picking",
             "stock.inventory", "stock.inventory.line", "stock.scrap",
             "stock.reordering.rule", "stock.putaway.rule", "stock.route",
             "stock.rule", "product.product", "product.template",
             "product.category", "mrp.production", "mrp.production.line",
             "mrp.bom", "mrp.bom.line", "mrp.workcenter",
             "mrp.routing.step", "mrp.workorder", "quality.check",
             "quality.inspection", "maintenance.equipment",
              "maintenance.request", "fleet.vehicle", "fleet.driver",
              "fleet.trip"] + _common_write,
            ["stock.valuation", "stock.cost.layer", "stock.report", "fleet.report",
             "sale.order", "sale.order.line", "purchase.order",
             "purchase.order.line", "res.partner", "ir.filters"]
            + _common_read),
        "كاشير": _rights(
            ["pos.config", "pos.session", "pos.order", "pos.order.line",
             "pos.payment", "res.partner"] + _common_write,
            ["product.product", "product.template", "product.category",
             "product.uom", "stock.quant", "stock.location",
             "account.move", "sale.order", "ir.filters"] + _common_read,
            no_unlink=["pos.order", "pos.session"]),
    }
    if not ResCompany.search([], limit=1):
        cur = db.query_one("SELECT name FROM res_currency LIMIT 1")
        if not cur:
            ResCurrency.create({"name": "دولار أمريكي", "symbol": "$", "rate": 1.0})
            ResCurrency.create({"name": "يورو", "symbol": "€", "rate": 0.92})
            ResCurrency.create({"name": "جنيه مصري", "symbol": "ج.م", "rate": 48.0})
        country = ResCountry.search([], limit=1)
        if not country:
            ResCountry.create({"name": "الولايات المتحدة", "code": "US"})
            ResCountry.create({"name": "مصر", "code": "EG"})
            ResCountry.create({"name": "السعودية", "code": "SA"})
            ResCountry.create({"name": "الإمارات", "code": "AE"})
        company = ResCompany.create({
            "name": "شركتي",
            "currency_id": ResCurrency.search([("name", "=", "دولار أمريكي")], limit=1)[0],
        })
        ResUser.create({
            "name": "المدير",
            "login": "admin",
            "password": "Admin@12345",
            "company_id": company,
        })
        if not ResBranch.search([], limit=1):
            main_branch = ResBranch.create({
                "name": "الفرع الرئيسي", "code": "MAIN", "company_id": company,
            })
            admin_ids = ResUser.search([("login", "=", "admin")], limit=1)
            if admin_ids:
                ResUser.write(admin_ids[0], {"branch_id": main_branch})
    if not ResGroups.search([], limit=1):
        g_admin = ResGroups.create({"name": "مدير النظام", "menu_access": "all"})
        ResGroups.create({"name": "محاسب", "menu_access": "accounting,sales,purchase"})
        ResGroups.create({"name": "أمين مخزن", "menu_access": "inventory,mrp,fleet"})
        ResGroups.create({"name": "كاشير", "menu_access": "pos"})
        admin = ResUser.search([("login", "=", "admin")], limit=1)
        if admin:
            ResUser.write(admin[0], {"groups": [g_admin]})
    for _gname, _rights_map in _templates.items():
        _gids = ResGroups.search([("name", "=", _gname)])
        if _gids:
            _g = ResGroups.read(_gids[0], load=False)[0]
            try:
                _cur = json.loads(_g.get("model_access") or "{}")
            except Exception:
                _cur = {}
            if not isinstance(_cur, dict):
                _cur = {}
            _changed = False
            for _m, _perm in _rights_map.items():
                if _m not in _cur:
                    _cur[_m] = _perm
                    _changed = True
            if _changed:
                ResGroups.write(_gids[0], {
                    "model_access": json.dumps(_cur, ensure_ascii=False)})
    # migrate any legacy plaintext passwords to hashed
    for u in ResUser.search([], limit=1000):
        rec = ResUser.read(u, load=False)[0]
        pw = rec.get("password") or ""
        if pw and not pw.startswith("pbkdf2_sha256$"):
            try:
                ResUser.write(u, {"password": pw})
            except Exception:
                pass
    # ensure a default branch exists
    if not ResBranch.search([], limit=1):
        comp = ResCompany.search([], limit=1)
        br = ResBranch.create({"name": "الفرع الرئيسي", "code": "MAIN",
                               "company_id": comp[0] if comp else None})
        adm = ResUser.search([("login", "=", "admin")], limit=1)
        if adm:
            ResUser.write(adm[0], {"branch_id": br})
    if not ResPartner.search([], limit=1):
        ResPartner.create({"name": "أزور إنتريرور", "company_type": "company",
                           "customer": True, "supplier": True,
                           "email": "azure@example.com"})
        ResPartner.create({"name": "ديكو أدكت", "company_type": "company",
                           "customer": True, "email": "deco@example.com"})
        ResPartner.create({"name": "وود كورنر", "company_type": "company",
                           "supplier": True, "email": "wood@example.com"})
    
    # Create default paper format
    PaperFormat = registry.get("report.paperformat")
    if PaperFormat and not PaperFormat.search([], limit=1):
        PaperFormat.create({
            "name": "A4 افتراضي",
            "default": True,
            "format": "A4",
            "orientation": "Portrait",
            "margin_top": 25,
            "margin_bottom": 25,
            "margin_left": 15,
            "margin_right": 15,
        })
    
    # Create default QWeb templates and report actions
    QWeb = registry.get("ir.qweb")
    ReportAction = registry.get("ir.actions.report")
    if QWeb and ReportAction:
        # Base CSS for all reports (included in each template)
        BASE_STYLE = """
<style>
    @page {
        size: A4;
        margin: 25mm 15mm 25mm 15mm;
        @top-center { content: element(header); }
        @bottom-center { content: element(footer); }
    }
    * { box-sizing: border-box; }
    body { font-family: 'Amiri', 'Tahoma', 'DejaVu Sans', 'Arial', sans-serif; font-size: 10pt; line-height: 1.4; color: #333; direction: rtl; }
    .report { width: 100%; }
    /* Header */
    .doc-header { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 20px; padding-bottom: 15px; border-bottom: 2px solid #2c3e50; }
    .company-info { text-align: right; }
    .company-name { font-size: 18pt; font-weight: bold; color: #2c3e50; margin: 0; }
    .company-tagline { font-size: 9pt; color: #666; margin-top: 2px; }
    .company-details { font-size: 8pt; color: #888; margin-top: 4px; line-height: 1.6; }
    .doc-title-box { text-align: left; background: #2c3e50; color: white; padding: 15px 25px; border-radius: 4px; min-width: 180px; }
    .doc-title { font-size: 16pt; font-weight: bold; margin: 0; letter-spacing: 1px; }
    .doc-subtitle { font-size: 8pt; opacity: 0.8; margin-top: 4px; }
    .doc-number { font-size: 11pt; font-family: monospace; margin-top: 8px; font-weight: bold; }
    /* Partner boxes */
    .partners-row { display: flex; gap: 15px; margin-bottom: 20px; }
    .partner-box { flex: 1; background: #f8f9fa; border: 1px solid #e0e0e0; border-radius: 4px; padding: 12px; }
    .partner-box-title { font-size: 8pt; text-transform: uppercase; color: #666; font-weight: bold; margin-bottom: 6px; letter-spacing: 0.5px; }
    .partner-name { font-size: 11pt; font-weight: bold; color: #2c3e50; margin-bottom: 4px; }
    .partner-detail { font-size: 8.5pt; color: #555; margin: 2px 0; line-height: 1.5; }
    .partner-label { font-weight: 600; color: #444; }
    /* Document info */
    .doc-meta { display: flex; justify-content: space-between; margin-bottom: 20px; padding: 10px 0; border-top: 1px solid #eee; border-bottom: 1px solid #eee; }
    .meta-group { display: flex; flex-direction: column; gap: 4px; }
    .meta-row { display: flex; gap: 10px; align-items: baseline; }
    .meta-label { font-size: 8pt; color: #888; text-transform: uppercase; font-weight: 600; min-width: 80px; }
    .meta-value { font-size: 9.5pt; color: #333; font-weight: 500; }
    /* Table */
    .lines-table { width: 100%; border-collapse: collapse; margin-bottom: 15px; font-size: 9pt; }
    .lines-table th { background: #2c3e50; color: white; padding: 10px 8px; text-align: center; font-weight: 600; font-size: 8.5pt; text-transform: uppercase; letter-spacing: 0.3px; }
    .lines-table td { padding: 9px 8px; border: 1px solid #e0e0e0; vertical-align: top; }
    .lines-table tbody tr:nth-child(even) td { background: #fafafa; }
    .lines-table tbody tr:hover td { background: #f0f4f8; }
    .lines-table .text-left { text-align: right; }
    .lines-table .text-center { text-align: center; }
    .lines-table .text-right { text-align: left; }
    .lines-table .col-seq { width: 40px; }
    .lines-table .col-product { width: 35%; }
    .lines-table .col-desc { max-width: 300px; word-wrap: break-word; }
    .lines-table .col-qty { width: 70px; }
    .lines-table .col-price { width: 85px; }
    .lines-table .col-tax { width: 70px; }
    .lines-table .col-subtotal { width: 90px; }
    .product-name { font-weight: 500; color: #2c3e50; }
    .product-desc { font-size: 8pt; color: #777; margin-top: 2px; line-height: 1.3; }
    .qty-uom { font-size: 8pt; color: #888; }
    /* Totals */
    .totals-section { margin-top: 10px; }
    .totals-table { width: 100%; max-width: 320px; margin-left: auto; border-collapse: collapse; font-size: 9.5pt; }
    .totals-table td { padding: 6px 12px; border: 1px solid #e0e0e0; }
    .totals-table .label { text-align: right; background: #f8f9fa; font-weight: 500; color: #444; width: 60%; }
    .totals-table .value { text-align: left; font-weight: 600; color: #2c3e50; font-family: monospace; }
    .totals-table .subtotal-row .label { background: transparent; }
    .totals-table .total-row .label { background: #2c3e50; color: white; font-weight: bold; font-size: 10pt; }
    .totals-table .total-row .value { background: #2c3e50; color: white; font-weight: bold; font-size: 10pt; font-family: monospace; }
    .totals-table .tax-row .label { background: #f0f4f8; color: #2c3e50; }
    .totals-table .tax-row .value { color: #2c3e50; font-weight: 600; }
    /* Notes / Terms */
    .notes-section { margin-top: 25px; padding-top: 15px; border-top: 1px dashed #ccc; }
    .notes-title { font-size: 9pt; font-weight: bold; color: #2c3e50; margin-bottom: 8px; text-transform: uppercase; letter-spacing: 0.5px; }
    .notes-content { font-size: 8.5pt; color: #555; line-height: 1.6; white-space: pre-wrap; }
    /* Footer */
    .doc-footer { display: flex; justify-content: space-between; align-items: center; margin-top: 30px; padding-top: 12px; border-top: 1px solid #ddd; font-size: 7.5pt; color: #888; }
    .footer-left { text-align: right; }
    .footer-center { text-align: center; }
    .footer-right { text-align: left; }
    .page-info { font-family: monospace; }
    /* State badge */
    .state-badge { display: inline-block; padding: 3px 10px; border-radius: 12px; font-size: 7.5pt; font-weight: bold; text-transform: uppercase; letter-spacing: 0.5px; }
    .state-draft { background: #fef3cd; color: #856404; }
    .state-sent { background: #d6e9f8; color: #154273; }
    .state-sale { background: #d4edda; color: #155724; }
    .state-done { background: #d1ecf1; color: #0c5460; }
    .state-cancel { background: #f8d7da; color: #721c24; }
    .state-posted { background: #d4edda; color: #155724; }
    .state-paid { background: #d4edda; color: #155724; }
    .state-open { background: #d6e9f8; color: #154273; }
</style>
"""
        
        # Sale Order Report - Odoo Style
        if not QWeb.search([["key", "=", "sale.report_saleorder"]], limit=1):
            QWeb.create({
                "name": "تقرير أمر البيع",
                "key": "sale.report_saleorder",
                "model": "sale.order",
                "arch": "<templates>" + BASE_STYLE + """<div class="report">
    <!-- Header -->
    <div class="doc-header">
        <div class="company-info">
            <h1 class="company-name"><t t-esc="$company.name or 'شركتي'"/></h1>
            <div class="company-tagline"><t t-esc="$company.tagline or 'نظام إدارة موارد المؤسسات'"/></div>
            <div class="company-details">
                <t t-esc="$company.street or ''"/> <t t-esc="$company.street2 or ''"/><br/>
                <t t-esc="$company.city or ''"/> <t t-esc="$company.state_id_display or ''"/> <t t-esc="$company.zip or ''"/><br/>
                <t t-esc="$company.country_id_display or ''"/><br/>
                ت: <t t-esc="$company.phone or ''"/> | إ: <t t-esc="$company.email or ''"/>
            </div>
        </div>
        <div class="doc-title-box">
            <div class="doc-title">أمر بيع</div>
            <div class="doc-subtitle">Sales Order</div>
            <div class="doc-number"><t t-esc="$doc.name"/></div>
        </div>
    </div>

    <!-- Partners -->
    <div class="partners-row">
        <div class="partner-box">
            <div class="partner-box-title">من: الشركة</div>
            <div class="partner-name"><t t-esc="$company.name or 'شركتي'"/></div>
            <div class="partner-detail"><span class="partner-label">العنوان:</span> <t t-esc="$company.street or ''"/>, <t t-esc="$company.city or ''"/></div>
            <div class="partner-detail"><span class="partner-label">الهاتف:</span> <t t-esc="$company.phone or ''"/></div>
            <div class="partner-detail"><span class="partner-label">البريد:</span> <t t-esc="$company.email or ''"/></div>
        </div>
        <div class="partner-box">
            <div class="partner-box-title">إلى: العميل</div>
            <div class="partner-name"><t t-esc="$doc.partner_id_display or ''"/></div>
            <t t-set="partner" t-value="$doc.partner_id"/>
            <t t-if="partner">
                <t t-set="p" t-value="partner"/>
                <div class="partner-detail"><span class="partner-label">العنوان:</span> <t t-esc="p.street or ''"/>, <t t-esc="p.city or ''"/></div>
                <div class="partner-detail"><span class="partner-label">الهاتف:</span> <t t-esc="p.phone or ''"/></div>
                <div class="partner-detail"><span class="partner-label">البريد:</span> <t t-esc="p.email or ''"/></div>
            </t>
        </div>
    </div>

    <!-- Document Meta -->
    <div class="doc-meta">
        <div class="meta-group">
            <div class="meta-row"><span class="meta-label">تاريخ الأمر</span><span class="meta-value"><t t-esc="$doc.date_order"/></span></div>
            <div class="meta-row"><span class="meta-label">المبيعاتي</span><span class="meta-value"><t t-esc="$doc.user_id_display or ''"/></span></div>
            <div class="meta-row"><span class="meta-label">المرجع</span><span class="meta-value"><t t-esc="$doc.client_order_ref or '-'"/></span></div>
        </div>
        <div class="meta-group" style="text-align: left;">
            <div class="meta-row" style="flex-direction: row-reverse;">
                <span class="meta-label">الحالة</span>
                <span class="meta-value">
                    <span class="state-badge state"><t t-esc="$doc.state"/></span>
                </span>
            </div>
            <div class="meta-row" style="flex-direction: row-reverse;">
                <span class="meta-label">العملة</span>
                <span class="meta-value"><t t-esc="$doc.currency_id_display or ''"/></span>
            </div>
            <div class="meta-row" style="flex-direction: row-reverse;">
                <span class="meta-label">الفرع</span>
                <span class="meta-value"><t t-esc="$doc.branch_id_display or ''"/></span>
            </div>
        </div>
    </div>

    <!-- Lines Table -->
    <table class="lines-table">
        <thead>
            <tr>
                <th class="col-seq">#</th>
                <th class="col-product">المنتج / الوصف</th>
                <th class="col-qty text-center">الكمية</th>
                <th class="col-price text-center">سعر الوحدة</th>
                <th class="col-tax text-center">الضريبة (%)</th>
                <th class="col-subtotal text-center">الإجمالي</th>
            </tr>
        </thead>
        <tbody>
            <t t-foreach="$doc.order_line" t-as="line">
                <tr>
                    <td class="text-center"><t t-esc="$line.sequence"/></td>
                    <td class="text-left">
                        <div class="product-name"><t t-esc="$line.product_id_display or $line.name"/></div>
                        <t t-if="line.description"><div class="product-desc"><t t-esc="$line.description"/></div></t>
                    </td>
                    <td class="text-center">
                        <t t-esc="'{:,.2f}'.format($line.product_uom_qty or 0)"/>
                        <t t-if="line.product_uom_display"><span class="qty-uom"> <t t-esc="$line.product_uom_display"/></span></t>
                    </td>
                    <td class="text-center"><t t-esc="'{:,.2f}'.format($line.price_unit or 0)"/></td>
                    <td class="text-center"><t t-esc="'{:,.1f}'.format($line.tax_percent or 0)"/>%</td>
                    <td class="text-center"><t t-esc="'{:,.2f}'.format($line.price_subtotal or 0)"/></td>
                </tr>
            </t>
        </tbody>
    </table>

    <!-- Totals -->
    <div class="totals-section">
        <table class="totals-table">
            <tr class="subtotal-row"><td class="label">المجموع قبل الضريبة</td><td class="value"><t t-esc="'{:,.2f}'.format($doc.amount_untaxed or 0)"/></td></tr>
            <t t-foreach="$doc.tax_totals" t-as="tax">
                <tr class="tax-row"><td class="label">ضريبة <t t-esc="$tax.name"/> (<t t-esc="'{:,.1f}'.format($tax.percent or 0)"/>%)</td><td class="value"><t t-esc="'{:,.2f}'.format($tax.amount or 0)"/></td></tr>
            </t>
            <tr class="total-row"><td class="label">الإجمالي</td><td class="value"><t t-esc="'{:,.2f}'.format($doc.amount_total or 0)"/></td></tr>
        </table>
    </div>

    <!-- Notes -->
    <t t-if="$doc.note">
    <div class="notes-section">
        <div class="notes-title">ملاحظات / شروط</div>
        <div class="notes-content"><t t-esc="$doc.note"/></div>
    </div>
    </t>

    <!-- Footer -->
    <div class="doc-footer">
        <div class="footer-left">
            <div><t t-esc="$company.name"/></div>
            <div><t t-esc="$company.website or ''"/></div>
        </div>
        <div class="footer-center">
            <div>صفحة <span class="page-info">1</span> من <span class="page-info">1</span></div>
            <div>تم الطباعة في: <t t-esc="time.datetime.now().strftime('%Y-%m-%d %H:%M')"/></div>
        </div>
        <div class="footer-right">
            <div>المستخدم: <t t-esc="$user.name"/></div>
        </div>
    </div>
</div>""" + "</templates>"
            })
            ReportAction.create({
                "name": "أمر البيع", "model": "sale.order", "report_name": "sale.report_saleorder",
                "report_type": "qweb-pdf", "multi": True,
                "print_report_name": "'Sale Order - ' + object.name",
            })
        
        # Invoice Report - Odoo Style
        if not QWeb.search([["key", "=", "account.report_invoice"]], limit=1):
            QWeb.create({
                "name": "تقرير الفاتورة", "key": "account.report_invoice", "model": "account.move",
                "arch": "<templates>" + BASE_STYLE + """<div class="report">
    <div class="doc-header">
        <div class="company-info">
            <h1 class="company-name"><t t-esc="$company.name or 'شركتي'"/></h1>
            <div class="company-tagline"><t t-esc="$company.tagline or 'نظام إدارة موارد المؤسسات'"/></div>
            <div class="company-details">
                <t t-esc="$company.street or ''"/> <t t-esc="$company.street2 or ''"/><br/>
                <t t-esc="$company.city or ''"/> <t t-esc="$company.state_id_display or ''"/> <t t-esc="$company.zip or ''"/><br/>
                <t t-esc="$company.country_id_display or ''"/><br/>
                ت: <t t-esc="$company.phone or ''"/> | إ: <t t-esc="$company.email or ''"/>
            </div>
        </div>
        <div class="doc-title-box" style="background:#2c3e50;">
            <div class="doc-title"><t t-if="$doc.move_type == 'out_invoice'">فاتورة مبيعات</t><t t-else="">فاتورة مشتريات</t></div>
            <div class="doc-subtitle"><t t-if="$doc.move_type == 'out_invoice'">Customer Invoice</t><t t-else="">Vendor Bill</t></div>
            <div class="doc-number"><t t-esc="$doc.name"/></div>
        </div>
    </div>

    <div class="partners-row">
        <div class="partner-box">
            <div class="partner-box-title"><t t-if="$doc.move_type == 'out_invoice'">من: المورد</t><t t-else="">من: العميل</t></div>
            <div class="partner-name"><t t-esc="$company.name or 'شركتي'"/></div>
            <div class="partner-detail"><span class="partner-label">العنوان:</span> <t t-esc="$company.street or ''"/>, <t t-esc="$company.city or ''"/></div>
            <div class="partner-detail"><span class="partner-label">الضريبية:</span> <t t-esc="$company.vat or ''"/></div>
        </div>
        <div class="partner-box">
            <div class="partner-box-title"><t t-if="$doc.move_type == 'out_invoice'">إلى: العميل</t><t t-else="">إلى: المورد</t></div>
            <div class="partner-name"><t t-esc="$doc.partner_id_display or ''"/></div>
            <t t-set="partner" t-value="$doc.partner_id"/>
            <t t-if="partner">
                <div class="partner-detail"><span class="partner-label">العنوان:</span> <t t-esc="partner.street or ''"/>, <t t-esc="partner.city or ''"/></div>
                <div class="partner-detail"><span class="partner-label">الضريبية:</span> <t t-esc="partner.vat or ''"/></div>
                <div class="partner-detail"><span class="partner-label">الهاتف:</span> <t t-esc="partner.phone or ''"/></div>
                <div class="partner-detail"><span class="partner-label">البريد:</span> <t t-esc="partner.email or ''"/></div>
            </t>
        </div>
    </div>

    <div class="doc-meta">
        <div class="meta-group">
            <div class="meta-row"><span class="meta-label">تاريخ الفاتورة</span><span class="meta-value"><t t-esc="$doc.invoice_date"/></span></div>
            <div class="meta-row"><span class="meta-label">تاريخ الاستحقاق</span><span class="meta-value"><t t-esc="$doc.invoice_date_due or '-'"/></span></div>
            <div class="meta-row"><span class="meta-label">المرجع</span><span class="meta-value"><t t-esc="$doc.ref or '-'"/></span></div>
            <div class="meta-row"><span class="meta-label">طريقة الدفع</span><span class="meta-value"><t t-esc="$doc.payment_method_display or '-'"/></span></div>
        </div>
        <div class="meta-group" style="text-align: left;">
            <div class="meta-row" style="flex-direction: row-reverse;">
                <span class="meta-label">الحالة</span>
                <span class="meta-value"><span class="state-badge state"><t t-esc="$doc.state"/></span></span>
            </div>
            <div class="meta-row" style="flex-direction: row-reverse;">
                <span class="meta-label">العملة</span><span class="meta-value"><t t-esc="$doc.currency_id_display or ''"/></span>
            </div>
            <div class="meta-row" style="flex-direction: row-reverse;">
                <span class="meta-label">المجلة</span><span class="meta-value"><t t-esc="$doc.journal_id_display or ''"/></span>
            </div>
            <div class="meta-row" style="flex-direction: row-reverse;">
                <span class="meta-label">المحاسب</span><span class="meta-value"><t t-esc="$doc.user_id_display or ''"/></span>
            </div>
        </div>
    </div>

    <table class="lines-table">
        <thead>
            <tr>
                <th class="col-seq">#</th>
                <th class="col-product" style="width: 45%;">المنتج / الخدمة / الوصف</th>
                <th class="col-qty text-center">الكمية</th>
                <th class="col-price text-center">سعر الوحدة</th>
                <th class="col-tax text-center">الضريبة (%)</th>
                <th class="col-subtotal text-center">الإجمالي</th>
            </tr>
        </thead>
        <tbody>
            <t t-foreach="$doc.invoice_line_ids" t-as="line">
                <tr>
                    <td class="text-center"><t t-esc="$line.sequence or loop.index"/></td>
                    <td class="text-left">
                        <div class="product-name"><t t-esc="$line.name"/></div>
                        <t t-if="line.product_id_display"><div class="product-desc">منتج: <t t-esc="$line.product_id_display"/></div></t>
                    </td>
                    <td class="text-center">
                        <t t-esc="'{:,.2f}'.format($line.quantity or 0)"/>
                        <t t-if="line.uom_id_display"><span class="qty-uom"> <t t-esc="$line.uom_id_display"/></span></t>
                    </td>
                    <td class="text-center"><t t-esc="'{:,.2f}'.format($line.price_unit or 0)"/></td>
                    <td class="text-center"><t t-esc="'{:,.1f}'.format($line.tax_percent or 0)"/>%</td>
                    <td class="text-center"><t t-esc="'{:,.2f}'.format($line.price_subtotal or 0)"/></td>
                </tr>
            </t>
        </tbody>
    </table>

    <div class="totals-section">
        <table class="totals-table">
            <tr class="subtotal-row"><td class="label">المجموع قبل الضريبة</td><td class="value"><t t-esc="'{:,.2f}'.format($doc.amount_untaxed or 0)"/></td></tr>
            <t t-foreach="$doc.tax_totals" t-as="tax">
                <tr class="tax-row"><td class="label">ضريبة <t t-esc="$tax.name"/> (<t t-esc="'{:,.1f}'.format($tax.percent or 0)"/>%)</td><td class="value"><t t-esc="'{:,.2f}'.format($tax.amount or 0)"/></td></tr>
            </t>
            <t t-if="$doc.amount_residual > 0">
            <tr class="subtotal-row"><td class="label">المدفوع</td><td class="value"><t t-esc="'{:,.2f}'.format($doc.amount_total - $doc.amount_residual or 0)"/></td></tr>
            <tr class="subtotal-row"><td class="label">المتبقي</td><td class="value"><t t-esc="'{:,.2f}'.format($doc.amount_residual or 0)"/></td></tr>
            </t>
            <tr class="total-row"><td class="label">الإجمالي</td><td class="value"><t t-esc="'{:,.2f}'.format($doc.amount_total or 0)"/></td></tr>
        </table>
    </div>

    <t t-if="$doc.narration">
    <div class="notes-section">
        <div class="notes-title">ملاحظات</div>
        <div class="notes-content"><t t-esc="$doc.narration"/></div>
    </div>
    </t>

    <div class="doc-footer">
        <div class="footer-left"><div><t t-esc="$company.name"/></div><div><t t-esc="$company.website or ''"/></div></div>
        <div class="footer-center"><div>صفحة <span class="page-info">1</span> من <span class="page-info">1</span></div><div>تم الطباعة في: <t t-esc="time.datetime.now().strftime('%Y-%m-%d %H:%M')"/></div></div>
        <div class="footer-right"><div>المستخدم: <t t-esc="$user.name"/></div></div>
    </div>
</div>""" + "</templates>"
            })
            ReportAction.create({
                "name": "الفاتورة", "model": "account.move", "report_name": "account.report_invoice",
                "report_type": "qweb-pdf", "multi": True,
                "print_report_name": "'Invoice - ' + object.name",
            })
        
        # Purchase Order Report - Odoo Style
        if not QWeb.search([["key", "=", "purchase.report_purchaseorder"]], limit=1):
            QWeb.create({
                "name": "تقرير أمر الشراء", "key": "purchase.report_purchaseorder", "model": "purchase.order",
                "arch": "<templates>" + BASE_STYLE + """<div class="report">
    <div class="doc-header">
        <div class="company-info">
            <h1 class="company-name"><t t-esc="$company.name or 'شركتي'"/></h1>
            <div class="company-tagline"><t t-esc="$company.tagline or 'نظام إدارة موارد المؤسسات'"/></div>
            <div class="company-details">
                <t t-esc="$company.street or ''"/> <t t-esc="$company.street2 or ''"/><br/>
                <t t-esc="$company.city or ''"/> <t t-esc="$company.state_id_display or ''"/> <t t-esc="$company.zip or ''"/><br/>
                <t t-esc="$company.country_id_display or ''"/><br/>
                ت: <t t-esc="$company.phone or ''"/> | إ: <t t-esc="$company.email or ''"/>
            </div>
        </div>
        <div class="doc-title-box" style="background: #8e44ad;">
            <div class="doc-title">أمر شراء</div>
            <div class="doc-subtitle">Purchase Order</div>
            <div class="doc-number"><t t-esc="$doc.name"/></div>
        </div>
    </div>

    <div class="partners-row">
        <div class="partner-box">
            <div class="partner-box-title">من: الشركة</div>
            <div class="partner-name"><t t-esc="$company.name or 'شركتي'"/></div>
            <div class="partner-detail"><span class="partner-label">العنوان:</span> <t t-esc="$company.street or ''"/>, <t t-esc="$company.city or ''"/></div>
            <div class="partner-detail"><span class="partner-label">الضريبية:</span> <t t-esc="$company.vat or ''"/></div>
        </div>
        <div class="partner-box">
            <div class="partner-box-title">إلى: المورد</div>
            <div class="partner-name"><t t-esc="$doc.partner_id_display or ''"/></div>
            <t t-set="partner" t-value="$doc.partner_id"/>
            <t t-if="partner">
                <div class="partner-detail"><span class="partner-label">العنوان:</span> <t t-esc="partner.street or ''"/>, <t t-esc="partner.city or ''"/></div>
                <div class="partner-detail"><span class="partner-label">الضريبية:</span> <t t-esc="partner.vat or ''"/></div>
                <div class="partner-detail"><span class="partner-label">الهاتف:</span> <t t-esc="partner.phone or ''"/></div>
                <div class="partner-detail"><span class="partner-label">البريد:</span> <t t-esc="partner.email or ''"/></div>
            </t>
        </div>
    </div>

    <div class="doc-meta">
        <div class="meta-group">
            <div class="meta-row"><span class="meta-label">تاريخ الأمر</span><span class="meta-value"><t t-esc="$doc.date_order"/></span></div>
            <div class="meta-row"><span class="meta-label">المشرف</span><span class="meta-value"><t t-esc="$doc.user_id_display or ''"/></span></div>
            <div class="meta-row"><span class="meta-label">المرجع</span><span class="meta-value"><t t-esc="$doc.partner_ref or '-'"/></span></div>
            <div class="meta-row"><span class="meta-label">المستودع</span><span class="meta-value"><t t-esc="$doc.picking_type_id_display or ''"/></span></div>
        </div>
        <div class="meta-group" style="text-align: left;">
            <div class="meta-row" style="flex-direction: row-reverse;">
                <span class="meta-label">الحالة</span>
                <span class="meta-value"><span class="state-badge state"><t t-esc="$doc.state"/></span></span>
            </div>
            <div class="meta-row" style="flex-direction: row-reverse;">
                <span class="meta-label">العملة</span><span class="meta-value"><t t-esc="$doc.currency_id_display or ''"/></span>
            </div>
            <div class="meta-row" style="flex-direction: row-reverse;">
                <span class="meta-label">شروط الدفع</span><span class="meta-value"><t t-esc="$doc.payment_term_id_display or ''"/></span>
            </div>
            <div class="meta-row" style="flex-direction: row-reverse;">
                <span class="meta-label">الشركة</span><span class="meta-value"><t t-esc="$doc.company_id_display or ''"/></span>
            </div>
        </div>
    </div>

    <table class="lines-table">
        <thead>
            <tr>
                <th class="col-seq">#</th>
                <th class="col-product">المنتج / الوصف</th>
                <th class="col-qty text-center">الكمية</th>
                <th class="col-price text-center">سعر الوحدة</th>
                <th class="col-tax text-center">الضريبة (%)</th>
                <th class="col-subtotal text-center">الإجمالي</th>
            </tr>
        </thead>
        <tbody>
            <t t-foreach="$doc.order_line" t-as="line">
                <tr>
                    <td class="text-center"><t t-esc="$line.sequence"/></td>
                    <td class="text-left">
                        <div class="product-name"><t t-esc="$line.product_id_display or $line.name"/></div>
                        <t t-if="line.description"><div class="product-desc"><t t-esc="$line.description"/></div></t>
                    </td>
                    <td class="text-center">
                        <t t-esc="'{:,.2f}'.format($line.product_qty or 0)"/>
                        <t t-if="line.product_uom_display"><span class="qty-uom"> <t t-esc="$line.product_uom_display"/></span></t>
                    </td>
                    <td class="text-center"><t t-esc="'{:,.2f}'.format($line.price_unit or 0)"/></td>
                    <td class="text-center"><t t-esc="'{:,.1f}'.format($line.tax_percent or 0)"/>%</td>
                    <td class="text-center"><t t-esc="'{:,.2f}'.format($line.price_subtotal or 0)"/></td>
                </tr>
            </t>
        </tbody>
    </table>

    <div class="totals-section">
        <table class="totals-table">
            <tr class="subtotal-row"><td class="label">المجموع قبل الضريبة</td><td class="value"><t t-esc="'{:,.2f}'.format($doc.amount_untaxed or 0)"/></td></tr>
            <t t-foreach="$doc.tax_totals" t-as="tax">
                <tr class="tax-row"><td class="label">ضريبة <t t-esc="$tax.name"/> (<t t-esc="'{:,.1f}'.format($tax.percent or 0)"/>%)</td><td class="value"><t t-esc="'{:,.2f}'.format($tax.amount or 0)"/></td></tr>
            </t>
            <tr class="total-row"><td class="label">الإجمالي</td><td class="value"><t t-esc="'{:,.2f}'.format($doc.amount_total or 0)"/></td></tr>
        </table>
    </div>

    <t t-if="$doc.notes">
    <div class="notes-section">
        <div class="notes-title">ملاحظات / شروط</div>
        <div class="notes-content"><t t-esc="$doc.notes"/></div>
    </div>
    </t>

    <div class="doc-footer">
        <div class="footer-left"><div><t t-esc="$company.name"/></div><div><t t-esc="$company.website or ''"/></div></div>
        <div class="footer-center"><div>صفحة <span class="page-info">1</span> من <span class="page-info">1</span></div><div>تم الطباعة في: <t t-esc="time.datetime.now().strftime('%Y-%m-%d %H:%M')"/></div></div>
        <div class="footer-right"><div>المستخدم: <t t-esc="$user.name"/></div></div>
    </div>
</div>""" + "</templates>"
            })
            ReportAction.create({
                "name": "أمر الشراء", "model": "purchase.order", "report_name": "purchase.report_purchaseorder",
                "report_type": "qweb-pdf", "multi": True,
                "print_report_name": "'Purchase Order - ' + object.name",
            })
        
        # Stock Picking Report (Receipt/Delivery)
        if not QWeb.search([["key", "=", "stock.report_picking"]], limit=1):
            QWeb.create({
                "name": "تقرير إذن نقل", "key": "stock.report_picking", "model": "stock.picking",
                "arch": "<templates>" + BASE_STYLE + """<div class="report">
    <div class="doc-header">
        <div class="company-info">
            <h1 class="company-name"><t t-esc="$company.name or 'شركتي'"/></h1>
            <div class="company-tagline"><t t-esc="$company.tagline or 'نظام إدارة موارد المؤسسات'"/></div>
            <div class="company-details">
                <t t-esc="$company.street or ''"/> <t t-esc="$company.street2 or ''"/><br/>
                <t t-esc="$company.city or ''"/> <t t-esc="$company.state_id_display or ''"/> <t t-esc="$company.zip or ''"/><br/>
                <t t-esc="$company.country_id_display or ''"/><br/>
                ت: <t t-esc="$company.phone or ''"/> | إ: <t t-esc="$company.email or ''"/>
            </div>
        </div>
        <div class="doc-title-box" style="background:#2c3e50;">
            <div class="doc-title"><t t-if="$doc.picking_type == 'incoming'">إذن استلام</t><t t-elif="$doc.picking_type == 'outgoing'">إذن شحن</t><t t-elif="$doc.picking_type == 'internal'">إذن نقل داخلي</t><t t-elif="$doc.picking_type == 'production'">إذن صرف للإنتاج</t><t t-else="">إذن نقل</t></div>
            <div class="doc-subtitle"><t t-if="$doc.picking_type == 'incoming'">Receipt</t><t t-elif="$doc.picking_type == 'outgoing'">Delivery</t><t t-elif="$doc.picking_type == 'internal'">Internal Transfer</t><t t-elif="$doc.picking_type == 'production'">Manufacturing Issue</t><t t-else="">Transfer</t></div>
            <div class="doc-number"><t t-esc="$doc.name"/></div>
        </div>
    </div>

    <div class="partners-row">
        <div class="partner-box">
            <div class="partner-box-title"><t t-if="$doc.picking_type == 'incoming'">المورد</t><t t-elif="$doc.picking_type == 'outgoing'">العميل</t><t t-else="">جهة الاتصال</t></div>
            <div class="partner-name"><t t-esc="$doc.partner_id_display or '-'"/></div>
            <t t-set="partner" t-value="$doc.partner_id"/>
            <t t-if="partner">
                <div class="partner-detail"><span class="partner-label">العنوان:</span> <t t-esc="partner.street or ''"/>, <t t-esc="partner.city or ''"/></div>
                <div class="partner-detail"><span class="partner-label">الهاتف:</span> <t t-esc="partner.phone or ''"/></div>
            </t>
        </div>
        <div class="partner-box">
            <div class="partner-box-title">المستودع</div>
            <t t-set="src" t-value="$doc.location_id"/>
            <t t-set="dst" t-value="$doc.location_dest_id"/>
            <t t-if="src">
                <div class="partner-detail"><span class="partner-label">من:</span> <t t-esc="src.complete_name or src.name or ''"/></div>
            </t>
            <t t-if="dst">
                <div class="partner-detail"><span class="partner-label">إلى:</span> <t t-esc="dst.complete_name or dst.name or ''"/></div>
            </t>
            <div class="partner-detail"><span class="partner-label">الموعد:</span> <t t-esc="$doc.scheduled_date or ''"/></div>
        </div>
    </div>

    <div class="doc-meta">
        <div class="meta-group">
            <div class="meta-row"><span class="meta-label">النوع</span><span class="meta-value"><t t-esc="$doc.picking_type"/></span></div>
            <div class="meta-row"><span class="meta-label">الحالة</span><span class="meta-value"><span class="state-badge state"><t t-esc="$doc.state"/></span></span></div>
            <div class="meta-row"><span class="meta-label">المسؤول</span><span class="meta-value"><t t-esc="$doc.user_id_display or ''"/></span></div>
        </div>
        <div class="meta-group" style="text-align: left;">
            <div class="meta-row" style="flex-direction: row-reverse;">
                <span class="meta-label">المرجع</span><span class="meta-value"><t t-esc="$doc.origin or '-'"/></span>
            </div>
            <div class="meta-row" style="flex-direction: row-reverse;">
                <span class="meta-label">الشركة</span><span class="meta-value"><t t-esc="$doc.company_id_display or ''"/></span>
            </div>
        </div>
    </div>

    <table class="lines-table">
        <thead>
            <tr>
                <th class="col-seq">#</th>
                <th class="col-product">المنتج</th>
                <th class="col-qty text-center">الوحدة</th>
                <th class="col-qty text-center">الكمية المطلوبة</th>
                <th class="col-qty text-center">الكمية المنجزة</th>
                <th class="col-qty text-center">الدفعة</th>
            </tr>
        </thead>
        <tbody>
            <t t-foreach="$doc.move_ids" t-as="move">
                <tr>
                    <td class="text-center"><t t-esc="move.sequence or loop.index"/></td>
                    <td class="text-left">
                        <div class="product-name"><t t-esc="move.product_id_display or move.name"/></div>
                        <t t-if="move.description"><div class="product-desc"><t t-esc="$move.description"/></div></t>
                    </td>
                    <td class="text-center"><t t-esc="move.uom_id_display or ''"/></td>
                    <td class="text-center"><t t-esc="'{:,.2f}'.format($move.product_uom_qty or 0)"/></td>
                    <td class="text-center"><t t-esc="'{:,.2f}'.format($move.quantity_done or 0)"/></td>
                    <td class="text-center"><t t-esc="move.lot_id_display or ''"/></td>
                </tr>
            </t>
        </tbody>
    </table>

    <t t-if="$doc.note">
    <div class="notes-section">
        <div class="notes-title">ملاحظات</div>
        <div class="notes-content"><t t-esc="$doc.note"/></div>
    </div>
    </t>

    <div class="doc-footer">
        <div class="footer-left"><div><t t-esc="$company.name"/></div><div><t t-esc="$company.website or ''"/></div></div>
        <div class="footer-center"><div>صفحة <span class="page-info">1</span> من <span class="page-info">1</span></div><div>تم الطباعة في: <t t-esc="time.datetime.now().strftime('%Y-%m-%d %H:%M')"/></div></div>
        <div class="footer-right"><div>المستخدم: <t t-esc="$user.name"/></div></div>
    </div>
</div>""" + "</templates>"
            })
            ReportAction.create({
                "name": "إذن نقل", "model": "stock.picking", "report_name": "stock.report_picking",
                "report_type": "qweb-pdf", "multi": True,
                "print_report_name": "'Picking - ' + object.name",
            })
        
        # Stock Inventory Report
        if not QWeb.search([["key", "=", "stock.report_inventory"]], limit=1):
            QWeb.create({
                "name": "تقرير جرد", "key": "stock.report_inventory", "model": "stock.inventory",
                "arch": "<templates>" + BASE_STYLE + """<div class="report">
    <div class="doc-header">
        <div class="company-info">
            <h1 class="company-name"><t t-esc="$company.name or 'شركتي'"/></h1>
            <div class="company-tagline"><t t-esc="$company.tagline or 'نظام إدارة موارد المؤسسات'"/></div>
            <div class="company-details">
                <t t-esc="$company.street or ''"/> <t t-esc="$company.street2 or ''"/><br/>
                <t t-esc="$company.city or ''"/> <t t-esc="$company.state_id_display or ''"/> <t t-esc="$company.zip or ''"/><br/>
                <t t-esc="$company.country_id_display or ''"/><br/>
                ت: <t t-esc="$company.phone or ''"/> | إ: <t t-esc="$company.email or ''"/>
            </div>
        </div>
        <div class="doc-title-box" style="background: #2c3e50;">
            <div class="doc-title">محضر جرد</div>
            <div class="doc-subtitle">Inventory Count</div>
            <div class="doc-number"><t t-esc="$doc.name"/></div>
        </div>
    </div>

    <div class="partners-row">
        <div class="partner-box">
            <div class="partner-box-title">المستودع</div>
            <t t-set="loc" t-value="$doc.location_id"/>
            <t t-if="loc">
                <div class="partner-name"><t t-esc="loc.complete_name or loc.name or ''"/></div>
            </t>
        </div>
        <div class="partner-box">
            <div class="partner-box-title">المسؤول</div>
            <div class="partner-name"><t t-esc="$doc.user_id_display or ''"/></div>
            <div class="partner-detail"><span class="partner-label">التاريخ:</span> <t t-esc="$doc.date or ''"/></div>
            <div class="partner-detail"><span class="partner-label">الحالة:</span> <span class="state-badge state"><t t-esc="$doc.state"/></span></div>
        </div>
    </div>

    <table class="lines-table">
        <thead>
            <tr>
                <th class="col-seq">#</th>
                <th class="col-product">المنتج</th>
                <th class="col-qty text-center">المتوقع</th>
                <th class="col-qty text-center">المعدود</th>
                <th class="col-qty text-center">الفرق</th>
            </tr>
        </thead>
        <tbody>
            <t t-foreach="$doc.line_ids" t-as="line">
                <tr>
                    <td class="text-center"><t t-esc="line.sequence or loop.index"/></td>
                    <td class="text-left"><div class="product-name"><t t-esc="line.product_id_display or ''"/></div></td>
                    <td class="text-center"><t t-esc="'{:,.2f}'.format($line.theoretical_qty or 0)"/></td>
                    <td class="text-center"><t t-esc="'{:,.2f}'.format($line.counted_qty or 0)"/></td>
                    <td class="text-center"><t t-esc="'{:,.2f}'.format($line.difference or 0)"/></td>
                </tr>
            </t>
        </tbody>
    </table>

    <div class="doc-footer">
        <div class="footer-left"><div><t t-esc="$company.name"/></div><div><t t-esc="$company.website or ''"/></div></div>
        <div class="footer-center"><div>صفحة <span class="page-info">1</span> من <span class="page-info">1</span></div><div>تم الطباعة في: <t t-esc="time.datetime.now().strftime('%Y-%m-%d %H:%M')"/></div></div>
        <div class="footer-right"><div>المستخدم: <t t-esc="$user.name"/></div></div>
    </div>
</div>""" + "</templates>"
            })
            ReportAction.create({
                "name": "محضر جرد", "model": "stock.inventory", "report_name": "stock.report_inventory",
                "report_type": "qweb-pdf", "multi": True,
                "print_report_name": "'Inventory - ' + object.name",
            })
        
        # POS Receipt Report
        if not QWeb.search([["key", "=", "pos.report_receipt"]], limit=1):
            QWeb.create({
                "name": "إيصال نقطة بيع", "key": "pos.report_receipt", "model": "pos.order",
                "arch": "<templates>" + BASE_STYLE + """<div class="report">
    <div class="doc-header">
        <div class="company-info">
            <h1 class="company-name"><t t-esc="$company.name or 'شركتي'"/></h1>
            <div class="company-tagline"><t t-esc="$company.tagline or 'نظام إدارة موارد المؤسسات'"/></div>
            <div class="company-details">
                <t t-esc="$company.street or ''"/> <t t-esc="$company.street2 or ''"/><br/>
                <t t-esc="$company.city or ''"/> <t t-esc="$company.state_id_display or ''"/> <t t-esc="$company.zip or ''"/><br/>
                <t t-esc="$company.country_id_display or ''"/><br/>
                ت: <t t-esc="$company.phone or ''"/> | إ: <t t-esc="$company.email or ''"/>
            </div>
        </div>
        <div class="doc-title-box" style="background: #27ae60;">
            <div class="doc-title">إيصال نقطة بيع</div>
            <div class="doc-subtitle">POS Receipt</div>
            <div class="doc-number"><t t-esc="$doc.name"/></div>
        </div>
    </div>
    <div style="text-align:center;margin:4px 0 8px"><svg class="pos-barcode" t-att-data-code="$doc.name" width="190" height="46"></svg></div>

    <div class="partners-row">
        <div class="partner-box">
            <div class="partner-box-title">الجلسة</div>
            <div class="partner-name"><t t-esc="$doc.session_id_display or ''"/></div>
        </div>
        <div class="partner-box">
            <div class="partner-box-title">الكاشير</div>
            <div class="partner-name"><t t-esc="$doc.user_id_display or ''"/></div>
            <div class="partner-detail"><span class="partner-label">التاريخ:</span> <t t-esc="$doc.date_order or ''"/></div>
            <div class="partner-detail"><span class="partner-label">الحالة:</span> <span class="state-badge state"><t t-esc="$doc.state"/></span></div>
        </div>
    </div>

    <table class="lines-table">
        <thead>
            <tr>
                <th class="col-seq">#</th>
                <th class="col-product">المنتج</th>
                <th class="col-qty text-center">الكمية</th>
                <th class="col-price text-center">السعر</th>
                <th class="col-subtotal text-center">الإجمالي</th>
            </tr>
        </thead>
        <tbody>
            <t t-foreach="$doc.lines" t-as="line">
                <tr>
                    <td class="text-center"><t t-esc="line.sequence or loop.index"/></td>
                    <td class="text-left"><div class="product-name"><t t-esc="line.product_id_display or line.name"/></div></td>
                    <td class="text-center"><t t-esc="'{:,.2f}'.format($line.qty or 0)"/></td>
                    <td class="text-center"><t t-esc="'{:,.2f}'.format($line.price_unit or 0)"/></td>
                    <td class="text-center"><t t-esc="'{:,.2f}'.format($line.price_total or 0)"/></td>
                </tr>
            </t>
        </tbody>
    </table>

    <div class="totals-section">
        <table class="totals-table">
            <tr class="subtotal-row"><td class="label">قبل الضريبة</td><td class="value"><t t-esc="'{:,.2f}'.format($doc.amount_untaxed or 0)"/></td></tr>
            <tr class="tax-row"><td class="label">الضريبة</td><td class="value"><t t-esc="'{:,.2f}'.format($doc.amount_tax or 0)"/></td></tr>
            <tr class="total-row"><td class="label">الإجمالي</td><td class="value"><t t-esc="'{:,.2f}'.format($doc.amount_total or 0)"/></td></tr>
            <tr class="subtotal-row"><td class="label">المدفوع</td><td class="value"><t t-esc="'{:,.2f}'.format($doc.amount_paid or 0)"/></td></tr>
            <t t-if="$doc.amount_paid > $doc.amount_total">
            <tr class="subtotal-row"><td class="label">الباقي للعميل</td><td class="value"><t t-esc="'{:,.2f}'.format($doc.amount_paid - $doc.amount_total or 0)"/></td></tr>
            </t>
        </table>
    </div>

    <div class="doc-footer">
        <div class="footer-left"><div><t t-esc="$company.name"/></div><div><t t-esc="$company.website or ''"/></div></div>
        <div class="footer-center"><div>صفحة <span class="page-info">1</span> من <span class="page-info">1</span></div><div>تم الطباعة في: <t t-esc="time.datetime.now().strftime('%Y-%m-%d %H:%M')"/></div></div>
        <div class="footer-right"><div>المستخدم: <t t-esc="$user.name"/></div></div>
    </div>
</div>""" + "</templates>"
            })
            ReportAction.create({
                "name": "إيصال نقطة بيع", "model": "pos.order", "report_name": "pos.report_receipt",
                "report_type": "qweb-pdf", "multi": True,
                "print_report_name": "'POS Receipt - ' + object.name",
            })

class RecordRule(BaseModel):
    """Record rule (قاعدة سجلات) like Odoo: restrict rows by domain."""
    _name = "record.rule"
    _description = "قاعدة سجلات"
    name = f.Char(string="الاسم", required=True)
    model = f.Char(string="النموذج", required=True)
    domain = f.Text(string="المجال (JSON)")
    groups = f.Many2many("res.groups", string="المجموعات")
    global_rule = f.Boolean(string="لكل المستخدمين")


class IrFilters(BaseModel):
    """Saved filters/views per user per model (مثل Odoo ir.filters)."""
    _name = "ir.filters"
    _description = "فلتر محفوظ"
    name = f.Char(string="الاسم", required=True)
    model = f.Char(string="النموذج", required=True)
    domain = f.Text(string="المجال (JSON)", default="[]")
    context = f.Text(string="السياق (JSON)", default="{}")
    sort = f.Text(string="الترتيب (JSON)", default="[]")
    user_id = f.Many2one("res.users", string="المستخدم", required=True)
    is_default = f.Boolean(string="افتراضي", default=False)
    action_id = f.Many2one("ir.actions.act_window", string="الإجراء")
    _order = "model, name"
    _sql_constraints = [("name_model_user_uniq", "UNIQUE(name, model, user_id)", "اسم الفلتر مستخدم مسبقاً لهذا النموذج والمستخدم")]


class IrActionsActWindow(BaseModel):
    """Window action (مثل Odoo ir.actions.act_window)."""
    _name = "ir.actions.act_window"
    _description = "إجراء نافذة"
    name = f.Char(string="الاسم", required=True)
    res_model = f.Char(string="النموذج")
    domain = f.Text(string="المجال (JSON)", default="[]")
    context = f.Text(string="السياق (JSON)", default="{}")
    _order = "name"


class IrConfigParameter(BaseModel):
    """System parameters (مثل Odoo ir.config_parameter): key/value store."""
    _name = "ir.config_parameter"
    _description = "معامل إعدادات"
    key = f.Char(string="المفتاح", required=True)
    value = f.Text(string="القيمة")
    _order = "key"
    _sql_constraints = [("key_uniq", "UNIQUE(key)", "المفتاح موجود مسبقاً.")]

    @classmethod
    def get_param(cls, key, default=None):
        found = cls.search([("key", "=", key)], limit=1)
        if found:
            return cls.read(found[0], load=False)[0].get("value")
        return default

    @classmethod
    def set_param(cls, key, value):
        found = cls.search([("key", "=", key)], limit=1)
        if found:
            cls.write(found[0], {"value": value})
            return found[0]
        return cls.create({"key": key, "value": value})


class MailMessage(BaseModel):
    """Chatter messages: notes, emails, system notifications on any record."""
    _name = "mail.message"
    _description = "رسالة / مناقشة"
    model = f.Char(string="النموذج", required=True)
    res_id = f.Integer(string="رقم السجل", required=True)
    message_type = f.Selection([
        ("comment", "تعليق"), ("email", "بريد إلكتروني"), ("notification", "إشعار")
    ], string="النوع", default="comment")
    body = f.Text(string="المحتوى")
    author_id = f.Many2one("res.partner", string="المؤلف")
    email_from = f.Char(string="من (بريد)")
    subject = f.Char(string="الموضوع")
    parent_id = f.Many2one("mail.message", string="الرد على")
    subtype = f.Char(string="النوع الفرعي")
    date = f.DateTime(string="التاريخ")
    _order = "id desc"
    _sql_constraints = [("model_res_id_idx", "INDEX", "model, res_id")]

    @classmethod
    def post(cls, model, res_id, body, author_id=None, message_type="comment",
             parent_id=None):
        import datetime
        return cls.create({"model": model, "res_id": res_id, "body": body,
                           "author_id": author_id, "message_type": message_type,
                           "parent_id": parent_id,
                           "date": datetime.datetime.now().isoformat()})


class MailActivity(BaseModel):
    """Activities / Tasks linked to records (calls, meetings, emails, todos)."""
    _name = "mail.activity"
    _description = "نشاط / مهمة"
    activity_type = f.Selection([
        ("call", "مكالمة"), ("meeting", "اجتماع"), ("email", "بريد"), ("todo", "مهمة")
    ], string="النوع", required=True, default="todo")
    summary = f.Char(string="الملخص", required=True)
    note = f.Text(string="ملاحظات")
    model = f.Char(string="النموذج", required=True)
    res_id = f.Integer(string="رقم السجل", required=True)
    user_id = f.Many2one("res.users", string="المسؤول", required=True)
    date_deadline = f.Date(string="تاريخ الاستحقاق", required=True)
    state = f.Selection([
        ("planned", "مخطط"), ("done", "منجز"), ("cancel", "ملغي")
    ], string="الحالة", default="planned")
    recommended_activity_type = f.Many2one("mail.activity.type", string="النشاط الموصى به تالياً")
    _order = "date_deadline, id"


class MailActivityType(BaseModel):
    """Activity type configuration (call, meeting, email, todo with icons/colors)."""
    _name = "mail.activity.type"
    _description = "نوع نشاط"
    name = f.Char(string="الاسم", required=True)
    category = f.Selection([
        ("default", "افتراضي"), ("call", "مكالمة"), ("meeting", "اجتماع"), ("email", "بريد"), ("todo", "مهمة")
    ], string="الفئة", default="default")
    icon = f.Char(string="أيقونة", default="📋")
    color = f.Integer(string="اللون", default=1)
    delay_count = f.Integer(string="تأخير (أيام)", default=0)
    delay_unit = f.Selection([("days", "أيام"), ("weeks", "أسابيع"), ("months", "أشهر")], string="وحدة التأخير", default="days")
    recommended_activity_type = f.Many2one("mail.activity.type", string="النشاط الموصى به تالياً")
    _order = "category, name"


    _order = "name"


class ReportPaperformat(BaseModel):
    """Paper format configuration for reports."""
    _name = "report.paperformat"
    _description = "تنسيق ورق التقرير"
    name = f.Char(string="الاسم", required=True)
    default = f.Boolean(string="افتراضي", default=False)
    format = f.Selection([
        ("A4", "A4"), ("Letter", "Letter"), ("Legal", "Legal"),
        ("A3", "A3"), ("A5", "A5"), ("B4", "B4"), ("B5", "B5")
    ], string="الحجم", default="A4")
    orientation = f.Selection([("Portrait", "عمودي"), ("Landscape", "أفقي")], string="الاتجاه", default="Portrait")
    margin_top = f.Float(string="هامش علوي (مم)", default=20)
    margin_bottom = f.Float(string="هامش سفلي (مم)", default=20)
    margin_left = f.Float(string="هامش أيمن (مم)", default=15)
    margin_right = f.Float(string="هامش أيسر (مم)", default=15)
    header_line = f.Boolean(string="خط رأس الصفحة", default=False)
    header_spacing = f.Float(string="مسافة الرأس", default=5)
    footer_line = f.Boolean(string="خط تذييل الصفحة", default=False)
    footer_spacing = f.Float(string="مسافة التذييل", default=5)
    _order = "name"


class IrQWeb(BaseModel):
    """QWeb template engine for reports (stores template XML/HTML)."""
    _name = "ir.qweb"
    _description = "قوالب QWeb"
    name = f.Char(string="الاسم", required=True)
    key = f.Char(string="المفتاح", required=True)  # e.g., "account.report_invoice"
    arch = f.Text(string="الهيكل (XML/HTML)", required=True)  # QWeb template
    model = f.Char(string="النموذج", required=True)  # Model this template renders for
    _sql_constraints = [("key_uniq", "UNIQUE(key)", "مفتاح القالب مستخدم مسبقاً")]

    @classmethod
    def action_preview(cls, oid):
        """Render this template with the first record of its model (sample).
        Returns a full printable HTML page for the UI preview modal."""
        import html as _html
        from erp import printing, qweb
        from erp.orm import registry
        tpl = cls.read(oid, load=False)[0]
        title = tpl.get("name") or tpl.get("key") or "معاينة"
        Model = registry.get(tpl.get("model") or "")
        if not Model:
            return printing._wrap_print_page(
                "<p>نموذج القالب غير معروف: %s</p>" % _html.escape(str(tpl.get("model"))), title)
        ids = Model.search([], limit=1)
        if not ids:
            return printing._wrap_print_page(
                "<p>لا توجد سجلات في نموذج %s لمعاينة القالب عليها بعد.</p>"
                % _html.escape(str(tpl.get("model"))), title)
        try:
            values = printing._prepare_context(tpl["model"], ids[0])
            engine = qweb.QWebEngine({})
            engine.load_template(tpl["key"], tpl["arch"])
            content = engine.render(tpl["key"], values)
        except Exception as e:
            return printing._wrap_print_page(
                "<p>خطأ في عرض القالب: %s</p>" % _html.escape(str(e)), title)
        return printing._wrap_print_page(content, title)


class IrActionsReport(BaseModel):
    """Report action definition (like Odoo ir.actions.report)."""
    _name = "ir.actions.report"
    _description = "إجراء تقرير"
    name = f.Char(string="الاسم", required=True)
    model = f.Char(string="النموذج", required=True)
    report_name = f.Char(string="اسم التقرير", required=True)  # e.g., "account.report_invoice"
    report_type = f.Selection([("qweb-pdf", "PDF"), ("qweb-html", "HTML")], string="النوع", default="qweb-pdf")
    binding_model_id = f.Many2one("ir.model", string="نموذج الربط")
    binding_type = f.Selection([("report", "تقرير")], string="نوع الربط")
    paperformat_id = f.Many2one("report.paperformat", string="تنسيق الورق")
    multi = f.Boolean(string="متعدد السجلات", default=False)
    print_report_name = f.Char(string="اسم ملف الطباعة (تعبير Python)")  # e.g., "object.name + '.pdf'"
    _order = "name"