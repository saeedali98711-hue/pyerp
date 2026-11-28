"""Print/report engine: renders Odoo-like printable HTML documents.

A report is a function that takes a record id and returns a full HTML page.
The browser prints it (Ctrl+P / window.print) or saves it as PDF.
"""
import html
from erp.orm import registry


def _esc(v):
    return html.escape("" if v is None else str(v))


def _money(v, currency="ج.م"):
    try:
        return f"{float(v or 0):,.2f} {currency}"
    except Exception:
        return _esc(v)


def _page(title, body, company=None):
    company = company or {}
    contact = " &nbsp;•&nbsp; ".join(
        x for x in [company.get("phone"), company.get("email"),
                    company.get("website")] if x)
    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl"><head><meta charset="UTF-8">
<title>{_esc(title)}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ font-family: 'Lato','Segoe UI',Tahoma,Arial,sans-serif; color:#000;
         margin:0; padding:0; background:#fff; font-size:13px; }}
  .toolbar {{ max-width:800px; margin:16px auto 0; text-align:left; }}
  .toolbar button {{ background:#875A7B; color:#fff; border:none; padding:9px 16px;
         border-radius:4px; cursor:pointer; font-weight:600; font-size:13px; }}
  .doc {{ max-width:800px; margin:0 auto; padding:24px 24px 40px; }}
  .head {{ display:flex; justify-content:space-between; align-items:flex-start;
         padding-bottom:14px; border-bottom:1px solid #d9d9d9; margin-bottom:22px; }}
  .head .company {{ display:flex; gap:14px; align-items:flex-start; }}
  .head .logo {{ width:54px; height:54px; border-radius:4px; background:#875A7B;
         color:#fff; font-weight:700; font-size:20px; display:flex;
         align-items:center; justify-content:center; flex:none; }}
  .head .company .name {{ font-size:17px; font-weight:700; line-height:1.3; }}
  .head .company .addr {{ color:#595959; font-size:12px; margin-top:3px; line-height:1.5; }}
  .head .company .contact {{ color:#595959; font-size:11px; margin-top:4px; }}
  .head .title {{ text-align:left; }}
  .head .title h1 {{ margin:0; font-size:24px; font-weight:400; letter-spacing:.3px; }}
  .head .title .num {{ color:#000; font-size:14px; font-weight:600; margin-top:4px; }}
  .head .title .date {{ color:#595959; font-size:12px; margin-top:2px; }}
  .meta {{ display:flex; gap:30px; margin-bottom:22px; }}
  .meta .box {{ flex:1; }}
  .meta .box .lbl {{ color:#595959; font-size:10px; text-transform:uppercase;
         letter-spacing:.6px; margin-bottom:4px; }}
  .meta .box .val {{ font-weight:600; font-size:13px; }}
  .meta .box .sub {{ color:#595959; font-size:12px; margin-top:2px; }}
  .kv {{ flex:0 0 270px; }}
  .kv .row {{ display:flex; justify-content:space-between; padding:5px 0;
         border-bottom:1px solid #e4e4e4; font-size:12px; }}
  .kv .row span:first-child {{ color:#595959; }}
  .kv .row span:last-child {{ font-weight:600; }}
  table {{ width:100%; border-collapse:collapse; margin-bottom:16px; }}
  thead th {{ background:#e4e4e4; color:#000; text-align:right; padding:8px 10px;
         font-size:11px; font-weight:700; text-transform:uppercase; letter-spacing:.4px;
         border-bottom:1px solid #c4c4c4; }}
  tbody td {{ padding:8px 10px; border-bottom:1px solid #e4e4e4; font-size:13px; }}
  tbody tr:nth-child(even) td {{ background:#fafafa; }}
  .totals {{ width:320px; margin-inline-start:auto; margin-bottom:22px; }}
  .totals .row {{ display:flex; justify-content:space-between; padding:6px 10px;
         border-bottom:1px solid #e4e4e4; }}
  .totals .row.big {{ font-size:16px; font-weight:700; border-top:2px solid #000;
         border-bottom:none; margin-top:4px; padding-top:9px; }}
  .note {{ color:#595959; font-size:12px; margin-top:18px; line-height:1.6; }}
  .sign {{ display:flex; justify-content:space-between; margin-top:60px; }}
  .sign .line {{ border-top:1px solid #000; padding-top:5px; width:190px;
         text-align:center; color:#595959; font-size:12px; }}
  .footer {{ margin-top:34px; padding-top:10px; border-top:1px solid #d9d9d9;
         text-align:center; color:#595959; font-size:11px; line-height:1.6; }}
  .footer .pg {{ color:#000; }}
  @media print {{ .toolbar {{ display:none; }} body {{ padding:0; }}
         .doc {{ padding:0; }} @page {{ size:A4; margin:14mm; }} }}
</style></head><body>
<div class="toolbar"><button onclick="window.print()">🖨 طباعة / حفظ PDF</button></div>
<div class="doc">
{body}
<div class="footer">
  <div>{_esc(company.get('name',''))}{(" &nbsp;•&nbsp; " + contact) if contact else ""}</div>
  <div class="pg">صفحة 1</div>
</div>
</div>
</body></html>"""


def _header(title, number, company, date=None):
    initials = (company.get("name") or "PyERP").strip()[:2]
    contact = " &nbsp;•&nbsp; ".join(
        x for x in [company.get("phone"), company.get("email"),
                    company.get("website")] if x)
    date_html = f'<div class="date">{_esc(date)}</div>' if date else ""
    return f"""<div class="head">
  <div class="company">
    <div class="logo">{_esc(initials)}</div>
    <div>
      <div class="name">{_esc(company.get('name',''))}</div>
      <div class="addr">{_esc(company.get('address',''))}</div>
      {f'<div class="contact">{contact}</div>' if contact else ''}
    </div>
  </div>
  <div class="title"><h1>{_esc(title)}</h1><div class="num">{_esc(number)}</div>{date_html}</div>
</div>"""


def _default_company():
    c = registry.get("res.company").search([], limit=1)
    return registry.get("res.company").read(c[0], load=False)[0] if c else {}


def _currency_symbol():
    return "ج.م"


# ---------------- Sale Order / Invoice ----------------
def sale_order(oid):
    so = registry.get("sale.order").read(oid)[0]
    company = _default_company()
    partner = registry.get("res.partner").read(so["partner_id"], load=False)[0]
    cur = _currency_symbol()
    title = "عرض سعر / أمر بيع" if so["state"] in ("draft", "sent") else "أمر بيع"
    body = _header(title, so["name"], company, so.get("date_order"))
    body += f"""<div class="meta">
      <div class="box"><div class="lbl">العميل</div><div class="val">{_esc(partner['name'])}</div>
        {f'<div class="sub">{_esc(partner.get("address",""))}</div>' if partner.get("address") else ''}
        {f'<div class="sub">{_esc(partner.get("email",""))}</div>' if partner.get("email") else ''}</div>
      <div class="kv">
        <div class="row"><span>التاريخ</span><span>{_esc(so['date_order'])}</span></div>
        <div class="row"><span>الحالة</span><span>{_esc(so['state'])}</span></div>
      </div>
    </div>"""
    rows = ""
    for lid in registry.get("sale.order.line").search([("order_id", "=", oid)], order="id"):
        ln = registry.get("sale.order.line").read(lid, load=False)[0]
        prod = registry.get("product.product").read(ln["product_id"], load=False)[0]
        rows += f"""<tr><td>{_esc(prod['name'])}</td>
          <td>{_esc(ln['product_uom_qty'])}</td>
          <td>{_money(ln['price_unit'], cur)}</td>
          <td>{_esc(ln['discount'])}%</td>
          <td>{_money(ln['price_subtotal'], cur)}</td></tr>"""
    body += f"""<table><thead><tr>
      <th>المنتج</th><th>الكمية</th><th>السعر</th><th>الخصم</th><th>المجموع</th>
      </tr></thead><tbody>{rows}</tbody></table>"""
    body += f"""<div class="totals">
      <div class="row"><span>المجموع قبل الضريبة</span><span>{_money(so['amount_untaxed'], cur)}</span></div>
      <div class="row"><span>الضريبة</span><span>{_money(so['amount_tax'], cur)}</span></div>
      <div class="row big"><span>الإجمالي</span><span>{_money(so['amount_total'], cur)}</span></div>
    </div>"""
    if so.get("note"):
        body += f"<p class='note'>{_esc(so['note'])}</p>"
    return _page(title, body, company)


def invoice(oid):
    mv = registry.get("account.move").read(oid)[0]
    company = _default_company()
    partner = registry.get("res.partner").read(mv["partner_id"], load=False)[0] if mv["partner_id"] else {}
    cur = _currency_symbol()
    body = _header("فاتورة", mv["name"] or f"#{oid}", company, mv.get("date"))
    due = ""
    if mv.get("line_ids"):
        due = registry.get("account.move.line").read(mv["line_ids"][0], load=False)[0].get("date_maturity") or ""
    body += f"""<div class="meta">
      <div class="box"><div class="lbl">فاتورة إلى</div><div class="val">{_esc(partner.get('name',''))}</div>
        {f'<div class="sub">{_esc(partner.get("address",""))}</div>' if partner.get("address") else ''}
        {f'<div class="sub">{_esc(partner.get("email",""))}</div>' if partner.get("email") else ''}</div>
      <div class="kv">
        <div class="row"><span>تاريخ الفاتورة</span><span>{_esc(mv['date'])}</span></div>
        {f'<div class="row"><span>تاريخ الاستحقاق</span><span>{_esc(due)}</span></div>' if due else ''}
        {f'<div class="row"><span>المرجع</span><span>{_esc(mv.get("ref",""))}</span></div>' if mv.get("ref") else ''}
      </div>
    </div>"""
    rows = ""
    for lid in registry.get("account.move.line").search([("move_id", "=", oid)], order="id"):
        ln = registry.get("account.move.line").read(lid, load=False)[0]
        acc = registry.get("account.account").read(ln["account_id"], load=False)[0]
        rows += f"""<tr><td>{_esc(ln['name'])}</td><td>{_esc(acc['name'])}</td>
          <td>{_money(ln['debit'], cur)}</td><td>{_money(ln['credit'], cur)}</td></tr>"""
    body += f"""<table><thead><tr><th>البيان</th><th>الحساب</th><th>مدين</th><th>دائن</th></tr></thead>
      <tbody>{rows}</tbody></table>"""
    body += f"""<div class="totals"><div class="row big"><span>الإجمالي</span>
      <span>{_money(mv['amount_total'], cur)}</span></div></div>"""
    return _page("فاتورة", body, company)


# ---------------- Purchase Order / Bill ----------------
def purchase_order(oid):
    po = registry.get("purchase.order").read(oid)[0]
    company = _default_company()
    vendor = registry.get("res.partner").read(po["partner_id"], load=False)[0]
    cur = _currency_symbol()
    body = _header("أمر شراء", po["name"], company, po.get("date_order"))
    body += f"""<div class="meta">
      <div class="box"><div class="lbl">المورد</div><div class="val">{_esc(vendor['name'])}</div>
        {f'<div class="sub">{_esc(vendor.get("address",""))}</div>' if vendor.get("address") else ''}
        {f'<div class="sub">{_esc(vendor.get("email",""))}</div>' if vendor.get("email") else ''}</div>
      <div class="kv">
        <div class="row"><span>التاريخ</span><span>{_esc(po['date_order'])}</span></div>
        <div class="row"><span>الحالة</span><span>{_esc(po['state'])}</span></div>
      </div>
    </div>"""
    rows = ""
    for lid in registry.get("purchase.order.line").search([("order_id", "=", oid)], order="id"):
        ln = registry.get("purchase.order.line").read(lid, load=False)[0]
        prod = registry.get("product.product").read(ln["product_id"], load=False)[0]
        rows += f"""<tr><td>{_esc(prod['name'])}</td><td>{_esc(ln['product_qty'])}</td>
          <td>{_money(ln['price_unit'], cur)}</td><td>{_money(ln['price_subtotal'], cur)}</td></tr>"""
    body += f"""<table><thead><tr><th>المنتج</th><th>الكمية</th><th>السعر</th><th>المجموع</th></tr></thead>
      <tbody>{rows}</tbody></table>"""
    body += f"""<div class="totals">
      <div class="row"><span>قبل الضريبة</span><span>{_money(po['amount_untaxed'], cur)}</span></div>
      <div class="row"><span>الضريبة</span><span>{_money(po['amount_tax'], cur)}</span></div>
      <div class="row big"><span>الإجمالي</span><span>{_money(po['amount_total'], cur)}</span></div>
    </div>"""
    return _page("أمر شراء", body, company)


# ---------------- Picking (Receipt / Delivery) ----------------
def picking(oid):
    pk = registry.get("stock.picking").read(oid)[0]
    company = _default_company()
    partner = registry.get("res.partner").read(pk["partner_id"], load=False)[0] if pk["partner_id"] else {}
    type_label = {"incoming": "إذن استلام", "outgoing": "إذن شحن",
                  "internal": "إذن نقل داخلي"}.get(pk["picking_type"], "إذن نقل")
    body = _header(type_label, pk["name"], company, pk.get("scheduled_date"))
    src = registry.get("stock.location").read(pk["location_id"], load=False)[0] if pk["location_id"] else {}
    dst = registry.get("stock.location").read(pk["location_dest_id"], load=False)[0] if pk["location_dest_id"] else {}
    body += f"""<div class="meta">
      <div class="box"><div class="lbl">جهة الاتصال</div><div class="val">{_esc(partner.get('name',''))}</div>
        {f'<div class="sub">{_esc(partner.get("address",""))}</div>' if partner.get("address") else ''}</div>
      <div class="kv">
        <div class="row"><span>من</span><span>{_esc(src.get('complete_name') or src.get('name',''))}</span></div>
        <div class="row"><span>إلى</span><span>{_esc(dst.get('complete_name') or dst.get('name',''))}</span></div>
        <div class="row"><span>الموعد</span><span>{_esc(pk['scheduled_date'])}</span></div>
      </div>
    </div>"""
    rows = ""
    for mid in registry.get("stock.move").search([("picking_id", "=", oid)], order="id"):
        mv = registry.get("stock.move").read(mid, load=False)[0]
        prod = registry.get("product.product").read(mv["product_id"], load=False)[0]
        lot = ""
        if mv["product_lot_id"]:
            lot = registry.get("stock.lot").read(mv["product_lot_id"], load=False)[0]["name"]
        rows += f"""<tr><td>{_esc(prod['name'])}</td><td>{_esc(lot)}</td>
          <td>{_esc(mv['product_uom_qty'])}</td></tr>"""
    body += f"""<table><thead><tr><th>المنتج</th><th>الدفعة</th><th>الكمية</th></tr></thead>
      <tbody>{rows}</tbody></table>"""
    body += """<div class="sign"><div class="line">المستلم / المسؤول</div>
      <div class="line">التوقيع</div></div>"""
    return _page(type_label, body, company)


# ---------------- Inventory Count ----------------
def inventory(oid):
    inv = registry.get("stock.inventory").read(oid)[0]
    company = _default_company()
    body = _header("محضر جرد", inv["name"], company, inv.get("date"))
    body += f"""<div class="meta">
      <div class="box"><div class="lbl">التاريخ</div><div class="val">{_esc(inv['date'])}</div></div>
      <div class="box"><div class="lbl">الحالة</div><div class="val">{_esc(inv['state'])}</div></div>
    </div>"""
    rows = ""
    for lid in registry.get("stock.inventory.line").search([("inventory_id", "=", oid)], order="id"):
        ln = registry.get("stock.inventory.line").read(lid, load=False)[0]
        prod = registry.get("product.product").read(ln["product_id"], load=False)[0]
        rows += f"""<tr><td>{_esc(prod['name'])}</td><td>{_esc(ln['theoretical_qty'])}</td>
          <td>{_esc(ln['counted_qty'])}</td><td>{_esc(ln['difference'])}</td></tr>"""
    body += f"""<table><thead><tr><th>المنتج</th><th>المتوقع</th><th>المعدود</th><th>الفرق</th></tr></thead>
      <tbody>{rows}</tbody></table>"""
    body += """<div class="sign"><div class="line">أمين المخزن</div>
      <div class="line">المدير</div></div>"""
    return _page("محضر جرد", body, company)


# ---------------- POS Receipt ----------------
def pos_receipt(oid):
    order = registry.get("pos.order").read(oid)[0]
    company = _default_company()
    cur = _currency_symbol()
    body = _header("إيصال نقطة بيع", order["name"], company, order.get("date_order"))
    body += f"""<div class="meta">
      <div class="box"><div class="lbl">التاريخ</div><div class="val">{_esc(order['date_order'])}</div></div>
      <div class="box"><div class="lbl">الحالة</div><div class="val">{_esc(order['state'])}</div></div>
    </div>"""
    rows = ""
    for lid in registry.get("pos.order.line").search([("order_id", "=", oid)], order="id"):
        ln = registry.get("pos.order.line").read(lid, load=False)[0]
        prod = registry.get("product.product").read(ln["product_id"], load=False)[0]
        rows += f"""<tr><td>{_esc(prod['name'])}</td><td>{_esc(ln['qty'])}</td>
          <td>{_money(ln['price_unit'], cur)}</td><td>{_money(ln['price_total'], cur)}</td></tr>"""
    body += f"""<table><thead><tr><th>المنتج</th><th>الكمية</th><th>السعر</th><th>الإجمالي</th></tr></thead>
      <tbody>{rows}</tbody></table>"""
    body += f"""<div class="totals">
      <div class="row"><span>قبل الضريبة</span><span>{_money(order['amount_untaxed'], cur)}</span></div>
      <div class="row"><span>الضريبة</span><span>{_money(order['amount_tax'], cur)}</span></div>
      <div class="row big"><span>الإجمالي</span><span>{_money(order['amount_total'], cur)}</span></div>
      <div class="row"><span>المدفوع</span><span>{_money(order['amount_paid'], cur)}</span></div>
    </div>"""
    return _page("إيصال", body, company)


# model -> report function
REPORTS = {
    "sale.order": sale_order,
    "account.move": invoice,
    "purchase.order": purchase_order,
    "stock.picking": picking,
    "stock.inventory": inventory,
    "pos.order": pos_receipt,
}


def render(model, oid):
    fn = REPORTS.get(model)
    if not fn:
        raise ValueError(f"لا يوجد تقرير للطباعة للموديول {model}")
    return fn(int(oid))