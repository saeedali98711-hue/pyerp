"""Production Costing module (تكاليف الإنتاج).

Actual costing per production order: raw materials (AVCO) + labor from
timesheets across work centers + overhead, plus planned vs actual variance
and an accounting entry on posting. Depends on the Production module (mrp).
"""
import datetime
from erp.orm import BaseModel, registry
from erp import fields as f

manifest = {
    "name": "تكاليف الإنتاج",
    "depends": ["mrp", "account", "hr"],
}

DEFAULT_OVERHEAD_RATE = 0.20  # 20% of labor as indirect cost


def overhead_rate():
    """Configurable overhead rate (config parameter, else default)."""
    try:
        P = registry.get("ir.config_parameter")
        if P is not None:
            rows = P.search([("key", "=", "mrp.overhead_rate")])
            if rows:
                rec = P.read(rows[0], load=False)[0]
                return float(rec.get("value") or DEFAULT_OVERHEAD_RATE)
    except Exception:
        pass
    return DEFAULT_OVERHEAD_RATE


class CostAnalysis(BaseModel):
    """Aggregated (actual) cost analysis report per production order."""
    _name = "cost.analysis"
    _description = "تحليل التكلفة"
    name = f.Char(string="العنوان")

    @classmethod
    def _material_cost(cls, mo):
        mat = 0.0
        for lid in registry.get("mrp.production.line").search([("production_id", "=", mo["id"])]):
            ln = registry.get("mrp.production.line").read(lid, load=False)[0]
            prod = registry.get("product.product").read(ln["product_id"], load=False)[0]
            cost = prod["avg_cost"] or prod["standard_price"] or 0.0
            mat += (ln["quantity"] or 0) * cost
        return mat

    @classmethod
    def _labor_cost(cls, mo):
        """Actual labor from timesheets; fallback to workcenter estimate."""
        labor = 0.0
        ts = registry.get("mrp.timesheet").search([("production_id", "=", mo["id"])])
        if ts:
            for t in ts:
                rec = registry.get("mrp.timesheet").read(t, load=False)[0]
                rate = 0.0
                if rec["workcenter_id"]:
                    wc = registry.get("mrp.workcenter").read(rec["workcenter_id"], load=False)[0]
                    rate = (wc["labor_cost_per_hour"] or 0) + (wc["machine_cost_per_hour"] or 0)
                labor += (rec["hours"] or 0) * rate
            return labor
        # fallback: estimate per work order's workcenter
        for wo in registry.get("mrp.workorder").search([("production_id", "=", mo["id"])]):
            rec = registry.get("mrp.workorder").read(wo, load=False)[0]
            if rec["workcenter_id"]:
                per = registry.get("mrp.workcenter").cost_per_unit(rec["workcenter_id"])
                labor += (rec["duration"] or 0) / 60.0 * per
        return labor

    @classmethod
    def _operation_cost(cls, mo):
        """Operation cost = sum(work order duration x work center hourly cost)."""
        total = 0.0
        for wo in registry.get("mrp.workorder").search([("production_id", "=", mo["id"])]):
            rec = registry.get("mrp.workorder").read(wo, load=False)[0]
            if rec["workcenter_id"]:
                per = registry.get("mrp.workcenter").cost_per_unit(rec["workcenter_id"])
                total += (rec["duration"] or 0) / 60.0 * per
        return total

    @classmethod
    def _order_costs(cls, mo):
        """Return (material, labor, overhead, total) using actual costs."""
        mat = cls._material_cost(mo)
        labor = cls._labor_cost(mo)
        overhead = labor * overhead_rate()
        return round(mat, 2), round(labor, 2), round(overhead, 2), round(mat + labor + overhead, 2)

    @classmethod
    def by_order(cls, production_id=None):
        domain = []
        if production_id:
            domain = [("id", "=", production_id)]
        out = []
        for mid in registry.get("mrp.production").search(domain):
            mo = registry.get("mrp.production").read(mid, load=False)[0]
            mat, labor, overhead, total = cls._order_costs(mo)
            ops = round(cls._operation_cost(mo), 2)
            qty = mo["quantity"] or 1
            prod = registry.get("product.product").read(mo["product_id"], load=False)[0]
            planned = round((prod["standard_price"] or 0) * qty, 2)
            variance = round(total - planned, 2)
            out.append({
                "order": mo["name"],
                "product": prod["name"],
                "quantity": mo["quantity"],
                "material": mat,
                "labor": labor,
                "operations": ops,
                "overhead": overhead,
                "overhead_rate": round(overhead_rate() * 100, 1),
                "total": total,
                "planned": planned,
                "variance": variance,
                "unit_cost": round(total / qty, 2),
                "state": mo["state"],
            })
        return out

    @classmethod
    def price_bom(cls, bom_id):
        """Auto-price a BOM: materials (avg cost) + workcenter cycle cost."""
        bom = registry.get("mrp.bom").read(bom_id, load=False)[0]
        total = 0.0
        for lid in registry.get("mrp.bom.line").search([("bom_id", "=", bom_id)]):
            ln = registry.get("mrp.bom.line").read(lid, load=False)[0]
            prod = registry.get("product.product").read(ln["product_id"], load=False)[0]
            cost = prod["avg_cost"] or prod["standard_price"] or 0.0
            total += (ln["quantity"] or 0) * cost
        if bom["workcenter_id"] and bom["cycle_time"]:
            per = registry.get("mrp.workcenter").cost_per_unit(bom["workcenter_id"])
            total += (bom["cycle_time"] / 60.0) * per * (bom["quantity"] or 1)
        registry.get("mrp.bom").write(bom_id, {"total_cost": round(total, 2)})
        return round(total, 2)

    @classmethod
    def post_entry(cls, production_id):
        """Create an accounting entry capitalizing the production cost to stock."""
        mo = registry.get("mrp.production").read(production_id, load=False)[0]
        if mo.get("state") != "done":
            raise ValueError("ترحيل تكلفة الإنتاج متاح فقط لأوامر الإنتاج المكتملة.")
        existing = registry.get("account.move").search(
            [("ref", "=", mo["name"]), ("move_type", "=", "entry")], limit=1)
        if existing:
            raise ValueError("تم ترحيل تكلفة هذا الأمر من قبل — الترحيل المكرر ممنوع.")
        mat, labor, overhead, total = cls._order_costs(mo)
        if total <= 0:
            raise ValueError("لا توجد تكلفة لترحيلها")
        journal = registry.get("account.journal").search([("type", "=", "general")], limit=1)
        from modules.account import company_account_id as _cac
        _company = mo.get("company_id") if isinstance(mo, dict) else None
        inv = _cac(_company, "stock_account_id", "1500")
        wip = _cac(_company, "production_account_id", "5000")
        if not inv:
            inv_list = registry.get("account.account").search([("code", "=", "1500")], limit=1)
            inv = inv_list[0] if inv_list else None
        if not wip:
            wip_list = registry.get("account.account").search([("code", "=", "5000")], limit=1)
            wip = wip_list[0] if wip_list else None
        if not inv or not wip:
            raise ValueError("حسابات المخزون أو تكلفة الإنتاج غير موجودة في شجرة الحسابات")
        mv = registry.get("account.move").create({
            "name": registry.get("account.move")._next_ref("MFG/"),
            "journal_id": journal[0] if journal else None,
            "branch_id": mo.get("branch_id"),
            "date": datetime.date.today().isoformat(),
            "ref": mo["name"], "state": "posted", "move_type": "entry",
        })
        registry.get("account.move.line").create({"move_id": mv, "account_id": inv,
            "name": "مخزون تام", "debit": round(total, 2)})
        registry.get("account.move.line").create({"move_id": mv, "account_id": wip,
            "name": "تكلفة إنتاج", "credit": round(total, 2)})
        qty = mo.get("quantity") or 0.0
        if qty and mo.get("product_id"):
            unit = total / qty
            prod = registry.get("product.product").read(
                mo["product_id"], load=False)[0]
            on_hand = prod.get("qty_available") or 0.0
            old_avg = prod.get("avg_cost") or prod.get("standard_price") or 0.0
            rest = on_hand - qty
            blended = ((rest * old_avg) + total) / on_hand if on_hand > 0 else unit
            registry.get("product.product").write(mo["product_id"], {
                "avg_cost": round(blended, 4),
                "standard_price": round(blended, 4),
            })
        if mo.get("partner_id"):
            registry.get("res.partner").update_stats(mo["partner_id"])
        return mv

    @classmethod
    def detailed(cls, production_id):
        """Odoo-like cost breakdown for one production order."""
        mo = registry.get("mrp.production").read(production_id, load=False)[0]
        mat, labor, overhead, total = cls._order_costs(mo)
        qty = mo["quantity"] or 1
        rows = []
        for lid in registry.get("mrp.production.line").search([("production_id", "=", production_id)]):
            ln = registry.get("mrp.production.line").read(lid, load=False)[0]
            prod = registry.get("product.product").read(ln["product_id"], load=False)[0]
            cost = prod["avg_cost"] or prod["standard_price"] or 0.0
            rows.append({
                "type": "component",
                "name": prod["name"],
                "qty": ln["quantity"],
                "unit_cost": round(cost, 2),
                "amount": round((ln["quantity"] or 0) * cost, 2),
            })
        rows.append({"type": "labor", "name": "العمالة الفعلية", "qty": "",
                     "unit_cost": "", "amount": labor})
        rows.append({"type": "overhead", "name": "التكاليف غير المباشرة",
                     "qty": round(overhead_rate() * 100, 1),
                     "unit_cost": "%", "amount": overhead})
        return {
            "order": mo["name"],
            "product": registry.get("product.product").read(mo["product_id"], load=False)[0]["name"],
            "quantity": qty,
            "material": mat,
            "labor": labor,
            "overhead": overhead,
            "total": total,
            "unit_cost": round(total / qty, 2) if qty else 0.0,
            "rows": rows,
        }
