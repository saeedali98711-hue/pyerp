"""Server-side PDF generation (reportlab) with Arabic shaping.
Produces Odoo-style reports: company header, document title, partner boxes,
lines table, totals section, notes, footer with page numbers.
"""
import io
import datetime

from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.units import mm

try:
    import arabic_reshaper
    from bidi.algorithm import get_display
    _HAS_ARABIC = True
except Exception:
    _HAS_ARABIC = False


_FONT = None
_BOLD = None


def _font():
    global _FONT, _BOLD
    if _FONT:
        return _FONT, _BOLD
    import os
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    reg = os.path.join(base, "fonts", "Amiri-Regular.ttf")
    bold = os.path.join(base, "fonts", "Amiri-Bold.ttf")
    if not os.path.isfile(reg):
        reg = r"C:\Windows\Fonts\tahoma.ttf"
        bold = r"C:\Windows\Fonts\tahomabd.ttf"
    if not os.path.isfile(bold):
        bold = reg
    pdfmetrics.registerFont(TTFont("AR", reg))
    pdfmetrics.registerFont(TTFont("ARB", bold))
    _FONT, _BOLD = "AR", "ARB"
    return _FONT, _BOLD


def _shape(text):
    if text is None:
        return ""
    s = str(text)
    if _HAS_ARABIC:
        try:
            return get_display(arabic_reshaper.reshape(s))
        except Exception:
            return s
    return s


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


def build(title, sections, landscape=False):
    """Legacy plain builder kept for backward compatibility."""
    buf = io.BytesIO()
    pagesize = A4
    c = canvas.Canvas(buf, pagesize=pagesize)
    reg, bold = _font()
    width, height = pagesize
    y = height - 60
    c.setFont(bold, 18)
    c.drawCentredString(width / 2, y, _shape(title))
    y -= 30
    for heading, rows in sections:
        if y < 90:
            c.showPage()
            y = height - 60
        c.setFont(bold, 13)
        c.drawString(50, y, _shape(heading))
        y -= 20
        c.setFont(reg, 10)
        for row in rows:
            if y < 60:
                c.showPage()
                y = height - 60
                c.setFont(reg, 10)
            line = " | ".join(_shape(x) for x in row)
            c.drawString(60, y, line)
            y -= 16
        y -= 10
    c.save()
    buf.seek(0)
    return buf.read()


def build_report(values: dict, paperformat: dict = None) -> bytes:
    """Build an Odoo-style PDF report from structured values.

    values keys:
      doc        - dict of the main record fields
      docs       - list of records (multi)
      doc_ids    - list of ids
      doc_model  - model name
      company    - dict of company fields
      partner    - dict of partner fields
      user       - dict of user fields
      lines      - list of line dicts (product, qty, price, tax, subtotal)
      title      - document title (e.g. "فاتورة مبيعات")
      subtitle   - English subtitle
      report_type- 'qweb-pdf' etc.
    """
    buf = io.BytesIO()
    reg, bold = _font()

    pf = paperformat or {}
    page_size = A4
    orientation = (pf.get("orientation") or "Portrait")
    if orientation == "Landscape":
        page_size = (A4[1], A4[0])
    width, height = page_size

    margin_top = float(pf.get("margin_top", 20)) * mm
    margin_bottom = float(pf.get("margin_bottom", 20)) * mm
    margin_left = float(pf.get("margin_left", 15)) * mm
    margin_right = float(pf.get("margin_right", 15)) * mm

    c = canvas.Canvas(buf, pagesize=page_size)

    doc = values.get("doc") or {}
    company = values.get("company") or {}
    partner = values.get("partner") or {}
    user = values.get("user") or {}
    lines = values.get("lines") or []
    if not lines and doc:
        for _lf in ("order_line", "invoice_line_ids", "move_ids", "line_ids", "lines"):
            _v = doc.get(_lf)
            if isinstance(_v, list) and _v and isinstance(_v[0], dict):
                lines = _v
                break
    if not partner and isinstance(doc.get("partner_id"), dict):
        partner = doc["partner_id"]
    if not user and isinstance(doc.get("user_id"), dict):
        user = doc["user_id"]
    title = values.get("title") or "تقرير"
    subtitle = values.get("subtitle") or ""
    doc_model = values.get("doc_model") or ""

    def _line_qty(line):
        return line.get("product_uom_qty") or line.get("product_qty") or line.get("qty") or line.get("quantity") or 0

    def _line_total(line):
        v = line.get("price_subtotal")
        if v:
            return float(v)
        if line.get("debit") or line.get("credit"):
            return float(line.get("debit") or 0) or float(line.get("credit") or 0)
        qty = float(_line_qty(line) or 0)
        price = float(line.get("price_unit") or 0)
        disc = float(line.get("discount") or 0)
        return qty * price * (1 - disc / 100.0)

    def _line_tax(line):
        if line.get("tax_id_display"):
            return str(line["tax_id_display"])
        tp = line.get("tax_percent")
        return f"{float(tp):,.1f}%" if tp else "-"

    company_name = company.get("name") or "شركتي"
    company_street = company.get("street") or ""
    company_city = company.get("city") or ""
    company_phone = company.get("phone") or ""
    company_email = company.get("email") or ""
    company_vat = company.get("vat") or ""

    def draw_text(x, y, text, font=reg, size=9, color=colors.black, align="right"):
        c.setFont(font, size)
        c.setFillColor(color)
        shaped = _shape(text)
        if align == "right":
            c.drawRightString(x, y, shaped)
        elif align == "center":
            c.drawCentredString(x, y, shaped)
        else:
            c.drawString(x, y, shaped)

    def draw_line(x1, y1, x2, y2, color=colors.black, width=0.7):
        c.setStrokeColor(color)
        c.setLineWidth(width)
        c.line(x1, y1, x2, y2)

    def draw_page_footer(page_num):
        footer_y = margin_bottom / 2
        draw_line(margin_left, footer_y + 8, width - margin_right, footer_y + 8,
                  color=colors.HexColor("#cccccc"), width=0.5)
        draw_text(margin_left + 60, footer_y - 2,
                  f"صفحة {page_num}", reg, 7.5, colors.HexColor("#666666"), align="right")
        draw_text(width - margin_right - 60, footer_y - 2,
                  _date(datetime.datetime.now()), reg, 7.5, colors.HexColor("#666666"), align="left")
        draw_text(width / 2, footer_y - 2,
                  f"{company_name} - مستخدم: {user.get('name') or ''}", reg, 7.5,
                  colors.HexColor("#666666"), align="center")

    content_width = width - margin_left - margin_right

    # Build all pages (single record for now)
    c.setTitle(title)
    c.setAuthor(company_name)

    # ---- Header: company info ----
    y = height - margin_top
    draw_text(width - margin_right, y, company_name, bold, 16, colors.HexColor("#2c3e50"), align="right")
    y -= 5 * mm
    draw_text(width - margin_right, y, company_tagline(company), reg, 8, colors.HexColor("#666666"), align="right")
    y -= 4 * mm
    details = []
    if company_street or company_city:
        details.append(f"{company_street} {company_city}".strip())
    if company_phone:
        details.append(f"ت: {company_phone}")
    if company_email:
        details.append(f"إ: {company_email}")
    if company_vat:
        details.append(f"الضريبية: {company_vat}")
    if details:
        draw_text(width - margin_right, y, " | ".join(details), reg, 8, colors.HexColor("#555555"), align="right")
        y -= 5 * mm

    # ---- Document title box ----
    box_h = 22 * mm
    title_y = y - box_h
    c.setFillColor(colors.HexColor("#27ae60"))
    c.rect(margin_left, title_y, content_width, box_h, stroke=0, fill=1)
    c.setStrokeColor(colors.HexColor("#1e8449"))
    c.setLineWidth(0.8)
    c.rect(margin_left, title_y, content_width, box_h, stroke=1, fill=0)
    draw_text(width - margin_right - 8, title_y + box_h - 6, title, bold, 13, colors.white, align="right")
    if subtitle:
        draw_text(width - margin_right - 8, title_y + 6, subtitle, reg, 8, colors.HexColor("#ecf0f1"), align="right")
    doc_no = doc.get("name") or doc.get("display_name") or ""
    draw_text(width - margin_right - 8, title_y + box_h / 2 - 2, doc_no, bold, 11, colors.white, align="right")
    if doc_model == "pos.order" and doc_no:
        try:
            from reportlab.graphics.barcode.code128 import Code128 as _Code128
            _bc = _Code128(str(doc_no))
            _bc.barHeight = 11 * mm
            _bc.barWidth = 0.55
            _bc.drawOn(c, width / 2 - _bc.width / 2, title_y - 13 * mm)
            y = title_y - 15 * mm
        except Exception:
            y = title_y - 6 * mm
    else:
        y = title_y - 6 * mm

    # ---- Partners row ----
    partner_name = partner.get("name") or doc.get("partner_id_display") or ""
    partner_street = partner.get("street") or ""
    partner_city = partner.get("city") or ""
    partner_phone = partner.get("phone") or ""
    partner_email = partner.get("email") or ""
    partner_vat = partner.get("vat") or ""

    col_w = content_width / 2 - 4
    from_x = width - margin_right - col_w
    to_x = margin_left

    row_h = 28 * mm
    c.setStrokeColor(colors.HexColor("#cccccc"))
    c.setLineWidth(0.7)
    # From box
    c.rect(from_x, y - row_h, col_w, row_h, stroke=1, fill=0)
    draw_text(from_x + col_w - 6, y - 5, "من: الشركة", bold, 9, colors.HexColor("#2c3e50"), align="right")
    draw_text(from_x + col_w - 6, y - 14, company_name, reg, 8.5, colors.black, align="right")
    if company_street or company_city:
        draw_text(from_x + col_w - 6, y - 24, f"{company_street} {company_city}".strip(), reg, 8, colors.HexColor("#555555"), align="right")
    if company_phone:
        draw_text(from_x + col_w - 6, y - 34, f"هاتف: {company_phone}", reg, 8, colors.HexColor("#555555"), align="right")
    # To box
    c.rect(to_x, y - row_h, col_w, row_h, stroke=1, fill=0)
    draw_text(to_x + col_w - 6, y - 5, "إلى: العميل", bold, 9, colors.HexColor("#2c3e50"), align="right")
    draw_text(to_x + col_w - 6, y - 14, partner_name, reg, 8.5, colors.black, align="right")
    if partner_street or partner_city:
        draw_text(to_x + col_w - 6, y - 24, f"{partner_street} {partner_city}".strip(), reg, 8, colors.HexColor("#555555"), align="right")
    if partner_phone:
        draw_text(to_x + col_w - 6, y - 34, f"هاتف: {partner_phone}", reg, 8, colors.HexColor("#555555"), align="right")
    y -= row_h + 6 * mm

    # ---- Document meta ----
    meta_rows = []
    if doc.get("date_order"):
        meta_rows.append(("تاريخ الأمر", _date(doc.get("date_order"))))
    if doc.get("invoice_date"):
        meta_rows.append(("تاريخ الفاتورة", _date(doc.get("invoice_date"))))
    if doc.get("invoice_date_due"):
        meta_rows.append(("تاريخ الاستحقاق", _date(doc.get("invoice_date_due"))))
    if doc.get("ref") or doc.get("client_order_ref"):
        meta_rows.append(("المرجع", doc.get("ref") or doc.get("client_order_ref") or "-"))
    if doc.get("state"):
        meta_rows.append(("الحالة", doc.get("state")))
    if doc.get("currency_id_display"):
        meta_rows.append(("العملة", doc.get("currency_id_display")))
    if doc.get("user_id_display"):
        meta_rows.append(("المستخدم", doc.get("user_id_display")))

    meta_h = len(meta_rows) * 6 * mm + 4 * mm
    c.setStrokeColor(colors.HexColor("#cccccc"))
    c.setLineWidth(0.7)
    c.rect(margin_left, y - meta_h, content_width, meta_h, stroke=1, fill=0)
    my = y - 5
    for label, val in meta_rows:
        draw_text(width - margin_right - 6, my, label, reg, 8, colors.HexColor("#2c3e50"), align="right")
        draw_text(margin_left + 6, my, str(val), reg, 8, colors.black, align="left")
        my -= 6 * mm
    y -= meta_h + 6 * mm

    # ---- Lines table ----
    if lines:
        headers = ["#", "المنتج / الوصف", "الكمية", "سعر الوحدة", "الضريبة (%)", "الإجمالي"]
        col_widths = [8 * mm, 55 * mm, 18 * mm, 22 * mm, 18 * mm, 22 * mm]
        table_w = sum(col_widths)
        table_x = width - margin_right - table_w
        row_h = 7 * mm
        header_h = 8 * mm
        table_y = y

        # Header
        c.setFillColor(colors.HexColor("#ecf0f1"))
        c.rect(table_x, table_y - header_h, table_w, header_h, stroke=0, fill=1)
        c.setStrokeColor(colors.HexColor("#bdc3c7"))
        c.setLineWidth(0.6)
        c.rect(table_x, table_y - header_h, table_w, header_h, stroke=1, fill=0)
        cx = table_x + table_w
        for i, h in enumerate(headers):
            cx -= col_widths[i]
            draw_text(cx + col_widths[i] - 3, table_y - header_h + 3, h, bold, 8, colors.HexColor("#2c3e50"), align="right")

        # Rows
        ty = table_y - header_h
        c.setFont(reg, 8)
        for idx, line in enumerate(lines, 1):
            if ty < margin_bottom + 20 * mm:
                c.showPage()
                draw_page_footer(c.getPageNumber())
                c.setFont(reg, 8)
                ty = height - margin_top
                c.setFillColor(colors.HexColor("#ecf0f1"))
                c.rect(table_x, ty - header_h, table_w, header_h, stroke=0, fill=1)
                c.rect(table_x, ty - header_h, table_w, header_h, stroke=1, fill=0)
                cx = table_x + table_w
                for i, h in enumerate(headers):
                    cx -= col_widths[i]
                    draw_text(cx + col_widths[i] - 3, ty - header_h + 3, h, bold, 8, colors.HexColor("#2c3e50"), align="right")
                ty -= header_h
            vals = [
                str(idx),
                line.get("product_id_display") or line.get("product_name") or line.get("name") or "",
                _money(_line_qty(line)),
                _money(line.get("price_unit") or 0),
                _line_tax(line),
                _money(_line_total(line)),
            ]
            ty -= row_h
            c.setStrokeColor(colors.HexColor("#bdc3c7"))
            c.setLineWidth(0.4)
            c.rect(table_x, ty - row_h, table_w, row_h, stroke=1, fill=0)
            cx = table_x + table_w
            for i, v in enumerate(vals):
                cx -= col_widths[i]
                al = "right" if i in (0, 2, 3, 4, 5) else "right"
                draw_text(cx + col_widths[i] - 3, ty - row_h + 3, _shape(v), reg, 8, colors.black, align="right")
        y = ty - 4 * mm

    # ---- Totals ----
    amount_untaxed = doc.get("amount_untaxed")
    amount_tax = doc.get("amount_tax")
    amount_total = doc.get("amount_total")
    if not amount_total:
        amount_total = sum(_line_total(l) for l in lines if isinstance(l, dict))
    if not amount_untaxed:
        amount_untaxed = amount_total - (amount_tax or 0)
    if not amount_tax:
        amount_tax = amount_total - amount_untaxed

    total_rows = [
        ("المجموع قبل الضريبة", _money(amount_untaxed)),
        ("الضريبة", _money(amount_tax)),
        ("الإجمالي", _money(amount_total)),
    ]
    tot_w = 55 * mm
    tot_x = width - margin_right - tot_w
    tot_h = len(total_rows) * 7 * mm + 4 * mm
    c.setFillColor(colors.HexColor("#f8f9fa"))
    c.rect(tot_x, y - tot_h, tot_w, tot_h, stroke=0, fill=1)
    c.setStrokeColor(colors.HexColor("#bdc3c7"))
    c.rect(tot_x, y - tot_h, tot_w, tot_h, stroke=1, fill=0)
    ty2 = y - 6
    for label, val in total_rows:
        bold_font = bold if label == "الإجمالي" else reg
        bold_size = 9 if label == "الإجمالي" else 8
        bcolor = colors.HexColor("#2c3e50") if label == "الإجمالي" else colors.HexColor("#2c3e50")
        draw_text(tot_x + tot_w - 6, ty2, label, bold_font, bold_size, bcolor, align="right")
        draw_text(tot_x + 6, ty2, val, bold_font, bold_size, colors.black, align="left")
        ty2 -= 7 * mm
    y -= tot_h + 8 * mm

    # ---- Notes ----
    note = doc.get("note") or ""
    if note:
        draw_text(width - margin_right, y, "ملاحظات / شروط:", bold, 8.5, colors.HexColor("#2c3e50"), align="right")
        y -= 5 * mm
        draw_text(width - margin_right, y, note, reg, 8, colors.HexColor("#444444"), align="right")
        y -= 8 * mm

    # ---- Footer ----
    draw_page_footer(c.getPageNumber())

    c.showPage()
    c.save()
    buf.seek(0)
    return buf.read()


def company_tagline(company: dict) -> str:
    tag = company.get("tagline") or ""
    if tag:
        return tag
    return "نظام إدارة موارد المؤسسات"


def build_invoice(move, company=None, partner=None, lines=None):
    import io
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.pagesizes import A4
    try:
        from erp.orm import registry
    except Exception:
        registry = None
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, rightMargin=40, leftMargin=40, topMargin=40, bottomMargin=40)
    styles = getSampleStyleSheet()
    elems = []
    elems.append(Paragraph(_shape((company or {}).get("name") or "PyERP"), styles["Title"]))
    elems.append(Paragraph(_shape("فاتورة / Invoice"), styles["Heading2"]))
    elems.append(Spacer(1, 12))
    info = [
        [_shape("الرقم"), _shape(move.get("name") or ""), _shape("التاريخ"), _shape(move.get("date") or "")],
        [_shape("الشريك"), _shape((partner or {}).get("name") or ""), _shape("المرجع"), _shape(move.get("ref") or "")],
    ]
    t = Table(info, colWidths=[80, 180, 80, 180])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey), ("BACKGROUND", (0, 0), (0, -1), colors.lightgrey), ("BACKGROUND", (2, 0), (2, -1), colors.lightgrey)]))
    elems.append(t)
    elems.append(Spacer(1, 12))
    data = [[_shape("الحساب"), _shape("البيان"), _shape("مدين"), _shape("دائن")]]
    for ln in (lines or []):
        acc = ""
        if registry and ln.get("account_id"):
            try:
                acc = registry.get("account.account").read(ln["account_id"], load=False)[0]["name"]
            except Exception:
                acc = ""
        data.append([_shape(acc), _shape(ln.get("name") or ""), str(ln.get("debit") or 0), str(ln.get("credit") or 0)])
    tt = Table(data, colWidths=[160, 200, 80, 80])
    tt.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey), ("ALIGN", (2, 0), (-1, -1), "RIGHT")]))
    elems.append(tt)
    elems.append(Spacer(1, 12))
    elems.append(Paragraph(_shape("الإجمالي: %s" % move.get("amount_total")), styles["Heading3"]))
    doc.build(elems)
    buf.seek(0)
    return buf.read()

