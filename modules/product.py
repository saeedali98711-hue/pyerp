"""Product module: product categories, products, pricelists, units."""
from erp.orm import BaseModel, registry
from erp import fields as f

manifest = {
    "name": "المنتجات",
    "depends": ["base"],
}


class ProductUom(BaseModel):
    _name = "product.uom"
    _description = "وحدة القياس"
    name = f.Char(string="الاسم", required=True)
    category = f.Char(string="الفئة", default="وحدة")
    _order = "name"


class ProductCategory(BaseModel):
    _name = "product.category"
    _description = "فئة المنتجات"
    name = f.Char(string="الاسم", required=True)
    parent_id = f.Many2one("product.category", string="الفئة الأم")
    _order = "name"


class ProductTemplate(BaseModel):
    _name = "product.template"
    _description = "قالب المنتج"
    name = f.Char(string="الاسم", required=True)
    default_code = f.Char(string="المرجع الداخلي")
    active = f.Boolean(string="نشط", default=True)
    sale_ok = f.Boolean(string="يمكن بيعه", default=True)
    purchase_ok = f.Boolean(string="يمكن شراؤه", default=True)
    type = f.Selection(
        [("consu", "مستهلك"), ("service", "خدمة")],
        string="نوع المنتج", default="consu")
    categ_id = f.Many2one("product.category", string="الفئة")
    uom_id = f.Many2one("product.uom", string="وحدة القياس")
    list_price = f.Float(string="سعر البيع", default=0.0)
    standard_price = f.Float(string="التكلفة", default=0.0)
    currency_id = f.Many2one("res.currency", string="العملة")
    description = f.Text(string="الوصف")
    _order = "name"


def ean13_check_digit(first12):
    """EAN-13 check digit for the first 12 digits (string)."""
    total = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(first12))
    return (10 - total % 10) % 10


def ean13_from_seq(n):
    """Internal in-store EAN-13 (prefix 2) from a sequence number."""
    body = "2" + str(int(n)).zfill(11)[:11]
    return body + str(ean13_check_digit(body))


class ProductProduct(BaseModel):
    _name = "product.product"
    _description = "المنتج"
    name = f.Char(string="الاسم", required=True)
    default_code = f.Char(string="المرجع الداخلي")
    template_id = f.Many2one("product.template", string="القالب")
    categ_id = f.Many2one("product.category", string="الفئة")
    uom_id = f.Many2one("product.uom", string="وحدة القياس")
    type = f.Selection(
        [("consu", "مستهلك"), ("service", "خدمة")],
        string="نوع المنتج", default="consu")
    sale_ok = f.Boolean(string="يمكن بيعه", default=True)
    purchase_ok = f.Boolean(string="يمكن شراؤه", default=True)
    barcode = f.Char(string="الباركود")
    tracking = f.Selection(
        [("none", "غير متتبع"), ("lot", "دفعات (Lot)"), ("serial", "أرقام مسلسلة")],
        string="التتبع", default="none")
    shelf_days = f.Integer(string="العمر الافتراضي (يوم)", default=0)
    taxes_id = f.Many2one("account.tax", string="الضريبة")
    seller_id = f.Many2one("res.partner", string="المورد المفضل")
    list_price = f.Float(string="سعر البيع", default=0.0)
    standard_price = f.Float(string="التكلفة", default=0.0)
    qty_available = f.Float(string="الكمية المتاحة", default=0.0)
    costing_method = f.Selection(
        [("standard", "سعر ثابت"), ("avg", "متوسط مرجح (AVCO)"),
         ("fifo", "أول وارد أول صادر (FIFO)")],
        string="طريقة التقييم", default="avg")
    avg_cost = f.Float(string="متوسط التكلفة", default=0.0)
    stock_value = f.Float(string="قيمة المخزون", default=0.0)
    lead_time = f.Integer(string="مهلة التوريد (يوم)", default=0)
    active = f.Boolean(string="نشط", default=True)
    description = f.Text(string="الوصف")
    _order = "name"

    @classmethod
    def _check_barcode_unique(cls, barcode, exclude_id=None):
        if not barcode:
            return
        for pid in cls.search([("barcode", "=", barcode)]):
            if pid != exclude_id:
                raise ValueError("هذا الباركود مستخدم لمنتج آخر بالفعل: " + str(barcode))

    @classmethod
    def action_generate_barcode(cls, oid):
        """Generate a unique internal EAN-13 barcode (for raw materials
        received without a supplier barcode and for finished products)."""
        rec = cls.read(oid, load=False)[0]
        if rec.get("barcode"):
            return rec["barcode"]
        seq = 0
        for pid in cls.search([]):
            code = cls.read(pid, load=False)[0].get("barcode") or ""
            if len(code) == 13 and code.isdigit() and code.startswith("2"):
                try:
                    seq = max(seq, int(code[1:12]))
                except ValueError:
                    pass
        while True:
            seq += 1
            code = ean13_from_seq(seq)
            if not cls.search([("barcode", "=", code)]):
                break
        cls.write(oid, {"barcode": code})
        return code

    @classmethod
    def write(cls, ids, vals):
        if vals and vals.get("barcode"):
            id_list = ids if isinstance(ids, (list, tuple)) else [ids]
            for pid in id_list:
                cls._check_barcode_unique(vals["barcode"], exclude_id=pid)
        return super().write(ids, vals)

    @classmethod
    def create(cls, vals):
        """Auto-create the product template when none is supplied (Odoo-like)."""
        if vals.get("barcode"):
            cls._check_barcode_unique(vals["barcode"])
        if not vals.get("template_id") and vals.get("name"):
            tpl = registry.get("product.template").create({
                "name": vals["name"],
                "type": vals.get("type", "consu"),
                "sale_ok": vals.get("sale_ok", True),
                "purchase_ok": vals.get("purchase_ok", True),
                "uom_id": vals.get("uom_id"),
                "categ_id": vals.get("categ_id"),
                "list_price": vals.get("list_price", 0.0),
                "standard_price": vals.get("standard_price", 0.0),
            })
            vals["template_id"] = tpl
        return super().create(vals)


class PricelistItem(BaseModel):
    _name = "product.pricelist.item"
    _description = "بند قائمة الأسعار"
    name = f.Char(string="اسم القاعدة")
    pricelist_id = f.Many2one("product.pricelist", string="قائمة الأسعار")
    product_id = f.Many2one("product.product", string="المنتج")
    min_quantity = f.Integer(string="الحد الأدنى للكمية", default=0)
    price = f.Float(string="السعر", default=0.0)
    discount = f.Float(string="الخصم %", default=0.0)


class Pricelist(BaseModel):
    _name = "product.pricelist"
    _description = "قائمة الأسعار"
    name = f.Char(string="الاسم", required=True)
    currency_id = f.Many2one("res.currency", string="العملة")
    active = f.Boolean(string="نشط", default=True)
    items = f.One2many("product.pricelist.item", "pricelist_id", string="القواعد")
    _order = "name"

    @classmethod
    def price_for(cls, pricelist_id, product_id, qty=1.0):
        """Applicable price for a product at a quantity (highest matching tier)."""
        if not pricelist_id:
            return None
        best = None
        best_min = -1.0
        for iid in registry.get("product.pricelist.item").search(
                [("pricelist_id", "=", pricelist_id), ("product_id", "=", product_id)]):
            it = registry.get("product.pricelist.item").read(iid, load=False)[0]
            mnq = it["min_quantity"] or 0
            if qty >= mnq and mnq >= best_min:
                best = it["price"]
                best_min = mnq
        return best


def setup():
    from modules.base import ResCurrency
    from erp.orm import registry
    # default UoM
    if not ProductUom.search([], limit=1):
        ProductUom.create({"name": "وحدة", "category": "وحدة"})
        ProductUom.create({"name": "ساعة", "category": "وقت"})
        ProductUom.create({"name": "كجم", "category": "وزن"})
    for _cn in ["الكل", "مبيعات", "خامات", "منتجات نهائية"]:
        if not ProductCategory.search([("name", "=", _cn)], limit=1):
            ProductCategory.create({"name": _cn})
    uom = ProductUom.search([("name", "=", "وحدة")], limit=1)
    categ = ProductCategory.search([("name", "=", "مبيعات")], limit=1)
    # sample product
    if not registry.get("product.product").search([], limit=1):
        ProductProduct.create({
            "name": "خدمة استشارية",
            "default_code": "SVC001",
            "type": "service",
            "list_price": 100.0,
            "standard_price": 0.0,
            "uom_id": uom[0] if uom else None,
            "categ_id": categ[0] if categ else None,
        })
    # a stockable product with a barcode for inventory demo
    if registry.get("product.product").search_count([("default_code", "=", "PRD001")]) == 0:
        ProductProduct.create({
            "name": "منتج مخزني",
            "default_code": "PRD001",
            "type": "consu",
            "list_price": 25.0,
            "standard_price": 15.0,
            "uom_id": uom[0] if uom else None,
            "categ_id": categ[0] if categ else None,
        })