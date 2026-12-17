"""Inventory module: warehouses, locations, lots/expiry, stock moves,
picking (receipts/deliveries), physical inventory (stock count), quants."""
import datetime
from erp.orm import BaseModel, registry
from erp import fields as f

manifest = {
    "name": "المخزون",
    "depends": ["product"],
}


class StockWarehouse(BaseModel):
    _name = "stock.warehouse"
    _description = "المستودع"
    name = f.Char(string="الاسم", required=True)
    code = f.Char(string="الاسم المختصر", required=True)
    company_id = f.Many2one("res.company", string="الشركة")
    branch_id = f.Many2one("res.branch", string="الفرع")
    active = f.Boolean(string="نشط", default=True)
    _order = "name"


class StockLocation(BaseModel):
    _name = "stock.location"
    _description = "الموقع"
    name = f.Char(string="الاسم", required=True)
    complete_name = f.Char(string="الاسم الكامل")
    usage = f.Selection(
        [("internal", "موقع داخلي"), ("customer", "موقع العميل"),
         ("supplier", "موقع المورد"), ("inventory", "عجز/فقد المخزون"),
         ("production", "الإنتاج"), ("transit", "عبور")],
        string="نوع الموقع", default="internal")
    warehouse_id = f.Many2one("stock.warehouse", string="المستودع")
    active = f.Boolean(string="نشط", default=True)
    _order = "complete_name"


class StockLot(BaseModel):
    """Lots / Serial numbers with shelf-life (expiry) tracking."""
    _name = "stock.lot"
    _description = "الدفعة/التشغيلة"
    name = f.Char(string="رقم الدفعة/التشغيلة", required=True)
    ref = f.Char(string="المرجع الداخلي")
    barcode = f.Char(string="باركود الدفعة")
    product_id = f.Many2one("product.product", string="المنتج", required=True)
    company_id = f.Many2one("res.company", string="الشركة")
    expiration_date = f.Date(string="تاريخ الانتهاء")
    production_date = f.Date(string="تاريخ الإنتاج")
    use_date = f.Date(string="يُستهلك قبل")
    removal_date = f.Date(string="تاريخ الإزالة")
    qty = f.Float(string="الكمية", default=0.0)
    _order = "expiration_date"

    @classmethod
    def is_expired(cls, lot_id):
        rec = cls.read(lot_id, load=False)[0]
        if not rec["expiration_date"]:
            return False
        return rec["expiration_date"] < datetime.date.today().isoformat()

    @classmethod
    def _make_barcode(cls, lot_id):
        rec = cls.read(lot_id, load=False)[0]
        code = "{:04d}-{:06d}".format(rec.get("product_id") or 0, lot_id)
        base, n = code, 1
        while cls.search([("barcode", "=", code)]):
            n += 1
            code = "{}-{}".format(base, n)
        return code

    @classmethod
    def create(cls, vals):
        lot_id = super().create(vals)
        rec_id = lot_id[0] if isinstance(lot_id, (list, tuple)) else lot_id
        if rec_id and not vals.get("barcode"):
            cls.write(rec_id, {"barcode": cls._make_barcode(rec_id)})
        return lot_id

    @classmethod
    def action_generate_barcode(cls, oid):
        rec = cls.read(oid, load=False)[0]
        if rec.get("barcode"):
            return rec["barcode"]
        code = cls._make_barcode(oid)
        cls.write(oid, {"barcode": code})
        return code

    @classmethod
    def traceability(cls, lot_id):
        """Odoo-style lot traceability: on-hand by location, every move of
        this lot, the production that produced it (with its components),
        and the productions that consumed it."""
        def _one(model_name, rid):
            if not rid:
                return {}
            recs = registry.get(model_name).read(rid, load=False)
            return recs[0] if recs else {}

        _lot_recs = cls.read(lot_id, load=False)
        if not _lot_recs:
            return {"lot": {"id": lot_id, "name": "", "barcode": "", "product_id": None,
                            "product": "", "product_barcode": "", "expiration_date": "",
                            "production_date": "", "on_hand": 0},
                    "quants": [], "moves": [], "produced_by": [], "consumed_in": []}
        lot = _lot_recs[0]
        prod = _one("product.product", lot.get("product_id"))
        Loc = registry.get("stock.location")
        Quant = registry.get("stock.quant")
        internal = _internal_location_ids()
        quants, on_hand = [], 0.0
        for qid in Quant.search([("product_lot_id", "=", lot_id)]):
            qr = Quant.read(qid, load=False)[0]
            loc = _one("stock.location", qr.get("location_id"))
            qty = qr["quantity"] or 0.0
            quants.append({"location": loc.get("complete_name") or loc.get("name") or "",
                           "qty": qty, "reserved": qr.get("reserved") or 0.0})
            if qr["location_id"] in internal:
                on_hand += qty
        moves = []
        for mid in registry.get("stock.move").search([("product_lot_id", "=", lot_id)]):
            mv = registry.get("stock.move").read(mid, load=False)[0]
            pk = _one("stock.picking", mv.get("picking_id"))
            partner = _one("res.partner", pk.get("partner_id")).get("name") or ""
            def _loc_name(lid):
                if not lid:
                    return ""
                r = _one("stock.location", lid)
                return r.get("complete_name") or r.get("name") or ""
            moves.append({
                "picking": pk.get("name") or "", "picking_type": pk.get("picking_type") or "",
                "date": pk.get("scheduled_date") or "", "origin": pk.get("origin") or "",
                "partner": partner, "state": mv.get("state") or "",
                "from_location": _loc_name(mv.get("location_id")),
                "to_location": _loc_name(mv.get("location_dest_id")),
                "qty": mv["product_uom_qty"] or 0.0,
            })
        produced_by = []
        consumed_by = []
        try:
            MO = registry.get("mrp.production")
            Line = registry.get("mrp.production.line")
            for moid in MO.search([("lot_id", "=", lot_id)]):
                mo = _one("mrp.production", moid)
                comps = []
                for lid in Line.search([("production_id", "=", moid)]):
                    ln = Line.read(lid, load=False)[0]
                    cp = _one("product.product", ln.get("product_id"))
                    comps.append({"product": cp.get("name") or "", "qty": ln["quantity"] or 0.0,
                                  "lot_id": ln.get("lot_id")})
                produced_by.append({"mo": mo.get("name") or "", "state": mo.get("state") or "",
                                    "date": mo.get("date_done") or mo.get("date_start") or "",
                                    "qty": mo.get("quantity") or 0.0, "components": comps})
            for lid in Line.search([("lot_id", "=", lot_id)]):
                ln = Line.read(lid, load=False)[0]
                mo = _one("mrp.production", ln.get("production_id"))
                consumed_by.append({"mo": mo.get("name") or "", "state": mo.get("state") or "",
                                    "product": prod.get("name") or "",
                                    "finished": (_one("product.product", mo.get("product_id")).get("name") or ""),
                                    "qty": ln["quantity"] or 0.0})
        except Exception:
            pass
        return {
            "lot": {"id": lot["id"], "name": lot.get("name") or "",
                    "barcode": lot.get("barcode") or "",
                    "product_id": lot["product_id"], "product": prod.get("name") or "",
                    "product_barcode": prod.get("barcode") or "",
                    "expiration_date": lot.get("expiration_date") or "",
                    "production_date": lot.get("production_date") or "",
                    "on_hand": round(on_hand, 3)},
            "quants": quants, "moves": moves,
            "produced_by": produced_by, "consumed_in": consumed_by,
        }


class StockQuant(BaseModel):
    _name = "stock.quant"
    _description = "كمية المخزون"
    product_id = f.Many2one("product.product", string="المنتج", required=True)
    product_lot_id = f.Many2one("stock.lot", string="الدفعة/التشغيلة")
    location_id = f.Many2one("stock.location", string="الموقع", required=True)
    quantity = f.Float(string="الكمية المتاحة", default=0.0)
    reserved = f.Float(string="المحجوز", default=0.0)
    in_date = f.DateTime(string="تاريخ الدخول")
    _order = "product_id"


class StockMove(BaseModel):
    _name = "stock.move"
    _description = "حركة المخزون"
    name = f.Char(string="البيان")
    product_id = f.Many2one("product.product", string="المنتج", required=True)
    product_uom_qty = f.Float(string="الكمية", default=0.0)
    quantity_done = f.Float(string="الكمية المنفذة", compute="_compute_quantity_done")
    price_unit = f.Float(string="سعر الوحدة", default=0.0)
    product_lot_id = f.Many2one("stock.lot", string="الدفعة/التشغيلة")
    uom_id = f.Many2one("product.uom", string="الوحدة")
    production_date = f.Date(string="تاريخ الإنتاج")
    expiration_date = f.Date(string="تاريخ الانتهاء")
    location_id = f.Many2one("stock.location", string="من", required=True)
    location_dest_id = f.Many2one("stock.location", string="إلى", required=True)

    @classmethod
    def create(cls, vals):
        vals = dict(vals)
        if vals.get("picking_id") and (not vals.get("location_id") or not vals.get("location_dest_id")):
            P = registry.get("stock.picking")
            pk = P.read(vals["picking_id"], load=False)
            if pk:
                pk = pk[0]
                if not vals.get("location_id"):
                    vals["location_id"] = pk.get("location_id")
                if not vals.get("location_dest_id"):
                    vals["location_dest_id"] = pk.get("location_dest_id")
        if vals.get("product_lot_id") and (not vals.get("expiration_date") or not vals.get("production_date")):
            L = registry.get("stock.lot")
            lr = L.read(vals["product_lot_id"], load=False)
            if lr:
                if not vals.get("expiration_date"):
                    vals["expiration_date"] = lr[0].get("expiration_date")
                if not vals.get("production_date"):
                    vals["production_date"] = lr[0].get("production_date")
        if vals.get("picking_id") and not vals.get("product_lot_id"):
            P = registry.get("stock.picking")
            pk = P.read(vals["picking_id"], load=False)
            if pk and pk[0].get("picking_type") in ("incoming", "production"):
                L = registry.get("stock.lot")
                lname = "{}-{}".format(pk[0].get("name") or "LOT",
                                       vals.get("product_id"))
                found = L.search([("name", "=", lname)], limit=1)
                if found:
                    vals["product_lot_id"] = found[0]
                else:
                    today = datetime.date.today()
                    vals["product_lot_id"] = L.create({
                        "name": lname, "product_id": vals.get("product_id"),
                        "production_date": today.isoformat(),
                        "expiration_date": today.replace(year=today.year + 1).isoformat(),
                    })
        if vals.get("product_lot_id") and (not vals.get("expiration_date") or not vals.get("production_date")):
            L = registry.get("stock.lot")
            lr = L.read(vals["product_lot_id"], load=False)
            if lr:
                if not vals.get("expiration_date"):
                    vals["expiration_date"] = lr[0].get("expiration_date")
                if not vals.get("production_date"):
                    vals["production_date"] = lr[0].get("production_date")
        return super().create(vals)

    @classmethod
    def _compute_quantity_done(cls, rec):
        return (rec.get("product_uom_qty") or 0.0) if rec.get("state") == "done" else 0.0

    @classmethod
    def availability(cls, product_id, lot_id=None, location_id=None):
        """On-hand quantity for a product (optionally filtered by lot/location)."""
        if not product_id:
            return 0.0
        domain = [("product_id", "=", product_id)]
        if lot_id:
            domain.append(("product_lot_id", "=", lot_id))
        if location_id:
            domain.append(("location_id", "=", location_id))
        total = 0.0
        for qid in registry.get("stock.quant").search(domain):
            q = registry.get("stock.quant").read(qid, load=False)[0]
            total += (q["quantity"] or 0) - (q["reserved"] or 0)
        return round(total, 3)

    picking_id = f.Many2one("stock.picking", string="إذن النقل")
    state = f.Selection(
        [("draft", "مسودة"), ("confirmed", "انتظار"),
         ("done", "مكتمل"), ("cancel", "ملغى")],
        string="الحالة", default="draft")
    _order = "id desc"


class StockPicking(BaseModel):
    _name = "stock.picking"
    _description = "إذن النقل"
    name = f.Char(string="المرجع", readonly=True)
    partner_id = f.Many2one("res.partner", string="جهة الاتصال")
    picking_type = f.Selection(
        [("incoming", "استلام"), ("outgoing", "شحن"),
         ("internal", "نقل داخلي"), ("production", "صرف للإنتاج")],
        string="نوع العملية", default="internal")
    origin = f.Char(string="المستند المصدر")
    branch_id = f.Many2one("res.branch", string="الفرع")
    user_id = f.Many2one("res.users", string="المسؤول")
    location_id = f.Many2one("stock.location", string="موقع المصدر")
    location_dest_id = f.Many2one("stock.location", string="موقع الوجهة")
    scheduled_date = f.Date(string="التاريخ المجدول")
    state = f.Selection(
        [("draft", "مسودة"), ("waiting", "انتظار"),
         ("ready", "جاهز"), ("done", "مكتمل"), ("cancel", "ملغى")],
        string="الحالة", default="draft")
    move_ids = f.One2many("stock.move", "picking_id", string="العمليات")
    return_reason = f.Text(string="سبب الارتجاع إلى الشركة")
    return_of_picking = f.Many2one("stock.picking", string="المرجع (إذن الاستلام الأصلي)")
    _order = "id desc"

    @classmethod
    def _next_name(cls, prefix="WH"):
        return cls._next_ref(prefix + "/")

    @classmethod
    def create(cls, vals):
        ptype = vals.get("picking_type", "internal")
        prefix = {"incoming": "IN", "outgoing": "OUT",
                  "production": "ISS"}.get(ptype, "WH")
        if not vals.get("name"):
            vals["name"] = cls._next_name(prefix)
        if not vals.get("scheduled_date"):
            vals["scheduled_date"] = datetime.date.today().isoformat()
        # auto set source/dest by type if missing
        if ptype == "incoming" and not vals.get("location_dest_id"):
            vals["location_dest_id"] = _main_location_id()
            sup = registry.get("stock.location").search(
                [("usage", "=", "supplier")], limit=1)
            if not vals.get("location_id"):
                vals["location_id"] = sup[0] if sup else None
        elif ptype == "outgoing" and not vals.get("location_id"):
            vals["location_id"] = _main_location_id()
            cus = registry.get("stock.location").search(
                [("usage", "=", "customer")], limit=1)
            if not vals.get("location_dest_id"):
                vals["location_dest_id"] = cus[0] if cus else None
        elif ptype == "production":
            main_loc = _main_location_id()
            if not vals.get("location_id"):
                vals["location_id"] = main_loc
            prod = registry.get("stock.location").search(
                [("usage", "=", "production")], limit=1)
            if not vals.get("location_dest_id"):
                vals["location_dest_id"] = prod[0] if prod else main_loc
        return super().create(vals)

    @classmethod
    def action_confirm(cls, oid):
        pk = cls.read(oid, load=False)[0]
        if pk.get("state") in ("done", "cancel"):
            raise ValueError("لا يمكن تأكيد إذن مكتمل أو ملغي.")
        cls.write(oid, {"state": "ready"})
        cls.apply_routes(oid)
        for mid in registry.get("stock.move").search([("picking_id", "=", oid)]):
            mv = registry.get("stock.move").read(mid, load=False)[0]
            price = mv["price_unit"] or registry.get("product.product").read(
                mv["product_id"], load=False)[0]["standard_price"] or 0.0
            registry.get("stock.move").write(mid, {"state": "confirmed", "price_unit": price})
        cls.action_reserve(oid)
        return True

    @classmethod
    def apply_routes(cls, oid):
        """Apply pull rules: redirect a move's destination by product/category."""
        rules = registry.get("stock.rule").search([("action", "=", "pull"), ("active", "=", True)])
        if not rules:
            return True
        Move = registry.get("stock.move")
        for mid in Move.search([("picking_id", "=", oid)]):
            mv = Move.read(mid, load=False)[0]
            prod = registry.get("product.product").read(mv["product_id"], load=False)[0]
            for rid in rules:
                r = registry.get("stock.rule").read(rid, load=False)[0]
                match = ((r["product_id"] and r["product_id"] == mv["product_id"]) or
                         (r["category_id"] and r["category_id"] == prod["categ_id"]))
                if match:
                    Move.write(mid, {"location_dest_id": r["dest_id"]})
                    break
        return True

    @classmethod
    def action_reserve(cls, oid):
        """Reserve on-hand stock for outgoing/internal moves (FEFO by expiry)."""
        picks = cls.read(oid)[0]
        if picks["picking_type"] == "incoming":
            return True
        internal = _internal_location_ids()
        for mid in registry.get("stock.move").search([("picking_id", "=", oid)]):
            mv = registry.get("stock.move").read(mid, load=False)[0]
            need = mv["product_uom_qty"] or 0.0
            if need <= 0:
                continue
            # candidate quants at the move's own source location only
            src_loc = mv.get("location_id") or picks.get("location_id")
            locs = [src_loc] if src_loc else _internal_location_ids()
            cands = []
            for q in registry.get("stock.quant").search(
                    [("product_id", "=", mv["product_id"]),
                     ("location_id", "in", locs)]):
                qr = registry.get("stock.quant").read(q, load=False)[0]
                avail = (qr["quantity"] or 0) - (qr["reserved"] or 0)
                if avail > 0:
                    exp = ""
                    if qr["product_lot_id"]:
                        exp = registry.get("stock.lot").read(
                            qr["product_lot_id"], load=False)[0]["expiration_date"] or "9999"
                    cands.append((exp, q, avail))
            cands.sort(key=lambda x: x[0])  # FEFO
            for exp, q, avail in cands:
                if need <= 0:
                    break
                take = min(avail, need)
                qr = registry.get("stock.quant").read(q, load=False)[0]
                registry.get("stock.quant").write(q, {"reserved": (qr["reserved"] or 0) + take})
                need -= take
        return True

    @classmethod
    def action_done(cls, oid):
        """Apply moves: adjust stock quants (by lot) and product qty (AVCO)."""
        picking = cls.read(oid, load=False)[0]
        if picking.get("state") in ("done", "cancel"):
            raise ValueError("تم اعتماد أو إلغاء هذا الإذن من قبل — لا يمكن تنفيذه مرة أخرى.")
        moves = registry.get("stock.move").search([("picking_id", "=", oid)])
        for mid in moves:
            mv = registry.get("stock.move").read(mid, load=False)[0]
            if not mv.get("product_lot_id") and picking.get("picking_type") != "incoming":
                prod = registry.get("product.product").read(mv["product_id"], load=False)[0]
                if prod.get("tracking") in ("lot", "serial"):
                    lot_id = _fefo_lot(mv["product_id"], mv.get("location_id"))
                    if lot_id:
                        registry.get("stock.move").write(mid, {"product_lot_id": lot_id})
                        mv["product_lot_id"] = lot_id
            registry.get("stock.move").write(mid, {"state": "done"})
            price = mv["price_unit"] or 0.0
            if picking.get("picking_type") != "incoming":
                _release_reserved(mv["product_id"], mv["product_uom_qty"] or 0.0,
                                  mv.get("location_id"))
            _adjust_quant(mv["product_id"], mv["product_lot_id"],
                          mv["location_id"], -mv["product_uom_qty"], price, mv["name"])
            _adjust_quant(mv["product_id"], mv["product_lot_id"],
                          mv["location_dest_id"], mv["product_uom_qty"], price, mv["name"])
        cls.write(oid, {"state": "done"})
        # sync delivered quantities back to the sale order (if any)
        so = registry.get("sale.order").search([("delivery_id", "=", oid)], limit=1)
        if so:
            for lid in registry.get("sale.order.line").search([("order_id", "=", so[0])]):
                ln = registry.get("sale.order.line").read(lid, load=False)[0]
                done_qty = 0.0
                for mid in registry.get("stock.move").search(
                        [("picking_id", "=", oid), ("product_id", "=", ln["product_id"]),
                         ("state", "=", "done")]):
                    done_qty += registry.get("stock.move").read(mid, load=False)[0]["product_uom_qty"] or 0
                registry.get("sale.order.line").write(lid, {"qty_delivered": done_qty})
            so_rec = registry.get("sale.order").read(so[0], load=False)[0]
            if not so_rec.get("invoice_id"):
                try:
                    registry.get("sale.order").action_create_invoice(so[0])
                except Exception:
                    pass
        po = registry.get("purchase.order").search([("receipt_id", "=", oid)], limit=1)
        if po:
            po_rec = registry.get("purchase.order").read(po[0], load=False)[0]
            for lid in registry.get("purchase.order.line").search([("order_id", "=", po[0])]):
                ln = registry.get("purchase.order.line").read(lid, load=False)[0]
                recv = 0.0
                for mid in registry.get("stock.move").search(
                        [("picking_id", "=", oid), ("product_id", "=", ln["product_id"]),
                         ("state", "=", "done")]):
                    recv += registry.get("stock.move").read(mid, load=False)[0]["product_uom_qty"] or 0
                registry.get("purchase.order.line").write(lid, {"qty_received": recv})
            if not po_rec.get("invoice_id"):
                try:
                    registry.get("purchase.order").action_create_bill(po[0])
                except Exception:
                    pass
        return True

    @classmethod
    def action_create_transport_trip(cls, oid):
        """Create a fleet transport trip linked to this done picking so the
        warehouse can say exactly which vehicle/driver takes these products
        to which branch."""
        picking = cls.read(oid, load=False)[0]
        if picking.get("state") != "done":
            raise ValueError("يجب اعتماد إذن النقل أولاً قبل إنشاء رحلة النقل.")
        if picking.get("picking_type") not in ("internal", "outgoing"):
            raise ValueError("رحلة النقل متاحة لأذون النقل الداخلي أو الشحن فقط.")
        branch_id = picking.get("branch_id") or cls._dest_branch_id(picking)
        if not branch_id:
            raise ValueError("لا يوجد فرع وجهة لهذا الإذن — حدّد الفرع في إذن النقل أولاً.")
        dest_loc = picking.get("location_dest_id")
        dest_name = ""
        if dest_loc:
            loc = registry.get("stock.location").read(dest_loc, load=False)
            if loc:
                dest_name = loc[0].get("complete_name") or loc[0].get("name") or ""
        moves = registry.get("stock.move").search([("picking_id", "=", oid)])
        weight = 0.0
        desc_parts = []
        for mid in moves:
            mv = registry.get("stock.move").read(mid, load=False)[0]
            prod = registry.get("product.product").read(mv["product_id"], load=False) \
                if mv.get("product_id") else []
            pname = prod[0].get("name") if prod else ""
            desc_parts.append(f"{pname} × {mv['product_uom_qty'] or 0}")
        Trip = registry.get("fleet.trip")
        return Trip.create({
            "vehicle_id": None,
            "driver_id": None,
            "trip_type": "transfer" if picking.get("picking_type") == "internal" else "delivery",
            "picking_id": oid,
            "dest_branch_id": branch_id,
            "dest_name": dest_name or ("فرع رقم " + str(branch_id)),
            "load_desc": "النقل لإذن " + (picking.get("name") or str(oid)) + ": " + ", ".join(desc_parts),
            "load_weight": round(weight, 2),
            "state": "planned",
            "date_start": picking.get("scheduled_date") or None,
            "notes": "رحلة نقل مُنشأة تلقائياً من إذن النقل #" + str(oid),
        })

    @classmethod
    def _dest_branch_id(cls, picking):
        if picking.get("branch_id"):
            return picking["branch_id"]
        dest = picking.get("location_dest_id")
        if not dest:
            return None
        locs = registry.get("stock.location").read(dest, load=False)
        if not locs or not locs[0].get("warehouse_id"):
            return None
        whs = registry.get("stock.warehouse").read(locs[0]["warehouse_id"], load=False)
        return whs[0].get("branch_id") if whs else None

    @classmethod
    def _source_branch_id(cls, picking):
        """فرع موقع الإرسال (مستودع المصدر) — يُستخدم للتعرف على مرتجع من فرع."""
        src = picking.get("location_id")
        if not src:
            return None
        locs = registry.get("stock.location").read(src, load=False)
        if not locs or not locs[0].get("warehouse_id"):
            return None
        whs = registry.get("stock.warehouse").read(locs[0]["warehouse_id"], load=False)
        return whs[0].get("branch_id") if whs else None

    @classmethod
    def action_receive_confirm(cls, oid, counts=None):
        """إستلام كميات مسحوبة وتثبيت الإذن.
        السيناريوهات المدعومة:
          1. internal: المخزن الرئيسي يسلم للفرع — الفرع يستلم توريداً (موجود سابقاً).
          2. incoming: المورد يسلم خامات أولية (غذائية / تعبئة وتغليف) للمخزن الرئيسي.
          3. internal من فرع إلى الرئيسي: الشركة تستلم مرتجع بضاعة من الفرع.
        counts items: {"product_id": id, "lot_id": id|None, "qty": n}.
        Expected moves that were not scanned are zeroed (nothing moves
        for them); scanned products/lots not expected create extra moves.
        """
        try:
            oid = int(oid)
        except (TypeError, ValueError):
            raise ValueError("إذن نقل غير صالح.")
        found = cls.read(oid, load=False)
        if not found:
            raise ValueError("إذن النقل غير موجود.")
        picking = found[0]
        if picking.get("state") in ("done", "cancel"):
            raise ValueError("تم اعتماد أو إلغاء هذا الإذن من قبل — لا يمكن استلامه مرة أخرى.")
        ptype = picking.get("picking_type")
        if ptype not in ("internal", "incoming"):
            raise ValueError("الاستلام متاح لأذون الاستلام من الموردين (وارد) أو تحويلات النقل الداخلي فقط.")
        src = picking.get("location_id")
        dst = picking.get("location_dest_id")
        if not src or not dst or src == dst:
            raise ValueError("حدد مخزن الإرسال ومخزن الوجهة على الإذن أولاً.")
        dest_branch = cls._dest_branch_id(picking)
        src_branch = cls._source_branch_id(picking)
        if ptype == "internal":
            if dest_branch:
                # المخزن الرئيسي يسلم للفرع — الفرع يستلم توريداً وارداً إلى فرعه
                pass
            elif src_branch:
                # الفرع يسلم مرتجعاً للمخزن الرئيسي — الشركة تستلم المرتجع من الفرع
                pass
            else:
                raise ValueError("تحويل داخلي غير مرتبط بفرع — لا يمكن استلامه عبر شاشة الاستلام هذه.")
        dst = picking.get("location_dest_id")
        if not src or not dst or src == dst:
            raise ValueError("حدد مخزن الإرسال ومخزن الفرع (الوجهة) على الإذن أولاً.")
        Prod = registry.get("product.product")
        Lot = registry.get("stock.lot")
        entries = {}

        def _add_entry(pid, lot, qty):
            try:
                qty = float(qty or 0)
            except (TypeError, ValueError):
                raise ValueError("كمية غير صالحة في بنود الاستلام.")
            if qty < 0:
                raise ValueError("لا يمكن استلام كمية سالبة.")
            if qty == 0:
                return
            key = (pid, lot)
            entries[key] = entries.get(key, 0.0) + qty

        if isinstance(counts, dict):
            raw_items = []
            for k, v in counts.items():
                if isinstance(v, dict):
                    raw_items.append((k, v.get("lot_id") or v.get("product_lot_id"),
                                      v.get("qty", v.get("quantity", v.get("counted_qty")))))
                else:
                    raw_items.append((k, None, v))
        elif isinstance(counts, (list, tuple)):
            raw_items = []
            for it in counts:
                if not isinstance(it, dict):
                    raise ValueError("بنود الاستلام يجب أن تكون قائمة بمنتج وكمية.")
                raw_items.append((it.get("product_id") or it.get("pid"),
                                  it.get("lot_id") or it.get("product_lot_id"),
                                  it.get("qty", it.get("quantity", it.get("counted_qty")))))
        else:
            raise ValueError("بنود الاستلام مطلوبة — امسح المنتجات أولاً.")
        for pid_raw, lot_raw, qty in raw_items:
            try:
                pid = int(pid_raw)
            except (TypeError, ValueError):
                raise ValueError("بند استلام بلا منتج صالح.")
            lot = None
            if lot_raw:
                try:
                    lot = int(lot_raw)
                except (TypeError, ValueError):
                    raise ValueError("دفعة غير صالحة في بنود الاستلام.")
            precs = Prod.read(pid, load=False)
            if not precs:
                raise ValueError("منتج الاستلام غير موجود: #%s" % pid)
            if lot:
                lrecs = Lot.read(lot, load=False)
                if not lrecs:
                    raise ValueError("دفعة الاستلام غير موجودة: #%s" % lot)
                if lrecs[0].get("product_id") != pid:
                    raise ValueError("الدفعة الممسوحة لا تخص هذا المنتج.")
            _add_entry(pid, lot, qty)
        if not entries:
            raise ValueError("لم تُمسح أي منتجات — امسح باركود المنتجات أولاً ثم أكّد الاستلام.")
        Move = registry.get("stock.move")
        moves = []
        for mid in Move.search([("picking_id", "=", oid)], order="id"):
            mr = Move.read(mid, load=False)
            if mr:
                moves.append(mr[0])
        assigned = dict((m["id"], 0.0) for m in moves)
        extra = {}
        by_product = {}
        for m in moves:
            by_product.setdefault(m["product_id"], []).append(m)
        for (pid, lot), qty in entries.items():
            if lot:
                exact = [m for m in by_product.get(pid, [])
                         if m.get("product_lot_id") == lot]
                if exact:
                    assigned[exact[0]["id"]] += qty
                else:
                    extra[(pid, lot)] = extra.get((pid, lot), 0.0) + qty
                continue
            cands = by_product.get(pid, [])
            if not cands:
                extra[(pid, lot)] = extra.get((pid, lot), 0.0) + qty
                continue
            rem = qty
            for m in cands:
                if rem <= 0:
                    break
                room = (m["product_uom_qty"] or 0.0) - assigned[m["id"]]
                if room > 0:
                    take = min(room, rem)
                    assigned[m["id"]] += take
                    rem -= take
            if rem > 0:
                assigned[cands[-1]["id"]] += rem
        received = []
        shortages = []

        def _prod_name(pid):
            pr = Prod.read(pid, load=False)
            return (pr[0].get("name") or ("#%s" % pid)) if pr else ("#%s" % pid)

        def _apply_move(mid, pid, lot, qty, expected, name_note):
            if qty and not lot:
                pr = Prod.read(pid, load=False)
                if pr and pr[0].get("tracking") in ("lot", "serial"):
                    lot = _fefo_lot(pid, src)
            price = 0.0
            if mid:
                mr = Move.read(mid, load=False)
                price = (mr[0].get("price_unit") or 0.0) if mr else 0.0
                if not price:
                    pr = Prod.read(pid, load=False)
                    price = (pr[0].get("standard_price") or 0.0) if pr else 0.0
                vals = {"product_uom_qty": qty, "price_unit": price, "state": "done"}
                if lot:
                    vals["product_lot_id"] = lot
                Move.write(mid, vals)
            else:
                pr = Prod.read(pid, load=False)
                price = (pr[0].get("standard_price") or 0.0) if pr else 0.0
                Move.create({
                    "picking_id": oid, "product_id": pid, "product_lot_id": lot,
                    "product_uom_qty": qty, "price_unit": price, "state": "done",
                    "location_id": src, "location_dest_id": dst, "name": name_note,
                })
            if qty:
                _adjust_quant(pid, lot, src, -qty, price, picking.get("name") or "")
                _adjust_quant(pid, lot, dst, qty, price, picking.get("name") or "")
            received.append({"product_id": pid, "product": _prod_name(pid),
                             "lot_id": lot, "qty": qty, "expected": expected})
            if expected is not None and qty < expected:
                shortages.append({"product_id": pid, "product": _prod_name(pid),
                                  "expected": expected, "counted": qty,
                                  "missing": round(expected - qty, 3)})

        for m in moves:
            orig = m["product_uom_qty"] or 0.0
            if orig:
                _release_reserved(m["product_id"], orig, m.get("location_id") or src)
            _apply_move(m["id"], m["product_id"], m.get("product_lot_id"),
                        assigned.get(m["id"], 0.0), orig,
                        "استلام فرع " + (picking.get("name") or ""))
        for (pid, lot), qty in extra.items():
            _apply_move(None, pid, lot, qty, 0.0,
                        "استلام فرع - منتج إضافي " + (picking.get("name") or ""))
        vals = {"state": "done"}
        if not picking.get("branch_id") and dest_branch:
            vals["branch_id"] = dest_branch
        cls.write(oid, vals)
        return {"picking_id": oid, "picking": picking.get("name") or "",
                "branch_id": dest_branch, "state": "done",
                "received": received, "shortages": shortages,
                "extra_lines": len(extra),
                "total_counted": round(sum(e["qty"] for e in received), 3)}

    @classmethod
    def action_cancel(cls, oid):
        picking = cls.read(oid, load=False)[0]
        if picking.get("state") != "done" and picking.get("picking_type") != "incoming":
            for mid in registry.get("stock.move").search([("picking_id", "=", oid)]):
                mv = registry.get("stock.move").read(mid, load=False)[0]
                _release_reserved(mv["product_id"], mv["product_uom_qty"] or 0.0,
                                  mv.get("location_id"))
        cls.write(oid, {"state": "cancel"})
        return True

    @classmethod
    def action_return_to_main(cls, oid, counts=None, reason=None):
        """Branch returns goods to the main company warehouse.

        Creates a reverse INTERNAL picking (branch location -> main
        warehouse), moves the scanned quantities back, and records
        return_reason + return_of_picking so the company can see why
        each branch returned stock.
        """
        try:
            oid = int(oid)
        except (TypeError, ValueError):
            raise ValueError("إذن النقل غير صالح.")
        found = cls.read(oid, load=False)
        if not found:
            raise ValueError("إذن النقل غير موجود.")
        picking = found[0]
        if picking.get("state") != "done":
            raise ValueError("لا يمكن إرجاع إذن لم يتم تنفيذه بعد.")
        if picking.get("picking_type") != "internal":
            raise ValueError("الإرجاع متاح فقط لأذونات النقل الداخلي بين الشركة والفروع.")
        branch_id = picking.get("branch_id") or cls._dest_branch_id(picking)
        if not branch_id:
            raise ValueError("هذا الإذن ليس مرتبطاً بفرع — لا يمكن إرجاعه للشركة.")
        from modules.stock import _main_location_id, _branch_location_id
        src = _branch_location_id(branch_id)
        dst = _main_location_id()
        if not src or not dst or src == dst:
            raise ValueError("لم يتحدد موقع الفرع أو مخزن الشركة بشكل صحيح.")
        Prod = registry.get("product.product")
        Lot = registry.get("stock.lot")
        entries = {}

        def _add_entry(pid, lot, qty):
            try:
                qty = float(qty or 0)
            except (TypeError, ValueError):
                raise ValueError("كمية غير صالحة في بنود الإرجاع.")
            if qty <= 0:
                return
            key = (pid, lot)
            entries[key] = entries.get(key, 0.0) + qty

        if isinstance(counts, dict):
            raw_items = []
            for k, v in counts.items():
                if isinstance(v, dict):
                    raw_items.append((k, v.get("lot_id") or v.get("product_lot_id"),
                                      v.get("qty", v.get("quantity", v.get("counted_qty")))))
                else:
                    raw_items.append((k, None, v))
        elif isinstance(counts, (list, tuple)):
            raw_items = []
            for it in counts:
                if not isinstance(it, dict):
                    raise ValueError("بنود الإرجاع يجب أن تكون قائمة بمنتج وكمية.")
                raw_items.append((it.get("product_id") or it.get("pid"),
                                  it.get("lot_id") or it.get("product_lot_id"),
                                  it.get("qty", it.get("quantity", it.get("counted_qty")))))
        else:
            raise ValueError("بنود الإرجاع مطلوبة — حدد المنتجات والكميات المعادة أولاً.")
        for pid_raw, lot_raw, qty in raw_items:
            try:
                pid = int(pid_raw)
            except (TypeError, ValueError):
                raise ValueError("بند إرجاع بلا منتج صالح.")
            lot = None
            if lot_raw:
                try:
                    lot = int(lot_raw)
                except (TypeError, ValueError):
                    raise ValueError("دفعة غير صالحة في بنود الإرجاع.")
            precs = Prod.read(pid, load=False)
            if not precs:
                raise ValueError("منتج الإرجاع غير موجود: #%s" % pid)
            if lot:
                lrecs = Lot.read(lot, load=False)
                if not lrecs:
                    raise ValueError("دفعة الإرجاع غير موجودة: #%s" % lot)
                if lrecs[0].get("product_id") != pid:
                    raise ValueError("الدفعة الممسوحة لا تخص هذا المنتج.")
            _add_entry(pid, lot, qty)
        if not entries:
            raise ValueError("لم تُحدد أي منتجات للإرجاع.")
        Move = registry.get("stock.move")
        # read original moves to know expected qty per product/lot for validation
        orig_moves = []
        for mid in Move.search([("picking_id", "=", oid)], order="id"):
            mr = Move.read(mid, load=False)
            if mr:
                orig_moves.append(mr[0])
        # Build reverse picking
        ret_pick = cls.create({
            "name": cls._next_name("RET/"),
            "picking_type": "internal",
            "origin": picking.get("name") or "",
            "branch_id": branch_id,
            "location_id": src,
            "location_dest_id": dst,
            "state": "draft",
            "return_reason": reason or "",
            "return_of_picking": oid,
        })
        applied = []
        for (pid, lot), qty in entries.items():
            # validate against original received qty
            expected = 0.0
            for m in orig_moves:
                if m["product_id"] == pid and (m.get("product_lot_id") or None) == (lot or None):
                    expected += m["product_uom_qty"] or 0.0
            price = 0.0
            pr = Prod.read(pid, load=False)
            if pr:
                price = pr[0].get("standard_price") or 0.0
            mv = Move.create({
                "picking_id": ret_pick,
                "product_id": pid,
                "product_lot_id": lot,
                "product_uom_qty": qty,
                "price_unit": price,
                "state": "done",
                "location_id": src,
                "location_dest_id": dst,
                "name": "إرجاع إلى الشركة - " + (picking.get("name") or "") + ((" · السبب: " + reason) if reason else ""),
            })
            # adjust quants: branch (-), main (+)
            _adjust_quant(pid, lot, src, -qty, price, ret_pick)
            _adjust_quant(pid, lot, dst, qty, price, ret_pick)
            applied.append({"product_id": pid, "product": (pr[0].get("name") if pr else "#%s" % pid),
                            "lot_id": lot, "qty": qty, "expected": expected})
        cls.write(ret_pick, {"state": "done"})
        return {"picking_id": ret_pick, "picking": ret_pick,
                "branch_id": branch_id, "state": "done",
                "reason": reason or "", "return_of": oid,
                "applied": applied}


class StockInventoryLine(BaseModel):
    """A counted line inside a physical inventory (stock count)."""
    _name = "stock.inventory.line"
    _description = "سطر الجرد"
    inventory_id = f.Many2one("stock.inventory", string="الجرد", required=True)
    product_id = f.Many2one("product.product", string="المنتج", required=True)
    product_lot_id = f.Many2one("stock.lot", string="الدفعة/التشغيلة")
    location_id = f.Many2one("stock.location", string="الموقع", required=True)
    theoretical_qty = f.Float(string="الكمية المتوقعة", default=0.0)
    counted_qty = f.Float(string="الكمية المعدودة", default=0.0)
    difference = f.Float(string="الفرق", default=0.0)
    _order = "id"


class StockInventory(BaseModel):
    """Physical Inventory / Stock Count (الجرد)."""
    _name = "stock.inventory"
    _description = "الجرد الفعلي"
    name = f.Char(string="المرجع", readonly=True)
    location_id = f.Many2one("stock.location", string="الموقع")
    company_id = f.Many2one("res.company", string="الشركة")
    date = f.Date(string="تاريخ الجرد")
    state = f.Selection(
        [("draft", "مسودة"), ("in_progress", "جارٍ"),
         ("done", "مكتمل"), ("cancel", "ملغى")],
        string="الحالة", default="draft")
    note = f.Text(string="ملاحظات")
    line_ids = f.One2many("stock.inventory.line", "inventory_id", string="سطور الجرد")
    _order = "id desc"

    @classmethod
    def _next_name(cls):
        return cls._next_ref("INV/")

    @classmethod
    def create(cls, vals):
        if not vals.get("name"):
            vals["name"] = cls._next_name()
        if not vals.get("date"):
            vals["date"] = datetime.date.today().isoformat()
        return super().create(vals)

    @classmethod
    def action_start(cls, oid):
        """Fill counted lines with current on-hand quantities."""
        cls.write(oid, {"state": "in_progress"})
        inv = cls.read(oid)[0]
        Line = registry.get("stock.inventory.line")
        # clear existing lines
        old = Line.search([("inventory_id", "=", oid)])
        if old:
            Line.unlink(old)
        loc_domain = [("usage", "=", "internal")]
        if inv["location_id"]:
            loc_domain = [("id", "=", inv["location_id"])]
        for q in registry.get("stock.quant").search(
                [("location_id", "in", registry.get("stock.location").search(loc_domain))]):
            qr = registry.get("stock.quant").read(q, load=False)[0]
            if (qr["quantity"] or 0) == 0:
                continue
            Line.create({
                "inventory_id": oid,
                "product_id": qr["product_id"],
                "product_lot_id": qr["product_lot_id"],
                "location_id": qr["location_id"],
                "theoretical_qty": qr["quantity"],
                "counted_qty": qr["quantity"],
                "difference": 0.0,
            })
        return True

    @classmethod
    def recompute(cls, oid):
        for lid in registry.get("stock.inventory.line").search([("inventory_id", "=", oid)]):
            ln = registry.get("stock.inventory.line").read(lid, load=False)[0]
            registry.get("stock.inventory.line").write(lid, {
                "difference": (ln["counted_qty"] or 0) - (ln["theoretical_qty"] or 0),
            })
        return True

    @classmethod
    def action_validate(cls, oid):
        """Apply counted quantities to stock (create correcting moves)."""
        inv = cls.read(oid, load=False)[0]
        if inv.get("state") in ("done", "cancel"):
            raise ValueError("تم اعتماد أو إلغاء هذا الجرد من قبل.")
        cls.recompute(oid)
        for lid in registry.get("stock.inventory.line").search([("inventory_id", "=", oid)]):
            ln = registry.get("stock.inventory.line").read(lid, load=False)[0]
            diff = ln["difference"] or 0.0
            if diff == 0:
                continue
            loss = registry.get("stock.location").search(
                [("usage", "=", "inventory")], limit=1)
            _adjust_quant(ln["product_id"], ln["product_lot_id"],
                          ln["location_id"], diff)
            if loss:
                _adjust_quant(ln["product_id"], ln["product_lot_id"],
                              loss[0], -diff)
        cls.write(oid, {"state": "done"})
        return True

    @classmethod
    def action_cancel(cls, oid):
        cls.write(oid, {"state": "cancel"})
        return True


class StockCostLayer(BaseModel):
    """FIFO cost layer (received quantity at a given unit cost)."""
    _name = "stock.cost.layer"
    _description = "طبقة تكلفة"
    product_id = f.Many2one("product.product", string="المنتج", required=True)
    lot_id = f.Many2one("stock.lot", string="الدفعة")
    location_id = f.Many2one("stock.location", string="الموقع")
    quantity = f.Float(string="الكمية", default=0.0)
    price = f.Float(string="تكلفة الوحدة", default=0.0)
    date = f.Date(string="التاريخ")
    active = f.Boolean(string="نشط", default=True)
    _order = "date, id"


def _fifo_receive(product_id, lot_id, location_id, qty, price):
    L = registry.get("stock.cost.layer")
    L.create({"product_id": product_id, "lot_id": lot_id,
              "location_id": location_id, "quantity": qty,
              "price": price, "date": datetime.date.today().isoformat()})


def _fifo_issue(product_id, qty):
    """Consume oldest layers; returns (consumed_qty, total_value)."""
    L = registry.get("stock.cost.layer")
    need = abs(qty)
    total = 0.0
    for lid in L.search([("product_id", "=", product_id), ("active", "=", True)],
                        order="date, id"):
        if need <= 0:
            break
        lay = L.read(lid, load=False)[0]
        take = min(lay["quantity"] or 0, need)
        if take <= 0:
            continue
        total += take * (lay["price"] or 0)
        left = (lay["quantity"] or 0) - take
        if left <= 0:
            L.write(lid, {"quantity": 0, "active": False})
        else:
            L.write(lid, {"quantity": left})
        need -= take
    return abs(qty) - need, total


def _release_reserved(product_id, qty, location_id=None):
    """Release FEFO reservations for a product, at one location if given
    (used on done/cancel; never releases another location's reservations)."""
    need = qty or 0.0
    if need <= 0 or not product_id:
        return
    Quant = registry.get("stock.quant")
    locs = [location_id] if location_id else _internal_location_ids()
    cands = []
    for q in Quant.search([("product_id", "=", product_id),
                           ("location_id", "in", locs)]):
        qr = Quant.read(q, load=False)[0]
        if (qr["reserved"] or 0) > 0:
            exp = ""
            if qr["product_lot_id"]:
                exp = registry.get("stock.lot").read(
                    qr["product_lot_id"], load=False)[0]["expiration_date"] or "9999"
            cands.append((exp, q, qr["reserved"] or 0))
    cands.sort(key=lambda x: x[0])  # FEFO, mirrors action_reserve
    for _exp, q, reserved in cands:
        if need <= 0:
            break
        take = min(reserved, need)
        Quant.write(q, {"reserved": round(reserved - take, 4)})
        need -= take


def _adjust_quant(product_id, lot_id, location_id, delta, price=0.0, reference=""):
    if not location_id or not delta:
        return
    Quant = registry.get("stock.quant")
    domain = [("product_id", "=", product_id), ("location_id", "=", location_id)]
    if lot_id:
        domain.append(("product_lot_id", "=", lot_id))
    existing = Quant.search(domain, limit=1)
    if existing:
        q = Quant.read(existing[0], load=False)[0]
        Quant.write(existing[0], {"quantity": (q["quantity"] or 0) + delta})
        if lot_id:
            _sync_lot_qty(lot_id)
    else:
        Quant.create({"product_id": product_id, "product_lot_id": lot_id,
                      "location_id": location_id, "quantity": delta,
                      "in_date": datetime.datetime.now().isoformat(timespec="seconds")})
        if lot_id:
            _sync_lot_qty(lot_id)
    _sync_product_qty(product_id)
    # valuation (AVCO / standard) only for internal stock movements
    loc = registry.get("stock.location").read(location_id, load=False)[0]
    if loc["usage"] == "internal":
        _post_valuation(product_id, delta, price, reference)


def _post_valuation(product_id, delta, price, reference):
    """Update average cost (AVCO) and record a valuation entry."""
    prod = registry.get("product.product").read(product_id, load=False)[0]
    method = prod["costing_method"] or "avg"
    qty = (prod["qty_available"] or 0.0) - delta  # qty before this movement
    avg = prod["avg_cost"] or 0.0
    if method == "fifo":
        if delta > 0:
            _fifo_receive(product_id, None, None, delta, price)
            new_avg = price
            value = delta * price
        else:
            _, value = _fifo_issue(product_id, delta)
            new_avg = (value / abs(delta)) if delta else avg
        registry.get("product.product").write(product_id, {
            "avg_cost": round(new_avg, 4),
            "standard_price": round(new_avg, 4),
        })
    elif method == "avg":
        if delta > 0:
            new_qty = qty + delta
            new_avg = ((qty * avg) + (delta * price)) / new_qty if new_qty else price
            value = delta * price
        else:
            new_avg = avg
            value = delta * avg
        registry.get("product.product").write(product_id, {
            "avg_cost": round(new_avg, 4),
            "standard_price": round(new_avg, 4),
        })
    else:  # standard
        new_avg = prod["standard_price"] or 0.0
        value = delta * new_avg
    registry.get("product.product").write(product_id,
        {"stock_value": round((prod["stock_value"] or 0.0) + value, 4)})
    registry.get("stock.valuation").create({
        "product_id": product_id, "quantity": delta,
        "unit_cost": price if delta > 0 else new_avg,
        "value": round(value, 4), "method": method, "reference": reference,
    })


def _internal_location_ids():
    return registry.get("stock.location").search([("usage", "=", "internal")])


def _main_location_id():
    """The MAIN branch warehouse's internal location (fallback: first
    warehouse, then first internal location). Use everywhere a default
    stock location is needed instead of an arbitrary first-internal."""
    Loc = registry.get("stock.location")
    WH = registry.get("stock.warehouse")
    Br = registry.get("res.branch")
    if Br is not None and WH is not None:
        mb = Br.search([("code", "=", "MAIN")], limit=1)
        if mb:
            whs = WH.search([("branch_id", "=", mb[0])], limit=1)
            if whs:
                locs = Loc.search([("warehouse_id", "=", whs[0]),
                                   ("usage", "=", "internal")], limit=1)
                if locs:
                    return locs[0]
        whs = WH.search([], limit=1, order="id")
        if whs:
            locs = Loc.search([("warehouse_id", "=", whs[0]),
                               ("usage", "=", "internal")], limit=1)
            if locs:
                return locs[0]
    locs = Loc.search([("usage", "=", "internal")], limit=1)
    return locs[0] if locs else None


def _branch_location_id(branch_id):
    """Internal location of a branch's warehouse, or None."""
    if not branch_id:
        return None
    wh = registry.get("stock.warehouse").search(
        [("branch_id", "=", branch_id)], limit=1)
    if not wh:
        return None
    locs = registry.get("stock.location").search(
        [("warehouse_id", "=", wh[0]), ("usage", "=", "internal")], limit=1)
    return locs[0] if locs else None


def _sync_lot_qty(lot_id):
    total = 0.0
    internal = _internal_location_ids()
    for q in registry.get("stock.quant").search(
            [("product_lot_id", "=", lot_id), ("location_id", "in", internal)]):
        rec = registry.get("stock.quant").read(q, load=False)[0]
        total += rec["quantity"] or 0
    registry.get("stock.lot").write(lot_id, {"qty": total})


def _fefo_lot(product_id, location_id=None):
    """Oldest-expiry lot with on-hand qty for a product (FEFO), or None."""
    Quant = registry.get("stock.quant")
    Lot = registry.get("stock.lot")
    locations = [location_id] if location_id else _internal_location_ids()
    cands = []
    for qid in Quant.search([("product_id", "=", product_id),
                             ("location_id", "in", locations)]):
        qr = Quant.read(qid, load=False)[0]
        if qr.get("product_lot_id") and (qr["quantity"] or 0) > 0:
            exp = Lot.read(qr["product_lot_id"], load=False)[0].get("expiration_date") or "9999"
            cands.append((exp, qr["product_lot_id"]))
    cands.sort(key=lambda x: x[0])
    return cands[0][1] if cands else None


def _sync_product_qty(product_id):
    total = 0.0
    internal = _internal_location_ids()
    for q in registry.get("stock.quant").search(
            [("product_id", "=", product_id), ("location_id", "in", internal)]):
        rec = registry.get("stock.quant").read(q, load=False)[0]
        total += rec["quantity"] or 0
    registry.get("product.product").write(product_id, {"qty_available": total})


def _qty_at_location(product_id, location_id):
    """On-hand quantity of a product at one specific location (branch stock)."""
    if not product_id or not location_id:
        return 0.0
    total = 0.0
    for q in registry.get("stock.quant").search(
            [("product_id", "=", product_id), ("location_id", "=", location_id)]):
        total += registry.get("stock.quant").read(q, load=False)[0]["quantity"] or 0
    return total


def _best_vendor(product_id, qty):
    """Cheapest supplier offering the product in its pricelist at this qty."""
    best = (None, None)
    for lid in registry.get("purchase.pricelist.line").search(
            [("product_id", "=", product_id)]):
        ln = registry.get("purchase.pricelist.line").read(lid, load=False)[0]
        if qty < (ln["min_qty"] or 0.0):
            continue
        pl = registry.get("purchase.pricelist").read(
            ln["pricelist_id"], load=False)
        if not pl:
            continue
        price = ln["price"] or 0.0
        if best[0] is None or price < best[1]:
            best = (pl[0]["partner_id"], price)
    if best[0] is None:
        vendor = registry.get("res.partner").search([("supplier", "=", True)], limit=1)
        if vendor:
            best = (vendor[0], None)
    return best


class StockReorderingRule(BaseModel):
    """Reordering rule: keep a product's stock between min and max."""
    _name = "stock.reordering.rule"
    _description = "قاعدة إعادة الطلب"
    product_id = f.Many2one("product.product", string="المنتج", required=True)
    location_id = f.Many2one("stock.location", string="الموقع", required=True)
    warehouse_id = f.Many2one("stock.warehouse", string="المستودع")
    product_min_qty = f.Float(string="الحد الأدنى", default=0.0)
    product_max_qty = f.Float(string="الحد الأقصى", default=0.0)
    qty_on_hand = f.Float(string="الكمية المتاحة", default=0.0)
    qty_to_order = f.Float(string="الكمية المطلوبة", default=0.0)
    active = f.Boolean(string="نشط", default=True)
    company_id = f.Many2one("res.company", string="الشركة")
    _order = "product_id"

    @classmethod
    def compute(cls, rid):
        r = cls.read(rid, load=False)[0]
        if r["location_id"]:
            on_hand = _qty_at_location(r["product_id"], r["location_id"])
        else:
            product = registry.get("product.product").read(r["product_id"], load=False)[0]
            on_hand = product["qty_available"] or 0.0
        cls.write(rid, {"qty_on_hand": on_hand})
        max_q = r["product_max_qty"] or 0.0
        to_order = max(0.0, max_q - on_hand) if on_hand < (r["product_min_qty"] or 0.0) else 0.0
        cls.write(rid, {"qty_to_order": round(to_order, 2)})
        return to_order

    @classmethod
    def _rule_branch(cls, r):
        if r.get("warehouse_id"):
            wh = registry.get("stock.warehouse").read(r["warehouse_id"], load=False)
            if wh:
                return wh[0].get("branch_id")
        return None

    @classmethod
    def action_order(cls, rid):
        """Create a DRAFT purchase order for this rule's needed quantity."""
        to_order = cls.compute(rid)
        if to_order <= 0:
            return None
        r = cls.read(rid)[0]
        product = registry.get("product.product").read(r["product_id"], load=False)[0]
        vendor, price = _best_vendor(r["product_id"], to_order)
        if not vendor:
            raise ValueError("لا يوجد مورد لهذا المنتج. أضف مورداً أو سطراً في قائمة أسعار الموردين.")
        if not price:
            price = product["standard_price"] or product["list_price"] or 0.0
        PO = registry.get("purchase.order")
        po = PO.create({
            "partner_id": vendor,
            "branch_id": cls._rule_branch(r),
            "location_dest_id": r["location_id"],
        })
        registry.get("purchase.order.line").create({
            "order_id": po,
            "product_id": r["product_id"],
            "product_qty": to_order,
            "price_unit": price,
        })
        PO.recompute(po)
        return po

    @classmethod
    def action_order_all(cls, _ids=None):
        """Create draft POs for every active rule below its minimum,
        grouped by vendor + branch + destination location."""
        groups = {}
        for rid in cls.search([("active", "=", True)]):
            to_order = cls.compute(rid)
            if to_order <= 0:
                continue
            r = cls.read(rid, load=False)[0]
            vendor, price = _best_vendor(r["product_id"], to_order)
            if not vendor:
                continue
            if not price:
                product = registry.get("product.product").read(
                    r["product_id"], load=False)[0]
                price = product["standard_price"] or product["list_price"] or 0.0
            branch = cls._rule_branch(r)
            key = (vendor, branch, r["location_id"])
            groups.setdefault(key, {
                "partner_id": vendor, "branch_id": branch,
                "location_dest_id": r["location_id"], "lines": [],
            })["lines"].append({
                "product_id": r["product_id"],
                "product_qty": round(to_order, 2),
                "price_unit": price,
            })
        PO = registry.get("purchase.order")
        Line = registry.get("purchase.order.line")
        created = []
        for g in groups.values():
            po = PO.create({
                "partner_id": g["partner_id"],
                "branch_id": g["branch_id"],
                "location_dest_id": g["location_dest_id"],
            })
            for ln in g["lines"]:
                Line.create(dict(ln, order_id=po))
            PO.recompute(po)
            created.append(PO.read(po, load=False)[0]["name"])
        return {"created": len(created), "orders": created,
                "lines": sum(len(g["lines"]) for g in groups.values())}


class StockRequisitionLine(BaseModel):
    _name = "stock.requisition.line"
    _description = "سطر طلب النواقص"
    requisition_id = f.Many2one("stock.requisition", string="الطلب", required=True)
    product_id = f.Many2one("product.product", string="المنتج", required=True)
    qty_needed = f.Float(string="الكمية المطلوبة", default=0.0)
    qty_on_hand = f.Float(string="المتاح عند الفرع", default=0.0)
    _order = "id"


class StockRequisition(BaseModel):
    """Branch shortage request sent to the warehouse (طلب نواقص فرع)."""
    _name = "stock.requisition"
    _description = "طلب نواقص الفرع من المخزن"
    name = f.Char(string="المرجع", readonly=True)
    request_type = f.Selection(
        [("shortage", "طلب نواقص"), ("raw", "خامات أولية من المخزن"),
         ("finished", "منتج نهائي للإنتاج")],
        string="نوع الطلب", default="shortage")
    branch_id = f.Many2one("res.branch", string="الفرع الطالب")
    location_dest_id = f.Many2one("stock.location", string="مخزن الفرع (الوجهة)")
    location_id = f.Many2one("stock.location", string="مخزن الإرسال")
    picking_id = f.Many2one("stock.picking", string="إذن النقل")
    production_ids = f.Many2many("mrp.production", string="أوامر الإنتاج")
    line_ids = f.One2many("stock.requisition.line", "requisition_id", string="السطور")
    state = f.Selection(
        [("draft", "مسودة"), ("sent", "مُرسل للمخزن"),
         ("prepared", "قيد التنفيذ"), ("done", "مكتمل"), ("cancel", "ملغي")],
        string="الحالة", default="draft")
    company_id = f.Many2one("res.company", string="الشركة")
    _order = "id desc"

    @classmethod
    def _next_name(cls):
        return cls._next_ref("REQ/")

    @classmethod
    def _branch_location(cls, branch_id):
        if not branch_id:
            return None
        wh = registry.get("stock.warehouse").search([("branch_id", "=", branch_id)], limit=1)
        if not wh:
            return None
        loc = registry.get("stock.location").search(
            [("warehouse_id", "=", wh[0]), ("usage", "=", "internal")], limit=1)
        return loc[0] if loc else None

    @classmethod
    def create(cls, vals):
        vals = dict(vals)
        if not vals.get("name"):
            vals["name"] = cls._next_name()
        if vals.get("branch_id") and not vals.get("location_dest_id"):
            vals["location_dest_id"] = cls._branch_location(vals["branch_id"])
        if not vals.get("location_dest_id"):
            # No branch warehouse: raw materials go to production,
            # shortages are measured against the main warehouse stock.
            LOC = registry.get("stock.location")
            if vals.get("request_type") == "raw":
                ploc = LOC.search([("usage", "=", "production")], limit=1)
                vals["location_dest_id"] = ploc[0] if ploc else None
            if not vals.get("location_dest_id"):
                vals["location_dest_id"] = _main_location_id()
        if not vals.get("location_id"):
            main_loc = _main_location_id()
            if main_loc and main_loc != vals.get("location_dest_id"):
                vals["location_id"] = main_loc
            else:
                for lid in registry.get("stock.location").search([("usage", "=", "internal")]):
                    if lid != vals.get("location_dest_id"):
                        vals["location_id"] = lid
                        break
        return super().create(vals)

    @classmethod
    def action_generate(cls, rid):
        """Fill lines from active reordering rules below min at the branch location."""
        r = cls.read(rid, load=False)[0]
        if r["state"] != "draft":
            raise ValueError("التوليد متاح فقط في المسودة.")
        if r.get("request_type") == "finished":
            raise ValueError("طلبات المنتج النهائي تُضاف يدوياً في السطور ثم تُرسل للإنتاج.")
        dest = r.get("location_dest_id") or cls._branch_location(r.get("branch_id")) \
            or _main_location_id()
        if not dest:
            raise ValueError("حدد الفرع أو مخزن الفرع أولاً (جهّز مستودع الفرع).")
        if not r.get("location_dest_id"):
            cls.write(rid, {"location_dest_id": dest})
        Line = registry.get("stock.requisition.line")
        for lid in Line.search([("requisition_id", "=", rid)]):
            Line.unlink([lid])
        count = 0
        Rule = registry.get("stock.reordering.rule")
        for rule_id in Rule.search([("active", "=", True), ("location_id", "=", dest)]):
            to_order = Rule.compute(rule_id)
            if to_order <= 0:
                continue
            rule = Rule.read(rule_id, load=False)[0]
            Line.create({
                "requisition_id": rid,
                "product_id": rule["product_id"],
                "qty_needed": round(to_order, 2),
                "qty_on_hand": _qty_at_location(rule["product_id"], dest),
            })
            count += 1
        return count

    @classmethod
    def action_send(cls, rid):
        r = cls.read(rid, load=False)[0]
        if r["state"] != "draft":
            raise ValueError("الإرسال متاح فقط من المسودة.")
        if not registry.get("stock.requisition.line").search([("requisition_id", "=", rid)]):
            raise ValueError("الطلب فارغ — ولّد السطور من النواقص أولاً.")
        cls.write(rid, {"state": "sent"})
        return True

    @classmethod
    def action_fulfill(cls, rid):
        """Warehouse side: create + confirm an internal transfer to the branch."""
        r = cls.read(rid, load=False)[0]
        if r["state"] != "sent":
            raise ValueError("التجهيز متاح فقط للطلبات المُرسلة للمخزن.")
        if r.get("request_type") == "finished":
            raise ValueError("طلب المنتج النهائي يُحوّل لأمر إنتاج، لا لنقل مخزني.")
        if not r.get("location_id") or not r.get("location_dest_id"):
            raise ValueError("حدد مخزن الإرسال ومخزن الفرع أولاً.")
        Picking = registry.get("stock.picking")
        Move = registry.get("stock.move")
        pk = Picking.create({
            "picking_type": "internal",
            "origin": r["name"],
            "branch_id": r.get("branch_id"),
            "location_id": r["location_id"],
            "location_dest_id": r["location_dest_id"],
        })
        for lid in registry.get("stock.requisition.line").search(
                [("requisition_id", "=", rid)]):
            ln = registry.get("stock.requisition.line").read(lid, load=False)[0]
            Move.create({
                "picking_id": pk,
                "product_id": ln["product_id"],
                "product_uom_qty": ln["qty_needed"],
                "location_id": r["location_id"],
                "location_dest_id": r["location_dest_id"],
                "name": "طلب نواقص " + (r["name"] or ""),
            })
        Picking.action_confirm(pk)
        cls.write(rid, {"picking_id": pk, "state": "prepared"})
        return pk

    @classmethod
    def action_create_production(cls, rid):
        """Production side: turn a finished-product request into MO(s)."""
        r = cls.read(rid, load=False)[0]
        if r["state"] != "sent":
            raise ValueError("إنشاء أمر الإنتاج متاح بعد إرسال الطلب من الفرع.")
        if r.get("request_type") != "finished":
            raise ValueError("هذا الطلب ليس منتجاً نهائياً للإنتاج.")
        MO = registry.get("mrp.production")
        created = []
        for lid in registry.get("stock.requisition.line").search(
                [("requisition_id", "=", rid)]):
            ln = registry.get("stock.requisition.line").read(lid, load=False)[0]
            bom = registry.get("mrp.bom").search(
                [("product_id", "=", ln["product_id"])], limit=1)
            created.append(MO.create({
                "product_id": ln["product_id"],
                "quantity": ln["qty_needed"] or 1.0,
                "bom_id": bom[0] if bom else None,
                "branch_id": r.get("branch_id"),
            }))
        if not created:
            raise ValueError("الطلب فارغ — لا منتجات نهائية فيه.")
        cls.write(rid, {"production_ids": created, "state": "prepared"})
        return created

    @classmethod
    def action_create_delivery(cls, rid):
        """After the MO(s) are done: ship the finished lots from the main
        warehouse to the branch (internal transfer إذن نقل للفرع)."""
        r = cls.read(rid, load=False)[0]
        if r["state"] != "prepared":
            raise ValueError("إنشاء النقل متاح بعد تجهيز الطلب (إنشاء أمر الإنتاج أولاً).")
        if not r.get("production_ids"):
            raise ValueError("هذا الطلب بلا أوامر إنتاج — حوّله لإنتاج أولاً أو جهّز النقل من النواقص.")
        mos = registry.get("mrp.production").read(r["production_ids"], load=False)
        if not all(m["state"] == "done" for m in mos):
            raise ValueError("أمر الإنتاج لم يكتمل بعد — أكمله من الإنتاج أولاً ثم أنشئ النقل.")
        if r.get("picking_id"):
            return r["picking_id"]
        dest = r.get("location_dest_id") or cls._branch_location(r.get("branch_id"))
        if not dest:
            raise ValueError("حدد مخزن الفرع (الوجهة) أولاً.")
        src = r.get("location_id")
        if not src or src == dest:
            main_loc = _main_location_id()
            if main_loc and main_loc != dest:
                src = main_loc
            else:
                for lid in registry.get("stock.location").search([("usage", "=", "internal")]):
                    if lid != dest:
                        src = lid
                        break
        if not src:
            raise ValueError("حدد مخزن الإرسال الرئيسي أولاً.")
        Picking = registry.get("stock.picking")
        Move = registry.get("stock.move")
        pk = Picking.create({
            "picking_type": "internal",
            "origin": r["name"],
            "branch_id": r.get("branch_id"),
            "location_id": src,
            "location_dest_id": dest,
        })
        for mo in mos:
            Move.create({
                "picking_id": pk,
                "product_id": mo["product_id"],
                "product_lot_id": mo.get("lot_id"),
                "product_uom_qty": mo["quantity"] or 0.0,
                "location_id": src,
                "location_dest_id": dest,
                "name": "تسليم إنتاج للفرع " + (r["name"] or ""),
            })
        Picking.action_confirm(pk)
        cls.write(rid, {"picking_id": pk, "location_id": src})
        # Link a transport trip so the warehouse says exactly which
        # vehicle/driver takes these products to the requesting branch.
        try:
            Trip = registry.get("fleet.trip")
            if Trip:
                locs = registry.get("stock.location").read(dest, load=False) if dest else []
                dest_name = locs[0].get("complete_name") or locs[0].get("name") or "" if locs else ""
                Trip.create({
                    "vehicle_id": None,
                    "driver_id": None,
                    "trip_type": "transfer",
                    "picking_id": pk,
                    "requisition_id": rid,
                    "dest_branch_id": r.get("branch_id"),
                    "dest_name": dest_name or ("فرع رقم " + str(r.get("branch_id") or "")),
                    "load_desc": "تسليم إنتاج للفرع " + (r["name"] or ""),
                    "load_weight": 0.0,
                    "state": "planned",
                    "notes": "رحلة نقل مُنشأة تلقائياً من طلب النواقص " + (r["name"] or ""),
                })
        except Exception:
            pass
        return pk

    @classmethod
    def action_done(cls, rid):
        r = cls.read(rid, load=False)[0]
        if r["state"] != "prepared":
            raise ValueError("الطلب لم يُجهّز بعد (نقل أو إنتاج).")
        if r.get("production_ids"):
            mos = registry.get("mrp.production").read(
                r["production_ids"], load=False)
            if not all(m["state"] == "done" for m in mos):
                raise ValueError("أمر الإنتاج لم يكتمل بعد — أكمله من الإنتاج أولاً.")
            if not r.get("picking_id"):
                raise ValueError("أنشئ إذن النقل للفرع أولاً (زر إنشاء نقل للفرع).")
            pk = registry.get("stock.picking").read(r["picking_id"], load=False)
            if not pk or pk[0]["state"] != "done":
                raise ValueError("لم يُسلّم المنتج للفرع بعد — اعتمد إذن النقل من المخزون أولاً.")
        else:
            pk = registry.get("stock.picking").read(r["picking_id"], load=False) \
                if r.get("picking_id") else []
            if not pk or pk[0]["state"] != "done":
                raise ValueError("لم يُنفذ إذن النقل بعد — اعتمد إذن النقل من المخزون أولاً.")
        cls.write(rid, {"state": "done"})
        return True

    @classmethod
    def action_cancel(cls, rid):
        r = cls.read(rid, load=False)[0]
        if r["state"] == "done":
            raise ValueError("لا يمكن إلغاء طلب مكتمل.")
        cls.write(rid, {"state": "cancel"})
        return True


class StockScrap(BaseModel):
    """Scrap (إتلاف) a product from a location to the scrap location."""
    _name = "stock.scrap"
    _description = "إتلاف منتج"
    name = f.Char(string="المرجع", readonly=True)
    product_id = f.Many2one("product.product", string="المنتج", required=True)
    product_lot_id = f.Many2one("stock.lot", string="الدفعة/التشغيلة")
    scrap_qty = f.Float(string="الكمية", default=0.0)
    location_id = f.Many2one("stock.location", string="الموقع", required=True)
    scrap_location_id = f.Many2one("stock.location", string="موقع الإتلاف")
    company_id = f.Many2one("res.company", string="الشركة")
    origin = f.Char(string="المصدر")
    state = f.Selection(
        [("draft", "مسودة"), ("done", "تم الإتلاف")],
        string="الحالة", default="draft")
    _order = "id desc"

    @classmethod
    def _next_name(cls):
        return cls._next_ref("SCR/")

    @classmethod
    def create(cls, vals):
        if not vals.get("name"):
            vals["name"] = cls._next_name()
        if not vals.get("scrap_location_id"):
            loc = registry.get("stock.location").search(
                [("usage", "=", "inventory")], limit=1)
            vals["scrap_location_id"] = loc[0] if loc else None
        return super().create(vals)

    @classmethod
    def action_done(cls, oid):
        s = cls.read(oid)[0]
        if s["state"] == "done":
            return True
        _adjust_quant(s["product_id"], s["product_lot_id"],
                      s["location_id"], -(s["scrap_qty"] or 0))
        if s["scrap_location_id"]:
            _adjust_quant(s["product_id"], s["product_lot_id"],
                          s["scrap_location_id"], s["scrap_qty"] or 0)
        cls.write(oid, {"state": "done"})
        return True


class StockPutawayRule(BaseModel):
    """Putaway rule: where to store a product when it arrives."""
    _name = "stock.putaway.rule"
    _description = "قاعدة الإيداع"
    name = f.Char(string="الاسم", required=True)
    product_id = f.Many2one("product.product", string="المنتج")
    category_id = f.Many2one("product.category", string="الفئة")
    location_id = f.Many2one("stock.location", string="موقع الإيداع", required=True)
    active = f.Boolean(string="نشط", default=True)
    _order = "name"


class StockRoute(BaseModel):
    """A stock route grouping push/pull rules (مسار)."""
    _name = "stock.route"
    _description = "مسار المخزون"
    name = f.Char(string="الاسم", required=True)
    code = f.Char(string="الكود")
    active = f.Boolean(string="نشط", default=True)
    rule_ids = f.One2many("stock.rule", "route_id", string="القواعد")
    _order = "name"


class StockRule(BaseModel):
    """A push/pull rule that moves stock between locations (قاعدة المسار)."""
    _name = "stock.rule"
    _description = "قاعدة المسار"
    route_id = f.Many2one("stock.route", string="المسار", required=True)
    action = f.Selection(
        [("push", "دفع (Push)"), ("pull", "سحب (Pull)")],
        string="الإجراء", default="pull")
    product_id = f.Many2one("product.product", string="المنتج")
    category_id = f.Many2one("product.category", string="الفئة")
    source_id = f.Many2one("stock.location", string="من موقع", required=True)
    dest_id = f.Many2one("stock.location", string="إلى موقع", required=True)
    active = f.Boolean(string="نشط", default=True)
    _order = "id"


class StockValuation(BaseModel):
    """Stock valuation entry (AVCO / standard) — تقييم المخزون."""
    _name = "stock.valuation"
    _description = "قيد تقييم المخزون"
    product_id = f.Many2one("product.product", string="المنتج", required=True)
    quantity = f.Float(string="الكمية", default=0.0)
    unit_cost = f.Float(string="تكلفة الوحدة", default=0.0)
    value = f.Float(string="القيمة", default=0.0)
    method = f.Char(string="الطريقة")
    reference = f.Char(string="المرجع")
    date = f.Date(string="التاريخ", default=lambda: datetime.date.today().isoformat())
    _order = "id desc"

    @classmethod
    def by_product(cls, product_id=None):
        domain = []
        if product_id:
            domain.append(("product_id", "=", product_id))
        out = []
        for vid in cls.search(domain, order="id"):
            v = cls.read(vid, load=False)[0]
            _ps = registry.get("product.product").read(v["product_id"], load=False) if v.get("product_id") else []
            if not _ps:
                continue
            prod = _ps[0]
            out.append({
                "product": prod["name"], "quantity": v["quantity"],
                "unit_cost": v["unit_cost"], "value": v["value"],
                "method": v["method"], "reference": v["reference"], "date": v["date"],
            })
        return out


class StockReport(BaseModel):
    """Inventory reports: on-hand balance, stock ledger, expiry."""
    _name = "stock.report"
    _description = "تقارير المخزون"
    name = f.Char(string="العنوان")

    @classmethod
    def balance(cls):
        """On-hand quantity per product/location/lot (internal locations only)."""
        internal = _internal_location_ids()
        out = []
        for q in registry.get("stock.quant").search([("location_id", "in", internal)]):
            qr = registry.get("stock.quant").read(q, load=False)[0]
            if (qr["quantity"] or 0) == 0:
                continue
            prods = registry.get("product.product").read(qr["product_id"], load=False) if qr.get("product_id") else []
            if not prods:
                continue
            prod = prods[0]
            locs = registry.get("stock.location").read(qr["location_id"], load=False) if qr.get("location_id") else []
            if not locs:
                continue
            loc = locs[0]
            lot = None
            if qr["product_lot_id"]:
                lot = registry.get("stock.lot").read(qr["product_lot_id"], load=False)[0]["name"]
            out.append({
                "product": prod["name"],
                "code": prod["default_code"],
                "location": loc["complete_name"] or loc["name"],
                "lot": lot or "",
                "quantity": qr["quantity"],
            })
        return out

    @classmethod
    def ledger(cls, product_id=None):
        """Stock movement history (done moves)."""
        domain = [("state", "=", "done")]
        if product_id:
            domain.append(("product_id", "=", product_id))
        out = []
        for mid in registry.get("stock.move").search(domain, order="id"):
            mv = registry.get("stock.move").read(mid, load=False)[0]
            _prods = registry.get("product.product").read(mv["product_id"], load=False) if mv.get("product_id") else []
            if not _prods:
                continue
            prod = _prods[0]
            _srcs = registry.get("stock.location").read(mv["location_id"], load=False) if mv.get("location_id") else []
            _dsts = registry.get("stock.location").read(mv["location_dest_id"], load=False) if mv.get("location_dest_id") else []
            if not _srcs or not _dsts:
                continue
            src = _srcs[0]
            dst = _dsts[0]
            lot = ""
            if mv["product_lot_id"]:
                lot = registry.get("stock.lot").read(mv["product_lot_id"], load=False)[0]["name"]
            out.append({
                "reference": mv["name"],
                "product": prod["name"],
                "lot": lot,
                "from": src["complete_name"] or src["name"],
                "to": dst["complete_name"] or dst["name"],
                "quantity": mv["product_uom_qty"],
            })
        return out

    @classmethod
    def valuation(cls, product_id=None):
        """Stock valuation ledger (AVCO / standard)."""
        return registry.get("stock.valuation").by_product(product_id)

    @classmethod
    def expiry(cls, days=30):
        """Lots expiring within N days."""
        import datetime
        today = datetime.date.today()
        horizon = today + datetime.timedelta(days=int(days))
        out = []
        for lid in registry.get("stock.lot").search([]):
            lot = registry.get("stock.lot").read(lid, load=False)[0]
            if not lot["expiration_date"]:
                continue
            exp = lot["expiration_date"]
            if today.isoformat() <= exp <= horizon.isoformat():
                _ps = registry.get("product.product").read(lot["product_id"], load=False) if lot.get("product_id") else []
                if not _ps:
                    continue
                prod = _ps[0]
                out.append({
                    "lot": lot["name"],
                    "product": prod["name"],
                    "expiration": exp,
                    "quantity": lot["qty"],
                    "days_left": (datetime.date.fromisoformat(exp) - today).days,
                })
        return sorted(out, key=lambda x: x["days_left"])


def setup():
    if not StockWarehouse.search([], limit=1):
        wh = StockWarehouse.create({"name": "المستودع الرئيسي", "code": "WH"})
        StockLocation.create({"name": "مخزون", "complete_name": "WH/مخزون",
            "usage": "internal", "warehouse_id": wh})
        StockLocation.create({"name": "الموردون", "complete_name": "الموردون",
            "usage": "supplier", "warehouse_id": wh})
        StockLocation.create({"name": "العملاء", "complete_name": "العملاء",
            "usage": "customer", "warehouse_id": wh})
        StockLocation.create({"name": "عجز المخزون", "complete_name": "عجز المخزون",
            "usage": "inventory", "warehouse_id": wh})
    # a demo lot with expiry for the sample product
    if not StockLot.search([], limit=1):
        prod = registry.get("product.product").search([], limit=1)
        if prod:
            StockLot.create({
                "name": "دفعة-2026-001",
                "product_id": prod[0],
                "expiration_date": "2026-12-31",
                "use_date": "2026-12-01",
            })