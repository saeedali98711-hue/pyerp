"""Base module: company, currency, country, res.partner base, res.users, settings.

This is the foundation every other module depends on.
"""
from erp.orm import BaseModel, registry
from erp import fields as f
import hashlib
import secrets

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
            # customer invoice (receivable) increases invoiced; vendor bill is payable
            invoiced += mv["amount_total"] or 0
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
    _order = "name"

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
        # legacy plaintext fallback
        return secrets.compare_digest(stored, plain)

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
        if cls.check_password(rec.get("password"), password):
            return rec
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
        ResGroups.create({"name": "أمين مخزن", "menu_access": "inventory,mrp"})
        ResGroups.create({"name": "كاشير", "menu_access": "pos"})
        admin = ResUser.search([("login", "=", "admin")], limit=1)
        if admin:
            ResUser.write(admin[0], {"groups": [g_admin]})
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