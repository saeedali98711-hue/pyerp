"""Accounting module: chart of accounts, journals, invoices, payments, taxes."""
import datetime
import collections
import time
from erp.orm import BaseModel, registry
from erp import fields as f

_HOME_CACHE = {}
_ANALYTICS_CACHE = {}


def _read_one(model_name, oid, load=False):
    """قراءة سجل واحد بأمان؛ تُرجع قاموساً فارغاً إذا لم يُوجد السجل أو كان الـ id غير صالح."""
    if not oid:
        return {}
    recs = registry.get(model_name).read([oid], load=load)
    return recs[0] if recs else {}

manifest = {
    "name": "الحسابات",
    "depends": ["base", "product"],
}


def _resolve_company(company_id=None):
    Comp = registry.get("res.company")
    if Comp is None:
        return {}
    if company_id:
        recs = Comp.read([company_id], load=False)
        if recs:
            return recs[0]
    c = Comp.search([], limit=1)
    return Comp.read(c[0], load=False)[0] if c else {}


def account_id_by_code(code):
    Acc = registry.get("account.account")
    if Acc is None or not code:
        return None
    found = Acc.search([("code", "=", code)], limit=1)
    return found[0] if found else None


def company_account_id(company_id, field_name, fallback_code):
    """Configured company account for a purpose, else the seed-code account."""
    comp = _resolve_company(company_id)
    if field_name and comp.get(field_name):
        return comp[field_name]
    return account_id_by_code(fallback_code)


def cash_account_ids():
    """Accounts of cash/bank journals (their configured account_id), if any."""
    Journal = registry.get("account.journal")
    out = []
    if Journal is not None:
        for jid in Journal.search([("type", "in", ["cash", "bank"])]):
            jr = Journal.read([jid], load=False)
            if jr and jr[0].get("account_id") and jr[0]["account_id"] not in out:
                out.append(jr[0]["account_id"])
    return out


class AccountAccount(BaseModel):
    _name = "account.account"
    _description = "الحساب"
    _sql_constraints = [("code_uniq", "UNIQUE(code)", "رمز الحساب موجود مسبقاً، يرجى استخدام رمز فريد.")]
    name = f.Char(string="الاسم", required=True)
    code = f.Char(string="الرمز", required=True)
    parent_id = f.Many2one("account.account", string="الحساب الأب")
    user_type = f.Selection(
        [("asset", "أصل"), ("liability", "التزام"),
         ("equity", "حقوق ملكية"), ("income", "إيراد"),
         ("expense", "مصروف")],
        string="النوع", default="asset")
    reconcile = f.Boolean(string="السماح بالتسوية", default=False)
    active = f.Boolean(string="نشط", default=True)
    _order = "code"


class AccountJournal(BaseModel):
    _name = "account.journal"
    _description = "اليومية"
    name = f.Char(string="الاسم", required=True)
    code = f.Char(string="الرمز المختصر", required=True)
    type = f.Selection(
        [("sale", "مبيعات"), ("purchase", "مشتريات"),
         ("cash", "نقدية"), ("bank", "بنك"),
          ("general", "عامة")],
        string="النوع", default="general")
    active = f.Boolean(string="نشط", default=True)
    account_id = f.Many2one("account.account", string="الحساب الافتراضي")
    _order = "code"


class AccountTax(BaseModel):
    _name = "account.tax"
    _description = "الضريبة"
    name = f.Char(string="الاسم", required=True)
    amount = f.Float(string="النسبة (%)", default=0.0)
    account_id = f.Many2one("account.account", string="حساب الضريبة")
    type = f.Selection(
        [("percent", "نسبة مئوية"), ("fixed", "مبلغ ثابت")],
        string="النوع", default="percent")
    active = f.Boolean(string="نشط", default=True)
    _order = "name"


class AccountMoveLine(BaseModel):
    _name = "account.move.line"
    _description = "بند اليومية"
    move_id = f.Many2one("account.move", string="الحركة")
    account_id = f.Many2one("account.account", string="الحساب", required=True)
    partner_id = f.Many2one("res.partner", string="الشريك")
    product_id = f.Many2one("product.product", string="المنتج/الصنف")
    analytic_id = f.Many2one("account.analytic.account", string="المركز التحليلي")
    name = f.Char(string="البيان")
    debit = f.Float(string="مدين", default=0.0)
    credit = f.Float(string="دائن", default=0.0)
    date_maturity = f.Date(string="تاريخ الاستحقاق")
    full_reconcile_id = f.Many2one("account.full.reconcile", string="التسوية")

    @classmethod
    def _check_move_open(cls, ids):
        if isinstance(ids, int):
            ids = [ids]
        Move = registry.get("account.move")
        for lid in ids:
            ln = cls.read(lid, load=False)
            if not ln or not ln[0].get("move_id"):
                continue
            mv = Move.read(ln[0]["move_id"], load=False)
            if mv and mv[0].get("state") == "posted":
                raise ValueError("لا يمكن تعديل بنود قيد مرحّل")

    @classmethod
    def write(cls, ids, vals):
        cls._check_move_open(ids)
        return super().write(ids, vals)

    @classmethod
    def unlink(cls, ids):
        cls._check_move_open(ids)
        return super().unlink(ids)


class AccountAnalyticAccount(BaseModel):
    """Analytic account (مركز تحليلي) for cost/revenue distribution."""
    _name = "account.analytic.account"
    _description = "المركز التحليلي"
    name = f.Char(string="الاسم", required=True)
    code = f.Char(string="الرمز")
    active = f.Boolean(string="نشط", default=True)
    _order = "name"


class AccountFullReconcile(BaseModel):
    """Groups reconciled move lines (تسوية)."""
    _name = "account.full.reconcile"
    _description = "تسوية بنود"
    name = f.Char(string="المرجع")
    date = f.Date(string="التاريخ")
    _order = "id desc"


class AccountMove(BaseModel):
    _name = "account.move"
    _description = "قيد اليومية"
    name = f.Char(string="الرقم")
    journal_id = f.Many2one("account.journal", string="اليومية", required=True)
    partner_id = f.Many2one("res.partner", string="الشريك")
    company_id = f.Many2one("res.company", string="الشركة")
    branch_id = f.Many2one("res.branch", string="الفرع")
    user_id = f.Many2one("res.users", string="المسؤول")
    date = f.Date(string="التاريخ")
    ref = f.Char(string="المرجع")
    state = f.Selection(
        [("draft", "مسودة"), ("posted", "مُرحّل")],
        string="الحالة", default="draft")
    move_type = f.Selection(
        [("out_invoice", "فاتورة عميل"), ("out_refund", "إشعار دائن عميل"),
         ("in_invoice", "فاتورة مورد"), ("in_refund", "إشعار دائن مورد"),
         ("entry", "قيد يومية")],
        string="نوع المستند", default="entry")
    reversed_entry_id = f.Many2one("account.move", string="المستند الأصلي")
    amount_total = f.Float(string="الإجمالي", compute="_compute_amount_total")
    amount_total_signed = f.Float(string="الإجمالي (بإشارة)", compute="_compute_amount_signed")
    amount_residual = f.Float(string="المتبقي", compute="_compute_amount_residual")
    zatca_qr = f.Char(string="ZATCA QR")
    zatca_status = f.Selection([("draft", "مسودة"), ("submitted", "مُعتمد")],
                               string="ZATCA", default="draft")
    line_ids = f.One2many("account.move.line", "move_id", string="السطور")
    _order = "id desc"

    @classmethod
    def _ensure_journal(cls):
        j = registry.get("account.journal")
        found = j.search([], limit=1)
        if found:
            return found[0]
        return j.create({"name": "عامة", "code": "GEN", "type": "general"})

    # ----- computed totals (always derived from lines) -----
    @classmethod
    def _lines_of(cls, rec):
        if not rec.get("id"):
            return []
        Line = registry.get("account.move.line")
        return Line.read(Line.search([("move_id", "=", rec["id"])]), load=False)

    @classmethod
    def _compute_amount_total(cls, rec):
        return round(sum((ln.get("debit") or 0) for ln in cls._lines_of(rec)), 2)

    @classmethod
    def _is_refund(cls, move_type):
        return move_type in ("out_refund", "in_refund")

    @classmethod
    def _compute_amount_signed(cls, rec):
        total = rec.get("amount_total")
        if total is None:
            total = cls._compute_amount_total(rec)
        return round(-total if cls._is_refund(rec.get("move_type")) else total, 2)

    @classmethod
    def _allocated_abs(cls, move_id):
        Alloc = registry.get("account.payment.allocation")
        Pay = registry.get("account.payment")
        if Alloc is None or Pay is None:
            return 0.0
        total = 0.0
        posted = {}
        for aid in Alloc.search([("move_id", "=", move_id)]):
            a = Alloc.read(aid, load=False)[0]
            pid = a.get("payment_id")
            if pid not in posted:
                pr = Pay.read([pid], load=False) if pid else []
                posted[pid] = bool(pr) and pr[0].get("state") == "posted"
            if posted.get(pid):
                total += a.get("amount") or 0
        return round(total, 2)

    @classmethod
    def _compute_amount_residual(cls, rec):
        if rec.get("move_type") not in ("out_invoice", "out_refund",
                                        "in_invoice", "in_refund"):
            return 0.0
        total = rec.get("amount_total")
        if total is None:
            total = cls._compute_amount_total(rec)
        if rec.get("state") != "posted":
            return round(-total if cls._is_refund(rec.get("move_type")) else total, 2)
        resid = round(max(total - cls._allocated_abs(rec["id"]), 0.0), 2)
        return -resid if cls._is_refund(rec.get("move_type")) else resid

    @classmethod
    def _backfill_move_types(cls):
        """Infer move_type from journal type for pre-existing entry moves."""
        Journal = registry.get("account.journal")
        for mid in cls.search([("move_type", "=", "entry")]):
            mv = cls.read(mid, load=False)[0]
            if not mv.get("journal_id"):
                continue
            j = Journal.read([mv["journal_id"]], load=False)
            if not j:
                continue
            jt = j[0].get("type")
            if jt == "sale":
                super().write(mid, {"move_type": "out_invoice"})
            elif jt == "purchase":
                super().write(mid, {"move_type": "in_invoice"})

    @classmethod
    def create(cls, vals):
        vals = dict(vals)
        if not vals.get("journal_id"):
            vals["journal_id"] = cls._ensure_journal()
        if not vals.get("name"):
            vals["name"] = cls._next_ref("INV/")
        if not vals.get("move_type"):
            vals["move_type"] = "entry"
            j = registry.get("account.journal").read(
                [vals["journal_id"]], load=False) if vals.get("journal_id") else []
            if j:
                if j[0].get("type") == "sale":
                    vals["move_type"] = "out_invoice"
                elif j[0].get("type") == "purchase":
                    vals["move_type"] = "in_invoice"
        return super().create(vals)

    @classmethod
    def write(cls, ids, vals):
        if isinstance(ids, int):
            ids = [ids]
        for r in cls.read(ids, load=False):
            if r.get("state") == "posted":
                raise ValueError("لا يمكن تعديل قيد مرحّل، أنشئ قيداً عكسياً بدلاً من ذلك")
        return super().write(ids, vals)

    @classmethod
    def unlink(cls, ids):
        if isinstance(ids, int):
            ids = [ids]
        for r in cls.read(ids, load=False):
            if r.get("state") == "posted":
                raise ValueError("لا يمكن حذف قيد مرحّل")
        return super().unlink(ids)

    @classmethod
    def action_export_csv(cls):
        import csv, io
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["الرقم", "التاريخ", "الشريك", "الإجمالي", "الحالة"])
        for r in cls.read(cls.search([]), load=False):
            p = ""
            if r["partner_id"]:
                pr = registry.get("res.partner").read(r["partner_id"], load=False)
                p = pr[0]["name"] if pr else ""
            w.writerow([r["name"], r["date"] or "", p, r["amount_total"], r["state"]])
        return buf.getvalue()

    @classmethod
    def _zatca_tlv(cls, tag, value):
        data = str(value).encode("utf-8")
        return bytes([tag, len(data)]) + data

    @classmethod
    def zatca_decode(cls, qr_b64):
        """Decode a ZATCA TLV QR payload into {tag: value} (phase-1 tags)."""
        import base64
        raw = base64.b64decode(qr_b64 or "")
        out = {}
        i = 0
        while i + 1 < len(raw):
            tag, length = raw[i], raw[i + 1]
            out[tag] = raw[i + 2:i + 2 + length].decode("utf-8", errors="replace")
            i += 2 + length
        return out

    @classmethod
    def action_zatca(cls, oid):
        """Generate the ZATCA phase-1 QR (TLV tags 1-5, Base64)."""
        import base64
        r = cls.read(oid, load=False)[0]
        company = _resolve_company(r.get("company_id"))
        seller_name = company.get("name") or ""
        seller_vat = company.get("vat") or ""
        if not seller_name and r.get("partner_id"):
            pr = registry.get("res.partner").read(r["partner_id"], load=False)
            seller_name = pr[0].get("name") or "" if pr else ""
        total = round(r.get("amount_total") or cls._compute_amount_total(r), 2)
        tax_acc_ids = set()
        Tax = registry.get("account.tax")
        if Tax is not None:
            for tid in Tax.search([]):
                tr = Tax.read(tid, load=False)[0]
                if tr.get("account_id"):
                    tax_acc_ids.add(tr["account_id"])
        if company.get("tax_account_id"):
            tax_acc_ids.add(company["tax_account_id"])
        _fb_tax = company_account_id(r.get("company_id"), "tax_account_id", "2100")
        if _fb_tax:
            tax_acc_ids.add(_fb_tax)
        vat = 0.0
        for ln in cls._lines_of(r):
            if ln.get("account_id") in tax_acc_ids:
                vat += (ln.get("debit") or 0) + (ln.get("credit") or 0)
        date_part = r.get("date") or datetime.date.today().isoformat()
        ts = date_part + "T" + datetime.datetime.now().strftime("%H:%M:%SZ")
        payload = b"".join([
            cls._zatca_tlv(1, seller_name),
            cls._zatca_tlv(2, seller_vat),
            cls._zatca_tlv(3, ts),
            cls._zatca_tlv(4, f"{total:.2f}"),
            cls._zatca_tlv(5, f"{round(vat, 2):.2f}"),
        ])
        super().write(oid, {"zatca_qr": base64.b64encode(payload).decode("ascii")})
        return True

    @classmethod
    def action_zatca_submit(cls, oid):
        cls.action_zatca(oid)
        super().write(oid, {"zatca_status": "submitted"})
        return True

    @classmethod
    def action_post(cls, oid):
        # lock-date check
        move = cls.read(oid)[0]
        company = None
        if move["company_id"]:
            company = registry.get("res.company").read(move["company_id"], load=False)[0]
        else:
            c = registry.get("res.company").search([], limit=1)
            company = registry.get("res.company").read(c[0], load=False)[0] if c else {}
        lock = (company or {}).get("lock_date")
        if lock and move["date"] and move["date"] < lock:
            raise ValueError(f"التاريخ قبل تاريخ القفل ({lock})")
        # balance check: total debit must equal total credit
        deb = cred = 0.0
        for lid in registry.get("account.move.line").search([("move_id", "=", oid)]):
            ln = registry.get("account.move.line").read(lid, load=False)[0]
            deb += ln["debit"] or 0
            cred += ln["credit"] or 0
        if round(deb, 2) != round(cred, 2):
            raise ValueError(f"القيد غير متوازن: مدين {deb:.2f} ≠ دائن {cred:.2f}")
        cls.write(oid, {"state": "posted"})
        cls.sync_partner(oid)
        return True

    @classmethod
    def sync_partner(cls, oid):
        """Propagate a posted move to the partner's balance/statistics."""
        move = cls.read(oid, load=False)[0]
        if move["partner_id"]:
            registry.get("res.partner").update_stats(move["partner_id"])
        return True

    @classmethod
    def action_cancel(cls, oid):
        r = cls.read(oid, load=False)[0]
        if r.get("state") == "posted":
            raise ValueError("لا يمكن إلغاء قيد مرحّل، أنشئ قيداً عكسياً بدلاً من ذلك")
        return True

    @classmethod
    def action_reverse(cls, oid):
        orig = cls.read(oid, load=False)[0]
        if orig.get("state") != "posted":
            raise ValueError("يمكن عكس القيود المرحّلة فقط")
        Line = registry.get("account.move.line")
        rev_type = {"out_invoice": "out_refund", "in_invoice": "in_refund",
                    "out_refund": "out_invoice", "in_refund": "in_invoice"}.get(
                        orig.get("move_type"), "entry")
        rev_id = cls.create({
            "name": cls._next_ref("REV/"),
            "journal_id": orig["journal_id"],
            "partner_id": orig["partner_id"],
            "company_id": orig.get("company_id"),
            "branch_id": orig.get("branch_id"),
            "date": datetime.date.today().isoformat(),
            "ref": orig.get("name"),
            "state": "posted",
            "move_type": rev_type,
            "reversed_entry_id": oid,
        })
        for lid in Line.search([("move_id", "=", oid)]):
            ln = Line.read(lid, load=False)[0]
            Line.create({"move_id": rev_id, "account_id": ln["account_id"],
                         "partner_id": ln["partner_id"],
                         "analytic_id": ln.get("analytic_id"),
                         "name": ln["name"], "debit": ln["credit"] or 0.0,
                         "credit": ln["debit"] or 0.0,
                         "date_maturity": ln.get("date_maturity")})
        if orig["partner_id"]:
            registry.get("res.partner").update_stats(orig["partner_id"])
        return rev_id

    @classmethod
    def action_create_credit_note(cls, oid):
        """Create a posted credit-note/refund move mirroring this posted move
        with debit/credit swapped, linked via reversed_entry_id."""
        orig = cls.read(oid, load=False)[0]
        if orig.get("state") != "posted":
            raise ValueError("يمكن إنشاء إشعار دائن من مستند مرحّل فقط")
        type_map = {"out_invoice": "out_refund", "in_invoice": "in_refund",
                    "out_refund": "out_invoice", "in_refund": "in_invoice"}
        Line = registry.get("account.move.line")
        new_id = cls.create({
            "journal_id": orig["journal_id"],
            "partner_id": orig["partner_id"],
            "company_id": orig.get("company_id"),
            "branch_id": orig.get("branch_id"),
            "date": datetime.date.today().isoformat(),
            "ref": orig.get("name"),
            "state": "posted",
            "move_type": type_map.get(orig.get("move_type"), "entry"),
            "reversed_entry_id": oid,
        })
        for lid in Line.search([("move_id", "=", oid)]):
            ln = Line.read(lid, load=False)[0]
            Line.create({"move_id": new_id, "account_id": ln["account_id"],
                         "partner_id": ln["partner_id"],
                         "analytic_id": ln.get("analytic_id"),
                         "name": ln["name"], "debit": ln["credit"] or 0.0,
                         "credit": ln["debit"] or 0.0,
                         "date_maturity": ln.get("date_maturity")})
        if orig["partner_id"]:
            registry.get("res.partner").update_stats(orig["partner_id"])
        return new_id


class AccountPayment(BaseModel):
    _name = "account.payment"
    _description = "الدفعة"
    name = f.Char(string="الرقم")
    partner_id = f.Many2one("res.partner", string="الشريك")
    journal_id = f.Many2one("account.journal", string="اليومية")
    date = f.Date(string="التاريخ")
    amount = f.Float(string="المبلغ", default=0.0)
    payment_type = f.Selection(
        [("inbound", "واردة"), ("outbound", "صادرة")],
        string="النوع", default="inbound")
    state = f.Selection(
        [("draft", "مسودة"), ("posted", "مُرحّل")],
        string="الحالة", default="draft")
    move_id = f.Many2one("account.move", string="القيد المحاسبي")
    allocation_ids = f.One2many("account.payment.allocation", "payment_id",
                                string="تخصيصات الفواتير")
    amount_unallocated = f.Float(string="غير المخصص", compute="_compute_unallocated")
    _order = "id desc"

    @classmethod
    def _compute_unallocated(cls, rec):
        Alloc = registry.get("account.payment.allocation")
        total = 0.0
        if rec.get("id") and Alloc is not None:
            for aid in Alloc.search([("payment_id", "=", rec["id"])]):
                total += Alloc.read(aid, load=False)[0].get("amount") or 0
        return round((rec.get("amount") or 0) - total, 2)

    @classmethod
    def unlink(cls, ids):
        if isinstance(ids, int):
            ids = [ids]
        Alloc = registry.get("account.payment.allocation")
        if Alloc is not None:
            for pid in ids:
                aids = Alloc.search([("payment_id", "=", pid)])
                if aids:
                    Alloc.unlink(aids)
        return super().unlink(ids)

    @classmethod
    def action_post(cls, oid):
        pay = cls.read(oid, load=False)[0]
        if pay.get("state") == "posted":
            raise ValueError("الدفعة مرحّلة مسبقاً")
        amount = round(pay.get("amount") or 0, 2)
        if amount <= 0:
            raise ValueError("مبلغ الدفعة يجب أن يكون أكبر من صفر")
        Move = registry.get("account.move")
        Line = registry.get("account.move.line")
        Acc = registry.get("account.account")
        # validate allocations against this payment and each invoice residual
        Alloc = registry.get("account.payment.allocation")
        alloc_total = 0.0
        for aid in Alloc.search([("payment_id", "=", oid)]):
            al = Alloc.read(aid, load=False)[0]
            amt = round(al.get("amount") or 0, 2)
            if amt <= 0:
                raise ValueError("مبلغ التخصيص يجب أن يكون أكبر من صفر")
            alloc_total += amt
            mvr = Move.read([al["move_id"]], load=False) if al.get("move_id") else []
            if not mvr or mvr[0].get("move_type") not in (
                    "out_invoice", "out_refund", "in_invoice", "in_refund"):
                raise ValueError("يمكن تخصيص الدفعات للفواتير فقط")
            resid_abs = abs(mvr[0].get("amount_residual") or 0)
            if amt > resid_abs + 0.005:
                raise ValueError(
                    f"المبلغ المخصص ({amt}) أكبر من المتبقي على {mvr[0].get('name')} ({resid_abs})")
        if alloc_total > amount + 0.005:
            raise ValueError("مجموع التخصيصات أكبر من مبلغ الدفعة")
        journal = None
        jtype = "cash"
        j = None
        if pay.get("journal_id"):
            j = registry.get("account.journal").read(pay["journal_id"], load=False)
            if j:
                journal = pay["journal_id"]
                jtype = j[0].get("type") or "cash"
        inbound = pay.get("payment_type") == "inbound"
        cash_id = None
        if j and j[0].get("account_id"):
            cash_id = j[0]["account_id"]
        if not cash_id:
            cash_code = "1010" if jtype == "bank" else "1000"
            cash_id = account_id_by_code(cash_code) or account_id_by_code("1000")
        partner_acc_id = company_account_id(
            None, "receivable_account_id" if inbound else "payable_account_id",
            "1200" if inbound else "2000")
        cash = [cash_id] if cash_id else []
        partner_acc = [partner_acc_id] if partner_acc_id else []
        if not cash or not partner_acc:
            raise ValueError("حسابات النقدية أو الشريك غير موجودة في شجرة الحسابات")
        mv = Move.create({
            "name": Move._next_ref("PAYIN/" if inbound else "PAYOUT/"),
            "journal_id": journal or Move._ensure_journal(),
            "partner_id": pay["partner_id"],
            "date": pay.get("date") or datetime.date.today().isoformat(),
            "ref": pay.get("name"),
            "state": "posted",
        })
        if inbound:
            Line.create({"move_id": mv, "account_id": cash[0],
                         "partner_id": pay["partner_id"], "name": "تحصيل دفعة",
                         "debit": amount})
            Line.create({"move_id": mv, "account_id": partner_acc[0],
                         "partner_id": pay["partner_id"], "name": "تحصيل دفعة",
                         "credit": amount})
        else:
            Line.create({"move_id": mv, "account_id": partner_acc[0],
                         "partner_id": pay["partner_id"], "name": "سداد دفعة",
                         "debit": amount})
            Line.create({"move_id": mv, "account_id": cash[0],
                         "partner_id": pay["partner_id"], "name": "سداد دفعة",
                         "credit": amount})
        cls.write(oid, {"state": "posted", "move_id": mv})
        if pay["partner_id"]:
            registry.get("res.partner").update_stats(pay["partner_id"])
        return True


class AccountPaymentAllocation(BaseModel):
    _name = "account.payment.allocation"
    _description = "تخصيص دفعة لفاتورة"
    payment_id = f.Many2one("account.payment", string="الدفعة", required=True)
    move_id = f.Many2one("account.move", string="الفاتورة", required=True)
    amount = f.Float(string="المبلغ المخصص", required=True)
    _order = "id"

    @classmethod
    def _check_payment_open(cls, payment_ids):
        Pay = registry.get("account.payment")
        for pid in payment_ids or []:
            if pid:
                p = Pay.read([pid], load=False)
                if p and p[0].get("state") == "posted":
                    raise ValueError("لا يمكن تعديل تخصيصات دفعة مرحّلة")

    @classmethod
    def create(cls, vals):
        vals = dict(vals)
        cls._check_payment_open([vals.get("payment_id")])
        return super().create(vals)

    @classmethod
    def write(cls, ids, vals):
        if isinstance(ids, int):
            ids = [ids]
        cls._check_payment_open(
            [r.get("payment_id") for r in cls.read(ids, load=False)])
        return super().write(ids, vals)

    @classmethod
    def unlink(cls, ids):
        if isinstance(ids, int):
            ids = [ids]
        cls._check_payment_open(
            [r.get("payment_id") for r in cls.read(ids, load=False)])
        return super().unlink(ids)


class AccountFiscalPosition(BaseModel):
    _name = "account.fiscal.position"
    _description = "الوضع الضريبي"
    name = f.Char(string="الاسم", required=True)
    active = f.Boolean(string="نشط", default=True)
    tax_ids = f.One2many("account.fiscal.position.tax", "position_id",
                         string="خرائط الضرائب")
    account_ids = f.One2many("account.fiscal.position.account", "position_id",
                             string="خرائط الحسابات")

    @classmethod
    def _partner_position(cls, partner_id):
        if not partner_id:
            return None
        Partner = registry.get("res.partner")
        recs = Partner.read([partner_id], load=False) if Partner else []
        return recs[0].get("fiscal_position_id") if recs else None

    @classmethod
    def map_tax(cls, position_id, tax_id):
        """Destination tax for a source tax under a fiscal position."""
        if not position_id or not tax_id:
            return tax_id
        TaxMap = registry.get("account.fiscal.position.tax")
        found = TaxMap.search([("position_id", "=", position_id),
                               ("tax_src_id", "=", tax_id)], limit=1) if TaxMap else []
        if found:
            row = TaxMap.read(found[0], load=False)[0]
            return row.get("tax_dest_id") or tax_id
        return tax_id

    @classmethod
    def map_account(cls, position_id, account_id):
        """Destination account for a source account under a fiscal position."""
        if not position_id or not account_id:
            return account_id
        AccMap = registry.get("account.fiscal.position.account")
        found = AccMap.search([("position_id", "=", position_id),
                               ("account_src_id", "=", account_id)], limit=1) if AccMap else []
        if found:
            row = AccMap.read(found[0], load=False)[0]
            return row.get("account_dest_id") or account_id
        return account_id

    @classmethod
    def map_tax_for_partner(cls, partner_id, tax_id):
        return cls.map_tax(cls._partner_position(partner_id), tax_id)

    @classmethod
    def map_account_for_partner(cls, partner_id, account_id):
        return cls.map_account(cls._partner_position(partner_id), account_id)

    @classmethod
    def map_account_for_position(cls, position_id, account_id):
        return cls.map_account(position_id, account_id)


class AccountFiscalPositionTax(BaseModel):
    _name = "account.fiscal.position.tax"
    _description = "خريطة ضريبة في الوضع الضريبي"
    position_id = f.Many2one("account.fiscal.position", string="الوضع الضريبي",
                             required=True)
    tax_src_id = f.Many2one("account.tax", string="الضريبة الأصلية", required=True)
    tax_dest_id = f.Many2one("account.tax", string="الضريبة الوجهة")
    _order = "id"


class AccountFiscalPositionAccount(BaseModel):
    _name = "account.fiscal.position.account"
    _description = "خريطة حساب في الوضع الضريبي"
    position_id = f.Many2one("account.fiscal.position", string="الوضع الضريبي",
                             required=True)
    account_src_id = f.Many2one("account.account", string="الحساب الأصلي",
                                 required=True)
    account_dest_id = f.Many2one("account.account", string="الحساب الوجهة")
    _order = "id"


def effective_tax_ids(partner_id, tax_ids):
    """Mapped (via the partner's fiscal position), de-duplicated tax ids."""
    FP = registry.get("account.fiscal.position")
    out = []
    for tid in tax_ids or []:
        if not tid:
            continue
        dest = FP.map_tax_for_partner(partner_id, tid) if FP else tid
        if dest and dest not in out:
            out.append(dest)
    return out


def line_tax_amounts(partner_id, tax_ids, subtotal):
    """[(tax_id, tax_record, amount)] with fiscal-position mapping applied."""
    Tax = registry.get("account.tax")
    out = []
    for tid in effective_tax_ids(partner_id, tax_ids):
        t = Tax.read([tid], load=False)[0]
        if t.get("type") == "fixed":
            amt = t.get("amount") or 0.0
        else:
            amt = subtotal * (t.get("amount") or 0) / 100.0
        out.append((tid, t, round(amt, 2)))
    return out


class AccountBankStatement(BaseModel):
    """Bank statement for reconciliation (كشف بنكي)."""
    _name = "account.bank.statement"
    _description = "كشف بنكي"
    name = f.Char(string="المرجع", required=True)
    journal_id = f.Many2one("account.journal", string="اليومية")
    date = f.Date(string="التاريخ")
    balance_start = f.Float(string="الرصيد الافتتاحي", default=0.0)
    balance_end = f.Float(string="الرصيد الختامي", default=0.0)
    state = f.Selection(
        [("draft", "مسودة"), ("open", "مفتوح"), ("done", "مؤكد")],
        string="الحالة", default="draft")
    line_ids = f.One2many("account.bank.statement.line", "statement_id", string="السطور")
    _order = "id desc"

    @classmethod
    def action_open(cls, oid):
        cls.write(oid, {"state": "open"})
        return True

    @classmethod
    def action_reconcile(cls, oid, line_id):
        """Mark a statement line reconciled and post its journal entry."""
        ln = registry.get("account.bank.statement.line").read(line_id, load=False)[0]
        registry.get("account.bank.statement.line").write(line_id, {"reconciled": True})
        st = cls.read(oid, load=False)[0]
        _jr = registry.get("account.journal").read(
            [st["journal_id"]], load=False) if st.get("journal_id") else []
        _cash_id = (_jr[0].get("account_id") if _jr and _jr[0].get("account_id")
                    else None) or account_id_by_code("1000")
        cash = [_cash_id] if _cash_id else []
        if cash and ln["amount"]:
            mv = registry.get("account.move").create({
                "name": f"REC/{registry.get('account.bank.statement').search_count([])+1:04d}",
                "journal_id": st["journal_id"], "partner_id": ln["partner_id"],
                "date": ln["date"] or datetime.date.today().isoformat(),
                "ref": st["name"], "state": "posted",
            })
            if ln["amount"] > 0:
                registry.get("account.move.line").create({"move_id": mv, "account_id": cash[0],
                    "name": ln["name"], "debit": ln["amount"]})
                _inc = company_account_id(None, "income_account_id", "4000")
                rev = [_inc] if _inc else []
                if rev:
                    registry.get("account.move.line").create({"move_id": mv, "account_id": rev[0],
                        "name": ln["name"], "credit": ln["amount"]})
            else:
                registry.get("account.move.line").create({"move_id": mv, "account_id": cash[0],
                    "name": ln["name"], "credit": -ln["amount"]})
                _exp = company_account_id(None, "expense_account_id", "6000")
                exp = [_exp] if _exp else []
                if exp:
                    registry.get("account.move.line").create({"move_id": mv, "account_id": exp[0],
                        "name": ln["name"], "debit": -ln["amount"]})
        return True

    @classmethod
    def action_done(cls, oid):
        cls.write(oid, {"state": "done"})
        return True

    @classmethod
    def action_import(cls, oid, rows):
        st = cls.read(oid, load=False)[0]
        bal = st.get("balance_start") or 0.0
        Line = registry.get("account.bank.statement.line")
        for r in rows or []:
            amt = float(r.get("amount") or 0)
            bal += amt
            Line.create({
                "statement_id": oid,
                "date": r.get("date") or datetime.date.today().isoformat(),
                "name": r.get("name") or r.get("label") or "",
                "amount": amt,
            })
        cls.write(oid, {"balance_end": round(bal, 3)})
        return True

    @classmethod
    def action_parse_mt940(cls, oid, text):
        import re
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


class AccountBankStatementLine(BaseModel):
    _name = "account.bank.statement.line"
    _description = "بند كشف بنكي"
    statement_id = f.Many2one("account.bank.statement", string="الكشف", required=True)
    partner_id = f.Many2one("res.partner", string="الشريك")
    name = f.Char(string="البيان")
    date = f.Date(string="التاريخ")
    amount = f.Float(string="المبلغ", default=0.0)
    reconciled = f.Boolean(string="تمت التسوية", default=False)
    move_id = f.Many2one("account.move", string="القيد")
    _order = "id"

    @classmethod
    def action_reconcile(cls, oid, move_id=None):
        vals = {"reconciled": True}
        if move_id:
            vals["move_id"] = move_id
        cls.write(oid, vals)
        return True


class AccountReport(BaseModel):
    """Financial reports: trial balance, P&L, balance sheet, aging."""
    _name = "account.report"
    _description = "التقارير المالية"
    name = f.Char(string="العنوان")

    @classmethod
    def _move_posted(cls, move_id, cache):
        if move_id not in cache:
            mv = registry.get("account.move").read(move_id, load=False) if move_id else []
            cache[move_id] = bool(mv) and mv[0].get("state") == "posted"
        return cache[move_id]

    @classmethod
    def _balance(cls, account_id, branch_id=None):
        deb = cred = 0.0
        cache = {}
        for lid in registry.get("account.move.line").search([("account_id", "=", account_id)]):
            ln = registry.get("account.move.line").read(lid, load=False)[0]
            if not cls._move_posted(ln.get("move_id"), cache):
                continue
            if branch_id:
                mv = registry.get("account.move").read(ln.get("move_id"), load=False) \
                    if ln.get("move_id") else []
                if not mv or mv[0].get("branch_id") != branch_id:
                    continue
            deb += ln["debit"] or 0
            cred += ln["credit"] or 0
        return deb, cred

    @classmethod
    def trial_balance(cls, branch_id=None):
        out = []
        for aid in registry.get("account.account").search([], order="code"):
            acc = registry.get("account.account").read(aid, load=False)[0]
            deb, cred = cls._balance(aid, branch_id)
            if deb == 0 and cred == 0:
                continue
            out.append({"code": acc["code"], "account": acc["name"],
                        "debit": round(deb, 2), "credit": round(cred, 2),
                        "balance": round(deb - cred, 2)})
        return out

    @classmethod
    def profit_loss(cls, branch_id=None):
        out = []
        inc = exp = 0.0
        for aid in registry.get("account.account").search(
                [("user_type", "in", ["income", "expense"])], order="code"):
            acc = registry.get("account.account").read(aid, load=False)[0]
            deb, cred = cls._balance(aid, branch_id)
            net = cred - deb  # income positive, expense negative
            if acc["user_type"] == "expense":
                net = deb - cred
                exp += net
            else:
                inc += net
            if net:
                out.append({"code": acc["code"], "account": acc["name"], "net": round(net, 2)})
        out.append({"code": "", "account": "إجمالي الإيرادات", "net": round(inc, 2)})
        out.append({"code": "", "account": "إجمالي المصروفات", "net": round(exp, 2)})
        out.append({"code": "", "account": "صافي الربح", "net": round(inc - exp, 2)})
        return out

    @classmethod
    def balance_sheet(cls, branch_id=None):
        out = []
        assets = liab = equity = 0.0
        for aid in registry.get("account.account").search([], order="code"):
            acc = registry.get("account.account").read(aid, load=False)[0]
            deb, cred = cls._balance(aid, branch_id)
            ut = acc["user_type"]
            if ut == "asset":
                net = deb - cred; assets += net
            elif ut == "liability":
                net = cred - deb; liab += net
            elif ut == "equity":
                net = cred - deb; equity += net
            else:
                continue
            if net:
                out.append({"code": acc["code"], "account": acc["name"],
                            "type": ut, "balance": round(net, 2)})
        out.append({"code": "", "account": "إجمالي الأصول", "type": "asset", "balance": round(assets, 2)})
        out.append({"code": "", "account": "إجمالي الالتزامات", "type": "liability", "balance": round(liab, 2)})
        out.append({"code": "", "account": "إجمالي حقوق الملكية", "type": "equity", "balance": round(equity, 2)})
        return out

    @classmethod
    def general_ledger(cls, account_id=None, branch_id=None):
        """Detailed general ledger with running balance."""
        domain = []
        if account_id:
            domain.append(("account_id", "=", account_id))
        out = []
        cache = {}
        running = {}
        for lid in registry.get("account.move.line").search(domain, order="id"):
            ln = registry.get("account.move.line").read(lid, load=False)[0]
            if not cls._move_posted(ln.get("move_id"), cache):
                continue
            if branch_id:
                _mvb = registry.get("account.move").read(ln.get("move_id"), load=False) \
                    if ln.get("move_id") else []
                if not _mvb or _mvb[0].get("branch_id") != branch_id:
                    continue
            acc = registry.get("account.account").read(ln["account_id"], load=False)[0]
            partner = ""
            if ln["partner_id"]:
                partner = registry.get("res.partner").read(ln["partner_id"], load=False)[0]["name"]
            mv = registry.get("account.move").read(ln["move_id"], load=False)[0] \
                if ln.get("move_id") else {}
            aid = ln["account_id"]
            running[aid] = running.get(aid, 0.0) + (ln["debit"] or 0) - (ln["credit"] or 0)
            out.append({
                "date": mv.get("date") or "",
                "account": acc["name"], "partner": partner, "ref": ln["name"],
                "debit": ln["debit"], "credit": ln["credit"],
                "balance": round(running[aid], 2),
            })
        return out

    @classmethod
    def cash_flow(cls, branch_id=None):
        """Cash flow: net movement of cash/bank accounts."""
        out = []
        total = 0.0
        aids = cash_account_ids()
        if not aids:
            aids = registry.get("account.account").search(
                [("code", "in", ["1000", "1010", "1020"])])
        for aid in aids:
            acc = registry.get("account.account").read(aid, load=False)[0]
            deb, cred = cls._balance(aid, branch_id)
            net = deb - cred
            total += net
            if net:
                out.append({"account": acc["name"], "code": acc["code"],
                            "inflow": round(deb, 2), "outflow": round(cred, 2),
                            "net": round(net, 2)})
        out.append({"account": "صافي التدفق النقدي", "code": "",
                    "inflow": "", "outflow": "", "net": round(total, 2)})
        return out

    @classmethod
    def home(cls, branch_id=None):
        """Cross-module KPIs for the home dashboard (cached 60s, per branch)."""
        now = time.time()
        _k = branch_id or 0
        ent = _HOME_CACHE.get(_k)
        if ent and ent[0] > now:
            return ent[1]
        result = cls._home_compute(branch_id=branch_id)
        _HOME_CACHE[_k] = (now + 60, result)
        return result

    @classmethod
    def _home_compute(cls, branch_id=None):
        def _bd(model, dom):
            if branch_id and model in ("sale.order", "purchase.order", "stock.picking",
                                       "mrp.production", "pos.order"):
                return list(dom) + [("branch_id", "=", branch_id)]
            return list(dom)

        _blocs = set()
        if branch_id:
            _whs = registry.get("stock.warehouse").search([("branch_id", "=", branch_id)])
            if _whs:
                _blocs = set(registry.get("stock.location").search(
                    [("warehouse_id", "in", _whs)]))

        def _rule_here(r):
            if not branch_id:
                return True
            return bool(r.get("location_id")) and r.get("location_id") in _blocs
        def acc_bal(field, code):
            aid = company_account_id(None, field, code)
            if not aid:
                return 0.0
            d, c = cls._balance(aid, branch_id)
            return round(d - c, 2)

        def cash_bal():
            aids = cash_account_ids()
            if aids:
                total = 0.0
                for aid in aids:
                    d, c = cls._balance(aid, branch_id)
                    total += d - c
                return round(total, 2)
            return acc_bal(None, "1000")
        sales = sum(
            (_read_one("sale.order", o, load=False).get("amount_total") or 0)
            for o in registry.get("sale.order").search(_bd("sale.order", [("state", "in", ["sale", "done"])])))
        purchases = sum(
            (_read_one("purchase.order", o, load=False).get("amount_total") or 0)
            for o in registry.get("purchase.order").search(_bd("purchase.order", [("state", "in", ["purchase", "done"])])))
        if branch_id:
            _pcost = {}
            stock_value = 0.0
            for qid in registry.get("stock.quant").search([("location_id", "in", list(_blocs))]):
                qr = _read_one("stock.quant", qid, load=False)
                _pid = qr.get("product_id")
                if _pid not in _pcost:
                    _pr = _read_one("product.product", _pid, load=False)
                    _pcost[_pid] = _pr.get("avg_cost") or _pr.get("standard_price") or 0.0
                stock_value += (qr.get("quantity") or 0.0) * (_pcost[_pid] or 0.0)
        else:
            stock_value = sum(
                (_read_one("product.product", p, load=False).get("stock_value") or 0)
                for p in registry.get("product.product").search([]))
        def _qty_at(pid, lid):
            if not lid:
                return None
            total = 0.0
            for qid in registry.get("stock.quant").search(
                    [("product_id", "=", pid), ("location_id", "=", lid)]):
                total += (_read_one("stock.quant", qid, load=False).get("quantity") or 0)
            return total
        low = 0
        for rid in registry.get("stock.reordering.rule").search([("active", "=", True)]):
            r = _read_one("stock.reordering.rule", rid, load=False)
            if not _rule_here(r):
                continue
            prod = _read_one("product.product", r.get("product_id"), load=False)
            on_hand_q = _qty_at(r.get("product_id"), r.get("location_id"))
            if on_hand_q is None:
                on_hand_q = prod["qty_available"] or 0
            if on_hand_q < (r["product_min_qty"] or 0):
                low += 1
        import collections
        by_month = collections.OrderedDict()
        today = datetime.date.today()
        for i in range(5, -1, -1):
            m = (today.replace(day=1) - datetime.timedelta(days=31 * i)).strftime("%Y-%m")
            by_month[m] = 0.0
        for o in registry.get("sale.order").search(_bd("sale.order", [("state", "in", ["sale", "done"])])):
            so = _read_one("sale.order", o, load=False)
            d = (so.get("date_order") or "")[:7]
            if d in by_month:
                by_month[d] += so.get("amount_total") or 0
        # top products by sold quantity
        import collections
        top = collections.defaultdict(lambda: [0.0, 0.0])
        for o in registry.get("sale.order").search(_bd("sale.order", [("state", "in", ["sale", "done"])])):
            for lid in registry.get("sale.order.line").search([("order_id", "=", o)]):
                ln = _read_one("sale.order.line", lid, load=False)
                name = _read_one("product.product", ln.get("product_id"), load=False).get("name", "")
                top[name][0] += ln.get("product_uom_qty") or 0
                top[name][1] += (ln.get("price_subtotal") or 0)
        top_list = sorted(
            [{"product": n, "qty": round(v[0], 2), "amount": round(v[1], 2)} for n, v in top.items()],
            key=lambda x: x["amount"], reverse=True)[:5]
        # low stock list
        low_list = []
        for rid in registry.get("stock.reordering.rule").search([("active", "=", True)]):
            r = _read_one("stock.reordering.rule", rid, load=False)
            if not _rule_here(r):
                continue
            prod = _read_one("product.product", r.get("product_id"), load=False)
            on_hand_q = _qty_at(r.get("product_id"), r.get("location_id"))
            if on_hand_q is None:
                on_hand_q = prod["qty_available"] or 0
            if on_hand_q < (r["product_min_qty"] or 0):
                loc_name = ""
                if r.get("location_id"):
                    loc = registry.get("stock.location").read(
                        r["location_id"], load=False)
                    if loc:
                        loc_name = loc[0].get("complete_name") or loc[0].get("name") or ""
                low_list.append({"product": prod.get("name", ""), "location": loc_name,
                                 "qty": on_hand_q, "min": r["product_min_qty"]})
        # month-over-month deltas
        mk = list(by_month.keys())
        cur_m = by_month[mk[-1]] if mk else 0.0
        prev_m = by_month[mk[-2]] if len(mk) > 1 else 0.0
        def pct(a, b):
            if not b:
                return 100.0 if a else 0.0
            return round((a - b) / abs(b) * 100.0, 1)
        cf = collections.OrderedDict((m, [0.0, 0.0]) for m in mk)
        for lid in registry.get("account.move.line").search([]):
            ln = registry.get("account.move.line").read(lid, load=False)[0]
            mv = registry.get("account.move").read(ln["move_id"], load=False) if ln.get("move_id") else []
            if not mv:
                continue
            mv = mv[0]
            if mv.get("state") != "posted":
                continue
            if branch_id and mv.get("branch_id") != branch_id:
                continue
            d = (mv["date"] or "")[:7]
            if d in cf:
                cf[d][0] += ln["debit"] or 0
                cf[d][1] += ln["credit"] or 0
        recent = []
        _audit_dom = []
        if branch_id:
            _uids = registry.get("res.users").search([("branch_id", "=", branch_id)])
            _audit_dom = [("user_id", "in", _uids)]
        for aid in registry.get("audit.log").search(_audit_dom, order="id desc", limit=8):
            a = _read_one("audit.log", aid, load=False)
            recent.append({"action": a.get("action"), "model": a.get("model"),
                           "name": a.get("res_id"), "date": a.get("date")})
        cust = collections.defaultdict(float)
        for oid in registry.get("sale.order").search(_bd("sale.order", [("state", "in", ["sale", "done"])])):
            o = _read_one("sale.order", oid, load=False)
            if o.get("partner_id"):
                nm = _read_one("res.partner", o.get("partner_id"), load=False).get("name", "")
                cust[nm] += o.get("amount_total") or 0
        top_cust = sorted([{"name": n, "amount": round(v, 2)} for n, v in cust.items()],
                          key=lambda x: x["amount"], reverse=True)[:5]
        return {
            "deltas": {"sales": pct(cur_m, prev_m)},
            "cash_flow": [{"month": k, "in": round(v[0], 2), "out": round(v[1], 2)}
                          for k, v in cf.items()],
            "recent": recent,
            "top_customers": top_cust,
            "kpi": {
                "sales": round(sales, 2), "purchases": round(purchases, 2),
                "cash": cash_bal(), "receivables": acc_bal("receivable_account_id", "1200"),
                "payables": -acc_bal("payable_account_id", "2000"), "stock_value": round(stock_value, 2),
                "low_stock": low,
            },
            "counts": {
                "sale_orders": registry.get("sale.order").search_count(_bd("sale.order", [])),
                "purchase_orders": registry.get("purchase.order").search_count(_bd("purchase.order", [])),
                "pickings": registry.get("stock.picking").search_count(_bd("stock.picking", [])),
                "production": registry.get("mrp.production").search_count(_bd("mrp.production", [])),
                "pos_orders": registry.get("pos.order").search_count(_bd("pos.order", [])),
                "products": registry.get("product.product").search_count([]),
            },
            "sales_by_month": [{"month": k, "amount": round(v, 2)} for k, v in by_month.items()],
            "top_products": top_list,
            "low_stock_list": low_list,
            "donut": {"sales": round(sales, 2), "purchases": round(purchases, 2)},
        }

    @classmethod
    def analytics(cls, days=30, branch_id=None):
        """Sales analytics with current vs previous period comparison (cached 60s)."""
        days = int(days)
        now = time.time()
        key = (days, branch_id or 0)
        ent = _ANALYTICS_CACHE.get(key)
        if ent and ent[0] > now:
            return ent[1]
        result = cls._analytics_compute(days, branch_id=branch_id)
        _ANALYTICS_CACHE[key] = (now + 60, result)
        return result

    @classmethod
    def _analytics_compute(cls, days, branch_id=None):
        """Sales analytics with current vs previous period comparison."""
        days = int(days)
        today = datetime.date.today()
        start = today - datetime.timedelta(days=days - 1)
        prev_start = start - datetime.timedelta(days=days)
        cur = collections.OrderedDict()
        prev = collections.OrderedDict()
        for i in range(days):
            d = (start + datetime.timedelta(days=i)).strftime("%Y-%m-%d")
            cur[d] = 0.0
            p = (prev_start + datetime.timedelta(days=i)).strftime("%Y-%m-%d")
            prev[p] = 0.0
        so = registry.get("sale.order")
        cur_total = prev_total = 0.0
        for oid in so.search(([("state", "in", ["sale", "done"])] + ([("branch_id", "=", branch_id)] if branch_id else []))):
            o = _read_one("sale.order", oid, load=False)
            d = (o.get("date_order") or "")[:10]
            amt = o.get("amount_total") or 0
            if d in cur:
                cur[d] += amt
                cur_total += amt
            elif d in prev:
                prev[d] += amt
                prev_total += amt
        growth = 0.0
        if prev_total:
            growth = round((cur_total - prev_total) / prev_total * 100, 1)
        # top products within current range
        top = collections.defaultdict(lambda: [0.0, 0.0])
        sol = registry.get("sale.order.line")
        for oid in so.search(([("state", "in", ["sale", "done"])] + ([("branch_id", "=", branch_id)] if branch_id else []))):
            o = _read_one("sale.order", oid, load=False)
            d = (o.get("date_order") or "")[:10]
            if d not in cur:
                continue
            for lid in sol.search([("order_id", "=", oid)]):
                ln = _read_one("sale.order.line", lid, load=False)
                name = _read_one("product.product", ln.get("product_id"), load=False).get("name", "")
                top[name][0] += ln.get("product_uom_qty") or 0
                top[name][1] += ln.get("price_subtotal") or 0
        top_list = sorted(
            [{"product": n, "qty": round(v[0], 2), "amount": round(v[1], 2)} for n, v in top.items()],
            key=lambda x: x["amount"], reverse=True)[:6]
        return {
            "days": days,
            "current": [{"date": k, "amount": round(v, 2)} for k, v in cur.items()],
            "previous": [{"date": k, "amount": round(v, 2)} for k, v in prev.items()],
            "current_total": round(cur_total, 2),
            "previous_total": round(prev_total, 2),
            "growth": growth,
            "top_products": top_list,
        }

    @classmethod
    def by_branch(cls, branch_id=None):
        """Per-branch performance: finished received, sold, orders, net."""
        Branch = registry.get("res.branch")
        SO = registry.get("sale.order")
        MO = registry.get("mrp.production")
        branches = [branch_id] if (Branch and branch_id) else (Branch.search([], limit=200) if Branch else [])
        # aggregate sales
        sold = {}
        orders = {}
        for oid in SO.search([("state", "in", ["sale", "done"])]):
            o = SO.read(oid, load=False)[0]
            b = o.get("branch_id")
            sold[b] = sold.get(b, 0.0) + (o.get("amount_total") or 0)
            orders[b] = orders.get(b, 0) + 1
        # aggregate finished received
        received = {}
        for mid in MO.search([("state", "=", "done")]):
            m = MO.read(mid, load=False)[0]
            b = m.get("branch_id")
            received[b] = received.get(b, 0.0) + (m.get("quantity") or 0)
        rows = []
        for bid in branches:
            rows.append({
                "الفرع": Branch.read([bid], load=False)[0].get("name") or ("#" + str(bid)),
                "مستلم (منتج نهائي)": round(received.get(bid, 0.0), 2),
                "المبيعات": round(sold.get(bid, 0.0), 2),
                "عدد الأوامر": orders.get(bid, 0),
                "صافي (مستلم - مبيعات)": round(received.get(bid, 0.0) - sold.get(bid, 0.0), 2),
            })
        # unassigned
        if not branch_id and (None in sold or None in received):
            rows.append({
                "الفرع": "بدون فرع",
                "مستلم (منتج نهائي)": round(received.get(None, 0.0), 2),
                "المبيعات": round(sold.get(None, 0.0), 2),
                "عدد الأوامر": orders.get(None, 0),
                "صافي (مستلم - مبيعات)": round(received.get(None, 0.0) - sold.get(None, 0.0), 2),
            })
        return rows

    @classmethod
    def dashboard(cls, branch_id=None):
        """Financial KPIs snapshot."""
        def bal_account(aid):
            if not aid:
                return 0.0
            d, c = cls._balance(aid, branch_id)
            return round(d - c, 2)

        def bal(field, code):
            return bal_account(company_account_id(None, field, code))

        def cash_bal():
            aids = cash_account_ids()
            if aids:
                return round(sum(bal_account(a) for a in aids), 2)
            return bal(None, "1000")
        inc = exp = 0.0
        for aid in registry.get("account.account").search([("user_type", "=", "income")]):
            d, c = cls._balance(aid, branch_id); inc += c - d
        for aid in registry.get("account.account").search([("user_type", "=", "expense")]):
            d, c = cls._balance(aid, branch_id); exp += d - c
        return {
            "cash": cash_bal(),
            "receivables": bal("receivable_account_id", "1200"),
            "inventory": bal("stock_account_id", "1500"),
            "payables": -bal("payable_account_id", "2000"),
            "revenue": round(inc, 2),
            "expense": round(exp, 2),
            "profit": round(inc - exp, 2),
        }

    @classmethod
    def aging(cls, days=30, branch_id=None):
        """Receivables aging by due date buckets."""
        today = datetime.date.today()
        buckets = {"current": 0.0, "1-30": 0.0, "31-60": 0.0, "61-90": 0.0, "90+": 0.0}
        ar_id = company_account_id(None, "receivable_account_id", "1200")
        if not ar_id:
            return []
        ar = [ar_id]
        _cache = {}
        _bcache = {}
        for lid in registry.get("account.move.line").search(
                [("account_id", "=", ar[0])]):
            ln = registry.get("account.move.line").read(lid, load=False)[0]
            if not cls._move_posted(ln.get("move_id"), _cache):
                continue
            if branch_id:
                _mvb = _bcache.get(ln.get("move_id"))
                if _mvb is None:
                    _mvr = registry.get("account.move").read(ln.get("move_id"), load=False) if ln.get("move_id") else []
                    _mvb = _mvr[0].get("branch_id") if _mvr else None
                    _bcache[ln.get("move_id")] = _mvb
                if _mvb != branch_id:
                    continue
            if ln.get("full_reconcile_id"):
                continue
            due = ln["date_maturity"]
            if not due:
                buckets["current"] += ln["debit"] - ln["credit"]
                continue
            overdue = (today - datetime.date.fromisoformat(due)).days
            amt = ln["debit"] - ln["credit"]
            if overdue <= 0:
                buckets["current"] += amt
            elif overdue <= 30:
                buckets["1-30"] += amt
            elif overdue <= 60:
                buckets["31-60"] += amt
            elif overdue <= 90:
                buckets["61-90"] += amt
            else:
                buckets["90+"] += amt
        return [{"bucket": k, "amount": round(v, 2)} for k, v in buckets.items()]

    @classmethod
    def aging_payables(cls, days=30, branch_id=None):
        """Payables aging by due date buckets (أعمار ديون الموردين)."""
        today = datetime.date.today()
        buckets = {"current": 0.0, "1-30": 0.0, "31-60": 0.0, "61-90": 0.0, "90+": 0.0}
        ap_id = company_account_id(None, "payable_account_id", "2000")
        if not ap_id:
            return []
        _cache = {}
        _bcache = {}
        for lid in registry.get("account.move.line").search(
                [("account_id", "=", ap_id)]):
            ln = registry.get("account.move.line").read(lid, load=False)[0]
            if not cls._move_posted(ln.get("move_id"), _cache):
                continue
            if branch_id:
                _mvb = _bcache.get(ln.get("move_id"))
                if _mvb is None:
                    _mvr = registry.get("account.move").read(ln.get("move_id"), load=False) if ln.get("move_id") else []
                    _mvb = _mvr[0].get("branch_id") if _mvr else None
                    _bcache[ln.get("move_id")] = _mvb
                if _mvb != branch_id:
                    continue
            if ln.get("full_reconcile_id"):
                continue
            amt = (ln["credit"] or 0) - (ln["debit"] or 0)
            due = ln["date_maturity"]
            if not due:
                buckets["current"] += amt
                continue
            overdue = (today - datetime.date.fromisoformat(due)).days
            if overdue <= 0:
                buckets["current"] += amt
            elif overdue <= 30:
                buckets["1-30"] += amt
            elif overdue <= 60:
                buckets["31-60"] += amt
            elif overdue <= 90:
                buckets["61-90"] += amt
            else:
                buckets["90+"] += amt
        return [{"bucket": k, "amount": round(v, 2)} for k, v in buckets.items()]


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


def setup():
    if not AccountAccount.search([], limit=1):
        for code, name, utype in [
            ("1000", "النقدية", "asset"),
            ("1200", "العملاء (مدينون)", "asset"),
            ("1500", "المخزون", "asset"),
            ("2000", "الموردون (دائنون)", "liability"),
            ("2100", "الضرائب المستحقة", "liability"),
            ("3000", "حقوق الملكية", "equity"),
            ("4000", "إيرادات المبيعات", "income"),
            ("5000", "تكلفة المبيعات", "expense"),
            ("6000", "المصروفات", "expense"),
        ]:
            AccountAccount.create({"code": code, "name": name, "user_type": utype})
    if not AccountJournal.search([], limit=1):
        AccountJournal.create({"name": "فواتير العملاء", "code": "INV", "type": "sale"})
        AccountJournal.create({"name": "فواتير الموردين", "code": "BILL", "type": "purchase"})
        AccountJournal.create({"name": "النقدية", "code": "CASH", "type": "cash"})
        AccountJournal.create({"name": "البنك", "code": "BANK", "type": "bank"})
        AccountJournal.create({"name": "يومية عامة", "code": "MISC", "type": "general"})
    if not AccountTax.search([], limit=1):
        AccountTax.create({"name": "ضريبة 15%", "amount": 15.0})
        AccountTax.create({"name": "بدون ضريبة", "amount": 0.0})
    AccountMove._backfill_move_types()