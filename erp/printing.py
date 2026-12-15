"""Print/report engine: renders Odoo-like printable HTML documents.

Primary renderer is the DB QWeb templates (ir.qweb) via erp.qweb;
_fallback_render (inline HTML) covers models without a template or
when a template fails. PDF download (/pdf/) still uses ReportLab
structured values (erp.pdf).
"""
import html
from erp.orm import registry
from erp import qweb

USE_DB_TEMPLATES = True


def _default_company():
    c = registry.get("res.company").search([], limit=1)
    return registry.get("res.company").read(c[0], load=False)[0] if c else {}


def _currency_symbol():
    return "ج.م"


def _resolve_lines(model: str, doc: dict) -> dict:
    """Resolve one2many line IDs into full record dicts so QWeb templates
    (which read $doc.order_line etc.) get complete line data."""
    line_field = None
    line_model = None
    if model == "sale.order":
        line_field = "line_ids"
        line_model = "sale.order.line"
    elif model == "purchase.order":
        line_field = "line_ids"
        line_model = "purchase.order.line"
    elif model == "account.move":
        line_field = "line_ids"
        line_model = "account.move.line"
    elif model == "stock.picking":
        line_field = "move_ids"
        line_model = "stock.move"
    elif model == "stock.inventory":
        line_field = "line_ids"
        line_model = "stock.inventory.line"
    elif model == "pos.order":
        line_field = "lines"
        line_model = "pos.order.line"
    if line_field and doc.get(line_field):
        line_ids = doc[line_field]
        if isinstance(line_ids, int):
            line_ids = [line_ids]
        elif isinstance(line_ids, list) and line_ids and isinstance(line_ids[0], dict):
            _add_line_aliases(model, doc)
            return doc
        LineModel = registry.get(line_model) if line_model else None
        if LineModel:
            try:
                doc[line_field] = LineModel.read(line_ids)
            except Exception:
                doc[line_field] = []
    _add_line_aliases(model, doc)
    return doc


def _add_line_aliases(model, doc):
    """QWeb templates address lines as $doc.order_line / $doc.invoice_line_ids
    while the stored fields are line_ids/lines."""
    lines = None
    for fld in ("line_ids", "lines", "move_ids"):
        if isinstance(doc.get(fld), list):
            lines = doc[fld]
            break
    if lines is None:
        return
    if model in ("sale.order", "purchase.order"):
        doc.setdefault("order_line", lines)
    elif model == "account.move":
        doc.setdefault("invoice_line_ids", lines)


def _display_name(model_name, rid):
    if not rid or isinstance(rid, (dict, list)):
        return ""
    try:
        return registry.get(model_name).read([rid], load=False)[0].get("name") or ""
    except Exception:
        return ""


def _enrich_company(company):
    if not isinstance(company, dict):
        return {}
    company = dict(company)
    if not company.get("street"):
        company["street"] = company.get("address") or ""
    if not company.get("country_id_display"):
        company["country_id_display"] = _display_name("res.country", company.get("country_id"))
    if not company.get("state_id_display"):
        company["state_id_display"] = _display_name("res.country.state", company.get("state_id"))
    return company


def _enrich_taxes(doc, lines):
    """Fill per-line tax_percent and doc tax_totals [{name, percent, amount}]
    expected by the sale/purchase QWeb templates."""
    Tax = registry.get("account.tax")
    cache = {}

    def tax_info(tid):
        if isinstance(tid, dict):
            return (tid.get("name") or "", float(tid.get("amount") or 0),
                    tid.get("type") or "percent")
        if tid not in cache:
            try:
                r = Tax.read([tid], load=False)[0]
                cache[tid] = (r.get("name") or "", float(r.get("amount") or 0),
                              r.get("type") or "percent")
            except Exception:
                cache[tid] = ("", 0.0, "percent")
        return cache[tid]

    totals = {}
    for line in lines:
        if not isinstance(line, dict):
            continue
        tids = line.get("tax_ids") or ([line["tax_id"]] if line.get("tax_id") else [])
        if isinstance(tids, int):
            tids = [tids]
        infos = [tax_info(t) for t in tids if t]
        if not line.get("tax_percent"):
            line["tax_percent"] = sum(a for _n, a, ty in infos if ty != "fixed")
        subtotal = float(line.get("price_subtotal") or 0)
        for nm, amt, ty in infos:
            key = (nm, amt, ty)
            add = amt if ty == "fixed" else subtotal * amt / 100.0
            totals[key] = totals.get(key, 0.0) + add
    doc["tax_totals"] = [
        {"name": n, "percent": a if ty != "fixed" else 0, "amount": v}
        for (n, a, ty), v in totals.items()
    ]


def _resolve_location(doc, field):
    v = doc.get(field)
    if v and isinstance(v, int):
        try:
            doc[field] = registry.get("stock.location").read([v], load=False)[0]
        except Exception:
            pass


def _prepare_context(model: str, oid: int) -> dict:
    """Prepare render context for QWeb template."""
    Model = registry.get(model)
    if not Model:
        raise ValueError(f"Model not found: {model}")
    
    # Read with default load=True to get display fields for many2one relations
    doc = Model.read([oid])[0]
    doc = _resolve_lines(model, doc)
    # Ensure every line carrying product_id gets a resolved product_id_display
    # so QWeb templates ($line.product_id_display) show the product/name.
    Product = registry.get("product.product")
    _prod_cache = {}
    for _fld in ("line_ids", "lines", "move_ids"):
        _lns = doc.get(_fld)
        if isinstance(_lns, list):
            for _l in _lns:
                if isinstance(_l, dict) and _l.get("product_id"):
                    pid = _l["product_id"]
                    if isinstance(pid, (list, tuple)):
                        pid = pid[0] if pid else None
                    if pid and pid not in _prod_cache:
                        try:
                            _pr = Product.read([pid], load=False)[0]
                            _prod_cache[pid] = _pr.get("name") or ""
                        except Exception:
                            _prod_cache[pid] = ""
                    if not _l.get("product_id_display"):
                        _l["product_id_display"] = _prod_cache.get(pid, "")
                    if not _l.get("product_name"):
                        _l["product_name"] = _l.get("product_id_display") or _l.get("name") or ""
    company = _enrich_company(_default_company())
    
    # Resolve partner_id to a full record so QWeb templates can access $doc.partner_id.street etc.
    if doc.get("partner_id"):
        Partner = registry.get("res.partner")
        doc["partner_id"] = Partner.read([doc["partner_id"]])[0]
    
    # Resolve user_id to a full record so QWeb templates can access $doc.user_id.name etc.
    if doc.get("user_id"):
        User = registry.get("res.users")
        doc["user_id"] = User.read([doc["user_id"]])[0]
    
    # Model-specific enrichments so QWeb templates find expected fields
    if model in ("sale.order", "purchase.order"):
        _lines = doc.get("line_ids") or doc.get("order_line") or []
        if isinstance(_lines, list):
            _enrich_taxes(doc, _lines)
    elif model == "stock.picking":
        _resolve_location(doc, "location_id")
        _resolve_location(doc, "location_dest_id")
        for _mv in doc.get("move_ids") or []:
            if isinstance(_mv, dict):
                _mv.setdefault("quantity_done", 0)
                if not _mv.get("lot_id_display"):
                    _mv["lot_id_display"] = _mv.get("product_lot_id_display") or ""
    elif model == "stock.inventory":
        _resolve_location(doc, "location_id")
    elif model == "account.move":
        doc.setdefault("invoice_date", doc.get("date") or "")
        doc.setdefault("invoice_date_due", "")

    # Prepare values matching QWeb template expectations
    values = {
        "doc": doc,
        "company": company,
        "user": doc.get("user_id", {}),
        "partner": doc.get("partner_id", {}),
        "lines": doc.get("order_line") or doc.get("invoice_line_ids") or doc.get("move_ids") or doc.get("line_ids") or doc.get("lines") or [],
        "time": __import__("datetime").datetime,
    }
    
    # Add helper functions
    def format_amount(val):
        try:
            return f"{float(val or 0):,.2f}"
        except Exception:
            return "0.00"
    
    def format_date(d):
        if not d:
            return ""
        if isinstance(d, str):
            return d
        return d.strftime("%Y-%m-%d")
    
    values.update({
        "format_amount": format_amount,
        "format_date": format_date,
    })
    
    return values


def _render_template(model: str, oid: int) -> str:
    """Render using QWeb template for the model."""
    if not USE_DB_TEMPLATES:
        return _fallback_render(model, oid)
    # Map model to report template key
    template_map = {
        "sale.order": "sale.report_saleorder",
        "purchase.order": "purchase.report_purchaseorder",
        "account.move": "account.report_invoice",
        "stock.picking": "stock.report_picking",
        "stock.inventory": "stock.report_inventory",
        "pos.order": "pos.report_receipt",
    }
    
    template_key = template_map.get(model)
    if not template_key:
        raise ValueError(f"No print template for model: {model}")
    
    # Check if template exists in DB
    QWeb = registry.get("ir.qweb")
    if QWeb:
        t_ids = QWeb.search([["key", "=", template_key]])
        if t_ids:
            template = QWeb.read(t_ids, load=False)[0]
            values = _prepare_context(model, oid)
            
            # Create engine and render
            engine = qweb.QWebEngine({
                "ir.qweb": QWeb,
                "ir.actions.report": registry.get("ir.actions.report"),
                model: registry.get(model),
                "res.users": registry.get("res.users"),
                "res.company": registry.get("res.company"),
            })
            try:
                engine.load_template(template_key, template["arch"])
                html_content = engine.render(template_key, values)
            except Exception:
                # QWeb template in DB is invalid — fall back to clean Odoo-style report
                return _fallback_render(model, oid)
            
            # Wrap in print page with toolbar
            return _wrap_print_page(html_content, template["name"], company=template.get("company", {}))
    
    # Fallback to simple render if template not found
    return _fallback_render(model, oid)


def _wrap_print_page(html_content: str, title: str, company: dict = {}) -> str:
    """Wrap HTML content in printable page with A4 page styling."""
    company_name = company.get("name", "PyERP")
    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl"><head><meta charset="UTF-8">
<title>{html.escape(title)}</title>
<style>
  * {{ box-sizing: border-box; }}
  @page {{
    size: A4;
    margin: 20mm 15mm 20mm 15mm;
  }}
  body {{
    font-family: 'Amiri', 'Tahoma', 'DejaVu Sans', 'Arial', sans-serif;
    margin:0; padding:0; background:#fff; font-size:10pt; line-height:1.4; color:#333;
  }}
  .page {{ width: 100%; max-width: 800px; margin: 0 auto; padding: 24px; box-sizing: border-box; }}
  .toolbar {{ text-align:center; padding:12px; background:#f5f5f5; border-bottom:1px solid #ddd; }}
  .toolbar button {{ background:#2c3e50; color:#fff; border:none; padding:10px 20px;
         border-radius:4px; cursor:pointer; font-weight:600; font-size:11pt; }}
  .toolbar button:hover {{ background:#1a252f; }}
  @media print {{
    .toolbar {{ display:none; }}
    body {{ padding:0; }}
    .page {{ padding: 0; }}
  }}
</style></head><body>
<div class="toolbar"><button onclick="window.print()">🖨 طباعة / حفظ PDF</button></div>
<div class="page">
{html_content}
</div>
<script src="https://cdn.jsdelivr.net/npm/jsbarcode@3.11.6/dist/JsBarcode.all.min.js"></script>
<script>try{{document.querySelectorAll(".pos-barcode").forEach(function(s){{try{{if(window.JsBarcode) JsBarcode(s,s.getAttribute("data-code")||"POS",{{format:"CODE128",displayValue:true,height:34,width:1.8,fontSize:11,margin:2}});}}catch(e){{}}}});}}catch(e){{}}
if(location.search.indexOf("autoprint")>=0){{setTimeout(function(){{window.print();}},700);}}</script>
</body></html>"""


def _money(v):
    try:
        return f"{float(v or 0):,.2f}"
    except Exception:
        return "0.00"


def _date(d):
    if not d:
        return ""
    if isinstance(d, str):
        return d
    try:
        return d.strftime("%Y-%m-%d")
    except Exception:
        return str(d)


def _fallback_render(model: str, oid: int) -> str:
    """Odoo-style report HTML: company header, doc title box, partner boxes,
    meta info, lines table, totals, footer with page number. Never blank."""
    Model = registry.get(model)
    doc = Model.read([oid], load=True)[0]
    company = _default_company()
    doc = _resolve_lines(model, doc)

    company_name = company.get("name") or "PyERP"
    company_street = company.get("street") or ""
    company_city = company.get("city") or ""
    company_phone = company.get("phone") or ""
    company_email = company.get("email") or ""
    company_vat = company.get("vat") or ""

    doc_name = doc.get("name") or str(oid)
    doc_state = doc.get("state") or "-"
    doc_date = _date(doc.get("date_order") or doc.get("invoice_date") or doc.get("scheduled_date") or "")
    doc_ref = doc.get("ref") or doc.get("client_order_ref") or ""
    doc_currency = doc.get("currency_id_display") or "ج.م"
    doc_user = doc.get("user_id_display") or "admin"

    partner = doc.get("partner_id") if isinstance(doc.get("partner_id"), dict) else {}
    partner_name = partner.get("name") or doc.get("partner_id_display") or ""
    partner_street = partner.get("street") or ""
    partner_city = partner.get("city") or ""
    partner_phone = partner.get("phone") or ""
    partner_email = partner.get("email") or ""
    partner_vat = partner.get("vat") or ""

    # Lines
    line_field = None
    if model == "sale.order": line_field = "line_ids"
    elif model == "purchase.order": line_field = "line_ids"
    elif model == "account.move": line_field = "line_ids"
    elif model == "stock.picking": line_field = "move_ids"
    elif model == "stock.inventory": line_field = "line_ids"
    elif model == "pos.order": line_field = "lines"

    lines = doc.get(line_field) or []
    if not isinstance(lines, list):
        lines = []

    # Totals
    def _line_total(l):
        v = l.get("price_subtotal")
        if v:
            return float(v)
        if l.get("debit") or l.get("credit"):
            return float(l.get("debit") or 0) or float(l.get("credit") or 0)
        qty = float(l.get("product_uom_qty") or l.get("product_qty") or l.get("qty") or l.get("quantity") or 0)
        price = float(l.get("price_unit") or 0)
        disc = float(l.get("discount") or 0)
        return qty * price * (1 - disc / 100.0)

    amount_untaxed = doc.get("amount_untaxed")
    amount_tax = doc.get("amount_tax")
    amount_total = doc.get("amount_total")
    if not amount_total:
        amount_total = sum(_line_total(l) for l in lines if isinstance(l, dict))
    if not amount_untaxed:
        amount_untaxed = amount_total - (amount_tax or 0)
    if not amount_tax:
        amount_tax = amount_total - amount_untaxed

    title_map = {
        "stock.picking": ("إذن نقل", "Delivery Order"),
        "account.move": ("فاتورة", "Invoice"),
        "sale.order": ("أمر بيع", "Sales Order"),
        "purchase.order": ("أمر شراء", "Purchase Order"),
        "stock.inventory": ("جرد مخزون", "Inventory Adjustment"),
        "pos.order": ("فاتورة نقطة بيع", "POS Order"),
    }
    title_ar, title_en = title_map.get(model, (model, model))

    # Document type color
    title_color = {
        "stock.picking": "#27ae60",
        "account.move": "#e67e22",
        "sale.order": "#2980b9",
        "purchase.order": "#8e44ad",
        "stock.inventory": "#f39c12",
        "pos.order": "#c0392b",
    }.get(model, "#2c3e50")

    def esc(s):
        return html.escape(str(s or ""))

    def money(v):
        return _money(v)

    def ddate(d):
        return _date(d)

    barcode_html = ""
    if model == "pos.order":
        barcode_html = '<div style="text-align:center;margin:2px 0 10px"><svg class="pos-barcode" data-code="' + esc(doc_name) + '" width="190" height="46"></svg></div>'

    # Pre-resolve product names for lines missing display name
    Product = registry.get("product.product")
    for l in lines:
        if not isinstance(l, dict):
            continue
        if not l.get("product_id_display") and l.get("product_id"):
            try:
                pr = Product.read([l["product_id"]], load=False)[0]
                l["product_name"] = pr.get("name") or ""
            except Exception:
                l["product_name"] = ""
        l["_qty"] = l.get("product_uom_qty") or l.get("product_qty") or l.get("qty") or l.get("quantity") or 0
        l["_subtotal"] = _line_total(l)
        if model == "account.move" and (l.get("debit") or l.get("credit")):
            l["_qty_text"] = "-"
            l["_price_text"] = "-"
            if not l.get("product_id_display") and not l.get("product_name"):
                l["product_name"] = l.get("name") or l.get("account_id_display") or ""
        else:
            l["_qty_text"] = money(l["_qty"])
            l["_price_text"] = money(l.get("price_unit") or 0)
        if l.get("tax_id_display"):
            l["_tax_text"] = l["tax_id_display"]
        elif l.get("tax_percent"):
            l["_tax_text"] = f"{float(l['tax_percent']):,.1f}%"
        else:
            l["_tax_text"] = "-"

    body = f"""<div style="max-width:800px;margin:0 auto;padding:24px;font-family:'Amiri','Tahoma','DejaVu Sans',Arial,sans-serif;direction:rtl;color:#333;">

    <!-- Header: company left (like Odoo), document title right -->
    <div style="display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:24px;">
        <div style="text-align:right;">
            <div style="font-size:20px;font-weight:bold;color:#2c3e50;margin-bottom:4px">{esc(company_name)}</div>
            <div style="font-size:8px;color:#666;line-height:1.6">{esc(company_street)} {esc(company_city)}<br>ت: {esc(company_phone)} | إ: {esc(company_email)}<br>الضريبية: {esc(company_vat) or '-'}</div>
        </div>
        <div style="text-align:left;">
            <div style="font-size:30px;font-weight:bold;color:#2c3e50;letter-spacing:2px;margin-bottom:8px">{title_ar}</div>
            <div style="font-size:9px;color:#888;margin-bottom:10px">{title_en}</div>
            <div style="font-size:16px;font-family:'Courier New',monospace;font-weight:bold">{esc(doc_name)}</div>
        </div>
    </div>

    <div style="border-bottom:2px solid #2c3e50;padding-bottom:14px;margin-bottom:22px;"></div>
    {barcode_html}

    <!-- Partner boxes side by side: From (company) and To (customer) -->
    <div style="display:flex;gap:16px;margin-bottom:22px;">
        <div style="flex:1;border:1px solid #dcdcdc;border-radius:3px;padding:12px;text-align:right;">
            <div style="font-size:7px;text-transform:uppercase;color:#666;font-weight:bold;letter-spacing:0.5px;margin-bottom:6px">من: الشركة</div>
            <div style="font-size:11px;font-weight:bold;color:#2c3e50;margin-bottom:4px">{esc(company_name)}</div>
            <div style="font-size:8px;color:#555;line-height:1.7">{esc(company_street)} {esc(company_city)}<br>الضريبية: {esc(company_vat) or '-'}<br>ت: {esc(company_phone)}</div>
        </div>
        <div style="flex:1;border:1px solid #dcdcdc;border-radius:3px;padding:12px;text-align:right;">
            <div style="font-size:7px;text-transform:uppercase;color:#666;font-weight:bold;letter-spacing:0.5px;margin-bottom:6px">إلى: {'العميل' if model in ('sale.order','account.move','stock.picking') else 'المورد'}</div>
            <div style="font-size:11px;font-weight:bold;color:#2c3e50;margin-bottom:4px">{esc(partner_name) or '-'}</div>
            <div style="font-size:8px;color:#555;line-height:1.7">{esc(partner_street)} {esc(partner_city)}<br>الضريبية: {esc(partner_vat) or '-'}<br>ت: {esc(partner_phone)}</div>
        </div>
    </div>

    <!-- Document info -->
    <table style="width:100%;border-collapse:collapse;margin-bottom:20px;">
        <tr>
            <td style="width:50%;border:1px solid #dcdcdc;padding:8px 11px;text-align:right;font-size:9px;">
                <div style="margin-bottom:4px;"><span style="font-weight:600;color:#444">التاريخ:</span> <span style="color:#666">{esc(doc_date) or '-'}</span></div>
                <div style="margin-bottom:4px;"><span style="font-weight:600;color:#444">الحالة:</span> <span style="color:#666">{esc(doc_state)}</span></div>
                <div style="margin-bottom:4px;"><span style="font-weight:600;color:#444">المرجع:</span> <span style="color:#666">{esc(doc_ref) or '-'}</span></div>
                <div><span style="font-weight:600;color:#444">المستخدم:</span> <span style="color:#666">{esc(doc_user)}</span></div>
            </td>
            <td style="width:50%;border:1px solid #dcdcdc;padding:8px 11px;text-align:right;font-size:9px;">
                <div style="margin-bottom:4px;"><span style="font-weight:600;color:#444">العملة:</span> <span style="color:#666">{esc(doc_currency)}</span></div>
                <div style="margin-bottom:4px;"><span style="font-weight:600;color:#444">نوع المستند:</span> <span style="color:#666">{title_ar}</span></div>
            </td>
        </tr>
    </table>

    <!-- Lines table -->
    {f'''
    <table style="width:100%;border-collapse:collapse;margin-bottom:20px;">
        <thead>
            <tr style="background:#f2f2f2;border-bottom:2px solid #bdc3c7;">
                <th style="border:1px solid #bdc3c7;padding:8px 6px;text-align:right;font-size:9px;font-weight:bold;color:#2c3e50;width:5%">#</th>
                <th style="border:1px solid #bdc3c7;padding:8px 6px;text-align:right;font-size:9px;font-weight:bold;color:#2c3e50;width:30%">المنتج / الصنف</th>
                <th style="border:1px solid #bdc3c7;padding:8px 6px;text-align:right;font-size:9px;font-weight:bold;color:#2c3e50;width:14%">الكمية</th>
                <th style="border:1px solid #bdc3c7;padding:8px 6px;text-align:right;font-size:9px;font-weight:bold;color:#2c3e50;width:16%">سعر الوحدة</th>
                <th style="border:1px solid #bdc3c7;padding:8px 6px;text-align:right;font-size:9px;font-weight:bold;color:#2c3e50;width:17%">الضريبة</th>
                <th style="border:1px solid #bdc3c7;padding:8px 6px;text-align:right;font-size:9px;font-weight:bold;color:#2c3e50;width:18%">الإجمالي</th>
            </tr>
        </thead>
        <tbody>
        {''.join(f'''
            <tr style="border-bottom:1px solid #e8e8e8;">
                <td style="border:1px solid #e8e8e8;padding:7px 6px;text-align:right;font-size:8.5px">{i}</td>
                <td style="border:1px solid #e8e8e8;padding:7px 6px;text-align:right;font-size:8.5px">{esc(l.get("product_id_display") or l.get("product_name") or l.get("name") or "")}</td>
                <td style="border:1px solid #e8e8e8;padding:7px 6px;text-align:right;font-size:8.5px">{esc(l.get("_qty_text") or money(l.get("_qty") or 0))}</td>
                <td style="border:1px solid #e8e8e8;padding:7px 6px;text-align:right;font-size:8.5px">{esc(l.get("_price_text") or money(l.get("price_unit") or 0))}</td>
                <td style="border:1px solid #e8e8e8;padding:7px 6px;text-align:right;font-size:8.5px">{esc(l.get("_tax_text") or "-")}</td>
                <td style="border:1px solid #e8e8e8;padding:7px 6px;text-align:right;font-size:8.5px">{money(l.get("_subtotal") or 0)}</td>
            </tr>
        ''' for i, l in enumerate(lines, 1) if isinstance(l, dict))}
        </tbody>
    </table>
    ''' if lines else ''}

    <!-- Totals section aligned right -->
    <div style="margin-top:14px;text-align:right;">
        <table style="border-collapse:collapse;float:right;width:36%;margin-left:auto;">
            <tr style="border-bottom:1px solid #dcdcdc;">
                <td style="border:1px solid #dcdcdc;padding:8px 12px;text-align:right;font-size:9px;color:#444">المجموع قبل الضريبة</td>
                <td style="border:1px solid #dcdcdc;padding:8px 12px;text-align:left;font-size:9px;color:#444">{money(amount_untaxed)}</td>
            </tr>
            <tr style="border-bottom:1px solid #dcdcdc;">
                <td style="border:1px solid #dcdcdc;padding:8px 12px;text-align:right;font-size:9px;color:#444">الضريبة المضافة</td>
                <td style="border:1px solid #dcdcdc;padding:8px 12px;text-align:left;font-size:9px;color:#444">{money(amount_tax)}</td>
            </tr>
            <tr style="background:#2c3e50;color:#fff;font-weight:bold;">
                <td style="border:1px solid #2c3e50;padding:9px 14px;text-align:right;font-size:10px">المبلغ الإجمالي</td>
                <td style="border:1px solid #2c3e50;padding:9px 14px;text-align:left;font-size:10px">{money(amount_total)}</td>
            </tr>
        </table>
    </div>

    <div style="clear:both;margin-top:26px;border-top:1px solid #ddd;padding-top:12px;font-size:7px;color:#888;text-align:right;">
        {esc(company_name)} - مستخدم: {esc(doc_user)} | تم الطباعة في: {ddate(__import__('datetime').datetime.now())}<br>
        صفحة 1 من 1
    </div>
</div>"""

    return _wrap_print_page(body, f"{title_ar} - {doc_name}", company=company)


# model -> uses QWeb template
def render(model: str, oid: int) -> str:
    """Main render function called by /print/ route."""
    try:
        return _render_template(model, int(oid))
    except Exception as e:
        import logging, traceback
        logging.error(f"Print render failed for {model}/{oid}: {e}\n{traceback.format_exc()}")
        return _fallback_render(model, int(oid))