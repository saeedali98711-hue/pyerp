"""Accounting module: chart of accounts, journals, invoices, payments, taxes."""
import datetime
import collections
import time
from erp.orm import BaseModel, registry
from erp import fields as f

_HOME_CACHE = {"data": None, "exp": 0}
_ANALYTICS_CACHE = {}

manifest = {
    "name": "الحسابات",
    "depends": ["base", "product"],
}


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
    _order = "code"


class AccountTax(BaseModel):
    _name = "account.tax"
    _description = "الضريبة"
    name = f.Char(string="الاسم", required=True)
    amount = f.Float(string="النسبة (%)", default=0.0)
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
    date = f.Date(string="التاريخ")
    ref = f.Char(string="المرجع")
    state = f.Selection(
        [("draft", "مسودة"), ("posted", "مُرحّل")],
        string="الحالة", default="draft")
    amount_total = f.Float(string="الإجمالي", default=0.0)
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

    @classmethod
    def create(cls, vals):
        vals = dict(vals)
        if not vals.get("journal_id"):
            vals["journal_id"] = cls._ensure_journal()
        if not vals.get("name"):
            vals["name"] = cls._next_ref("INV/")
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
    def action_zatca(cls, oid):
        import base64
        r = cls.read(oid, load=False)[0]
        payload = "1|{}|{}|{}|0".format(r.get("name") or "", r.get("date") or "",
                                         r.get("amount_total") or 0)
        super().write(oid, {"zatca_qr": base64.b64encode(payload.encode("utf-8")).decode("ascii")})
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
        rev_id = cls.create({
            "name": cls._next_ref("REV/"),
            "journal_id": orig["journal_id"],
            "partner_id": orig["partner_id"],
            "company_id": orig.get("company_id"),
            "date": datetime.date.today().isoformat(),
            "ref": orig.get("name"),
            "state": "posted",
            "amount_total": -(orig.get("amount_total") or 0),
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
    _order = "id desc"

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
        journal = None
        jtype = "cash"
        if pay.get("journal_id"):
            j = registry.get("account.journal").read(pay["journal_id"], load=False)
            if j:
                journal = pay["journal_id"]
                jtype = j[0].get("type") or "cash"
        cash_code = "1010" if jtype == "bank" else "1000"
        cash = Acc.search([("code", "=", cash_code)], limit=1) \
            or Acc.search([("code", "=", "1000")], limit=1)
        inbound = pay.get("payment_type") == "inbound"
        partner_code = "1200" if inbound else "2000"
        partner_acc = Acc.search([("code", "=", partner_code)], limit=1)
        if not cash or not partner_acc:
            raise ValueError("حسابات النقدية أو الشريك غير موجودة في شجرة الحسابات")
        mv = Move.create({
            "name": Move._next_ref("PAYIN/" if inbound else "PAYOUT/"),
            "journal_id": journal or Move._ensure_journal(),
            "partner_id": pay["partner_id"],
            "date": pay.get("date") or datetime.date.today().isoformat(),
            "ref": pay.get("name"),
            "state": "posted",
            "amount_total": amount,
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


class AccountFiscalPosition(BaseModel):
    _name = "account.fiscal.position"
    _description = "الوضع الضريبي"
    name = f.Char(string="الاسم", required=True)
    active = f.Boolean(string="نشط", default=True)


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
        cash = registry.get("account.account").search([("code", "=", "1000")], limit=1)
        if cash and ln["amount"]:
            mv = registry.get("account.move").create({
                "name": f"REC/{registry.get('account.bank.statement').search_count([])+1:04d}",
                "journal_id": st["journal_id"], "partner_id": ln["partner_id"],
                "date": ln["date"] or datetime.date.today().isoformat(),
                "ref": st["name"], "state": "posted",
                "amount_total": abs(ln["amount"]),
            })
            if ln["amount"] > 0:
                registry.get("account.move.line").create({"move_id": mv, "account_id": cash[0],
                    "name": ln["name"], "debit": ln["amount"]})
                rev = registry.get("account.account").search([("code", "=", "4000")], limit=1)
                if rev:
                    registry.get("account.move.line").create({"move_id": mv, "account_id": rev[0],
                        "name": ln["name"], "credit": ln["amount"]})
            else:
                registry.get("account.move.line").create({"move_id": mv, "account_id": cash[0],
                    "name": ln["name"], "credit": -ln["amount"]})
                exp = registry.get("account.account").search([("code", "=", "6000")], limit=1)
                if exp:
                    registry.get("account.move.line").create({"move_id": mv, "account_id": exp[0],
                        "name": ln["name"], "debit": -ln["amount"]})
        return True

    @classmethod
    def action_done(cls, oid):
        cls.write(oid, {"state": "done"})
        return True


class AccountBankStatementLine(BaseModel):
    _name = "account.bank.statement.line"
    _description = "بند كشف بنكي"
    statement_id = f.Many2one("account.bank.statement", string="الكشف", required=True)
    partner_id = f.Many2one("res.partner", string="الشريك")
    name = f.Char(string="البيان")
    date = f.Date(string="التاريخ")
    amount = f.Float(string="المبلغ", default=0.0)
    reconciled = f.Boolean(string="تمت التسوية", default=False)
    _order = "id"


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
    def _balance(cls, account_id):
        deb = cred = 0.0
        cache = {}
        for lid in registry.get("account.move.line").search([("account_id", "=", account_id)]):
            ln = registry.get("account.move.line").read(lid, load=False)[0]
            if not cls._move_posted(ln.get("move_id"), cache):
                continue
            deb += ln["debit"] or 0
            cred += ln["credit"] or 0
        return deb, cred

    @classmethod
    def trial_balance(cls):
        out = []
        for aid in registry.get("account.account").search([], order="code"):
            acc = registry.get("account.account").read(aid, load=False)[0]
            deb, cred = cls._balance(aid)
            if deb == 0 and cred == 0:
                continue
            out.append({"code": acc["code"], "account": acc["name"],
                        "debit": round(deb, 2), "credit": round(cred, 2),
                        "balance": round(deb - cred, 2)})
        return out

    @classmethod
    def profit_loss(cls):
        out = []
        inc = exp = 0.0
        for aid in registry.get("account.account").search(
                [("user_type", "in", ["income", "expense"])], order="code"):
            acc = registry.get("account.account").read(aid, load=False)[0]
            deb, cred = cls._balance(aid)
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
    def balance_sheet(cls):
        out = []
        assets = liab = equity = 0.0
        for aid in registry.get("account.account").search([], order="code"):
            acc = registry.get("account.account").read(aid, load=False)[0]
            deb, cred = cls._balance(aid)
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
    def general_ledger(cls, account_id=None):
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
    def cash_flow(cls):
        """Cash flow: net movement of cash/bank accounts."""
        out = []
        total = 0.0
        for aid in registry.get("account.account").search(
                [("code", "in", ["1000", "1010", "1020"])]):
            acc = registry.get("account.account").read(aid, load=False)[0]
            deb, cred = cls._balance(aid)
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
    def home(cls):
        """Cross-module KPIs for the home dashboard (cached 60s)."""
        now = time.time()
        if _HOME_CACHE["data"] is not None and _HOME_CACHE["exp"] > now:
            return _HOME_CACHE["data"]
        result = cls._home_compute()
        _HOME_CACHE["data"] = result
        _HOME_CACHE["exp"] = now + 60
        return result

    @classmethod
    def _home_compute(cls):
        def acc_bal(code):
            a = registry.get("account.account").search([("code", "=", code)], limit=1)
            if not a:
                return 0.0
            d, c = cls._balance(a[0])
            return round(d - c, 2)
        sales = sum(
            (registry.get("sale.order").read(o, load=False)[0]["amount_total"] or 0)
            for o in registry.get("sale.order").search([("state", "in", ["sale", "done"])]))
        purchases = sum(
            (registry.get("purchase.order").read(o, load=False)[0]["amount_total"] or 0)
            for o in registry.get("purchase.order").search([("state", "in", ["purchase", "done"])]))
        stock_value = sum(
            (registry.get("product.product").read(p, load=False)[0]["stock_value"] or 0)
            for p in registry.get("product.product").search([]))
        low = 0
        for rid in registry.get("stock.reordering.rule").search([("active", "=", True)]):
            r = registry.get("stock.reordering.rule").read(rid, load=False)[0]
            prod = registry.get("product.product").read(r["product_id"], load=False)[0]
            if (prod["qty_available"] or 0) < (r["product_min_qty"] or 0):
                low += 1
        import collections
        by_month = collections.OrderedDict()
        today = datetime.date.today()
        for i in range(5, -1, -1):
            m = (today.replace(day=1) - datetime.timedelta(days=31 * i)).strftime("%Y-%m")
            by_month[m] = 0.0
        for o in registry.get("sale.order").search([("state", "in", ["sale", "done"])]):
            so = registry.get("sale.order").read(o, load=False)[0]
            d = (so["date_order"] or "")[:7]
            if d in by_month:
                by_month[d] += so["amount_total"] or 0
        # top products by sold quantity
        import collections
        top = collections.defaultdict(lambda: [0.0, 0.0])
        for o in registry.get("sale.order").search([("state", "in", ["sale", "done"])]):
            for lid in registry.get("sale.order.line").search([("order_id", "=", o)]):
                ln = registry.get("sale.order.line").read(lid, load=False)[0]
                name = registry.get("product.product").read(ln["product_id"], load=False)[0]["name"]
                top[name][0] += ln["product_uom_qty"] or 0
                top[name][1] += (ln["price_subtotal"] or 0)
        top_list = sorted(
            [{"product": n, "qty": round(v[0], 2), "amount": round(v[1], 2)} for n, v in top.items()],
            key=lambda x: x["amount"], reverse=True)[:5]
        # low stock list
        low_list = []
        for rid in registry.get("stock.reordering.rule").search([("active", "=", True)]):
            r = registry.get("stock.reordering.rule").read(rid, load=False)[0]
            prod = registry.get("product.product").read(r["product_id"], load=False)[0]
            if (prod["qty_available"] or 0) < (r["product_min_qty"] or 0):
                low_list.append({"product": prod["name"],
                                 "qty": prod["qty_available"], "min": r["product_min_qty"]})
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
            d = (mv["date"] or "")[:7]
            if d in cf:
                cf[d][0] += ln["debit"] or 0
                cf[d][1] += ln["credit"] or 0
        recent = []
        for aid in registry.get("audit.log").search([], order="id desc", limit=8):
            a = registry.get("audit.log").read(aid, load=False)[0]
            recent.append({"action": a.get("action"), "model": a.get("model"),
                           "name": a.get("res_id"), "date": a.get("date")})
        cust = collections.defaultdict(float)
        for oid in registry.get("sale.order").search([("state", "in", ["sale", "done"])]):
            o = registry.get("sale.order").read(oid, load=False)[0]
            if o["partner_id"]:
                nm = registry.get("res.partner").read(o["partner_id"], load=False)[0]["name"]
                cust[nm] += o["amount_total"] or 0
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
                "cash": acc_bal("1000"), "receivables": acc_bal("1200"),
                "payables": -acc_bal("2000"), "stock_value": round(stock_value, 2),
                "low_stock": low,
            },
            "counts": {
                "sale_orders": registry.get("sale.order").search_count([]),
                "purchase_orders": registry.get("purchase.order").search_count([]),
                "pickings": registry.get("stock.picking").search_count([]),
                "production": registry.get("mrp.production").search_count([]),
                "pos_orders": registry.get("pos.order").search_count([]),
                "products": registry.get("product.product").search_count([]),
            },
            "sales_by_month": [{"month": k, "amount": round(v, 2)} for k, v in by_month.items()],
            "top_products": top_list,
            "low_stock_list": low_list,
            "donut": {"sales": round(sales, 2), "purchases": round(purchases, 2)},
        }

    @classmethod
    def analytics(cls, days=30):
        """Sales analytics with current vs previous period comparison (cached 60s)."""
        days = int(days)
        now = time.time()
        key = days
        ent = _ANALYTICS_CACHE.get(key)
        if ent and ent[0] > now:
            return ent[1]
        result = cls._analytics_compute(days)
        _ANALYTICS_CACHE[key] = (now + 60, result)
        return result

    @classmethod
    def _analytics_compute(cls, days):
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
        for oid in so.search([("state", "in", ["sale", "done"])]):
            o = so.read(oid, load=False)[0]
            d = (o["date_order"] or "")[:10]
            amt = o["amount_total"] or 0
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
        for oid in so.search([("state", "in", ["sale", "done"])]):
            o = so.read(oid, load=False)[0]
            d = (o["date_order"] or "")[:10]
            if d not in cur:
                continue
            for lid in sol.search([("order_id", "=", oid)]):
                ln = sol.read(lid, load=False)[0]
                name = registry.get("product.product").read(ln["product_id"], load=False)[0]["name"]
                top[name][0] += ln["product_uom_qty"] or 0
                top[name][1] += ln["price_subtotal"] or 0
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
    def by_branch(cls):
        """Per-branch performance: finished received, sold, orders, net."""
        Branch = registry.get("res.branch")
        SO = registry.get("sale.order")
        MO = registry.get("mrp.production")
        branches = Branch.search([], limit=200) if Branch else []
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
        if None in sold or None in received:
            rows.append({
                "الفرع": "بدون فرع",
                "مستلم (منتج نهائي)": round(received.get(None, 0.0), 2),
                "المبيعات": round(sold.get(None, 0.0), 2),
                "عدد الأوامر": orders.get(None, 0),
                "صافي (مستلم - مبيعات)": round(received.get(None, 0.0) - sold.get(None, 0.0), 2),
            })
        return rows

    @classmethod
    def dashboard(cls):
        """Financial KPIs snapshot."""
        def bal(code):
            a = registry.get("account.account").search([("code", "=", code)], limit=1)
            if not a:
                return 0.0
            d, c = cls._balance(a[0])
            return round(d - c, 2)
        inc = exp = 0.0
        for aid in registry.get("account.account").search([("user_type", "=", "income")]):
            d, c = cls._balance(aid); inc += c - d
        for aid in registry.get("account.account").search([("user_type", "=", "expense")]):
            d, c = cls._balance(aid); exp += d - c
        return {
            "cash": bal("1000"),
            "receivables": bal("1200"),
            "inventory": bal("1500"),
            "payables": -bal("2000"),
            "revenue": round(inc, 2),
            "expense": round(exp, 2),
            "profit": round(inc - exp, 2),
        }

    @classmethod
    def aging(cls, days=30):
        """Receivables aging by due date buckets."""
        today = datetime.date.today()
        buckets = {"current": 0.0, "1-30": 0.0, "31-60": 0.0, "61-90": 0.0, "90+": 0.0}
        ar = registry.get("account.account").search([("code", "=", "1200")], limit=1)
        if not ar:
            return []
        _cache = {}
        for lid in registry.get("account.move.line").search(
                [("account_id", "=", ar[0])]):
            ln = registry.get("account.move.line").read(lid, load=False)[0]
            if not cls._move_posted(ln.get("move_id"), _cache):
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