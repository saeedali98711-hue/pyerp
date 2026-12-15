"""Barcode generation + lot traceability tests (temp SQLite DB)."""
import datetime
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import erp.db as db
from erp import loader
from erp.orm import registry


def setUpModule():
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    db.bootstrap_db(path)
    loader.load_modules()
    loader.create_all_tables()


class BarcodeTrackingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.Product = registry.get("product.product")
        cls.Lot = registry.get("stock.lot")

    def test_ean13_check_digit_known_value(self):
        from modules.product import ean13_check_digit, ean13_from_seq
        self.assertEqual(ean13_check_digit("400638133393"), 1)
        code = ean13_from_seq(42)
        self.assertEqual(len(code), 13)
        self.assertTrue(code.startswith("2"))
        self.assertEqual(int(code[-1]), ean13_check_digit(code[:12]))

    def test_generate_barcode_unique_and_idempotent(self):
        p1 = self.Product.create({"name": "خامة اختبار باركود 1", "tracking": "lot"})
        p2 = self.Product.create({"name": "خامة اختبار باركود 2"})
        c1 = self.Product.action_generate_barcode(p1)
        c2 = self.Product.action_generate_barcode(p2)
        self.assertEqual(len(c1), 13)
        self.assertNotEqual(c1, c2)
        self.assertEqual(self.Product.action_generate_barcode(p1), c1)
        self.assertEqual(self.Product.read(p1, load=False)[0]["barcode"], c1)

    def test_duplicate_barcode_rejected(self):
        p1 = self.Product.create({"name": "منتج تكرار باركود", "barcode": "6290000000017"})
        with self.assertRaises(ValueError):
            self.Product.create({"name": "منتج مكرر", "barcode": "6290000000017"})
        p2 = self.Product.create({"name": "منتج آخر"})
        with self.assertRaises(ValueError):
            self.Product.write(p2, {"barcode": "6290000000017"})
        self.assertTrue(p1)

    def test_lot_barcode_auto_generated(self):
        p = self.Product.create({"name": "خامة دفعات"})
        lot = self.Lot.create({"name": "LOT-TEST-1", "product_id": p})
        rec = self.Lot.read(lot, load=False)[0]
        self.assertTrue(rec["barcode"])
        self.assertEqual(self.Lot.action_generate_barcode(lot), rec["barcode"])

    def test_receipt_creates_lot_and_traceability(self):
        Loc = registry.get("stock.location")
        internal = Loc.create({"name": "مخزن التتبع", "usage": "internal"})
        supplier_loc = Loc.create({"name": "موقع مورد التتبع", "usage": "supplier"})
        p = self.Product.create({"name": "دجاج مجمد تتبع", "tracking": "lot"})
        Picking = registry.get("stock.picking")
        Move = registry.get("stock.move")
        pk = Picking.create({"picking_type": "incoming", "location_id": supplier_loc,
                             "location_dest_id": internal})
        mid = Move.create({"picking_id": pk, "product_id": p, "product_uom_qty": 10,
                           "location_id": supplier_loc, "location_dest_id": internal})
        mv = Move.read(mid, load=False)[0]
        self.assertTrue(mv["product_lot_id"], "incoming move should get an auto lot")
        Picking.action_done(pk)
        data = self.Lot.traceability(mv["product_lot_id"])
        self.assertEqual(data["lot"]["on_hand"], 10.0)
        self.assertTrue(data["lot"]["barcode"])
        self.assertEqual(len(data["moves"]), 1)
        self.assertEqual(data["moves"][0]["qty"], 10.0)

    def test_production_creates_finished_lot_with_expiry(self):
        Loc = registry.get("stock.location")
        if not Loc.search([("usage", "=", "internal")]):
            Loc.create({"name": "مخزن إنتاج التتبع", "usage": "internal"})
        finished = self.Product.create({"name": "وجبة تتبع", "tracking": "lot",
                                        "shelf_days": 5})
        component = self.Product.create({"name": "أرز تتبع"})
        Bom = registry.get("mrp.bom")
        bom = Bom.create({"name": "BOM تتبع", "product_id": finished})
        registry.get("mrp.bom.line").create(
            {"bom_id": bom, "product_id": component, "quantity": 2})
        MO = registry.get("mrp.production")
        mo = MO.create({"product_id": finished, "bom_id": bom, "quantity": 3})
        MO.action_confirm(mo)
        MO.action_done(mo)
        rec = MO.read(mo, load=False)[0]
        self.assertTrue(rec["lot_id"], "finished lot should be created on done")
        lot = self.Lot.read(rec["lot_id"], load=False)[0]
        self.assertTrue(lot["barcode"])
        exp = datetime.date.today() + datetime.timedelta(days=5)
        self.assertEqual(lot["expiration_date"], exp.isoformat())
        data = self.Lot.traceability(rec["lot_id"])
        self.assertEqual(len(data["produced_by"]), 1)
        self.assertEqual(data["produced_by"][0]["components"][0]["qty"], 6.0)


    def test_finished_requisition_delivery_to_branch(self):
        Loc = registry.get("stock.location")
        main_loc = Loc.create({"name": "مخزن رئيسي تسليم", "usage": "internal"})
        branch = registry.get("res.branch").create({"name": "فرع اختبار تسليم", "code": "TSTDEL"})
        wh = registry.get("stock.warehouse").create(
            {"name": "مستودع فرع التسليم", "code": "TSTD", "branch_id": branch})
        branch_loc = Loc.create({"name": "مخزن فرع التسليم", "usage": "internal",
                                 "warehouse_id": wh})
        finished = self.Product.create({"name": "منتج نهائي تسليم", "tracking": "lot"})
        component = self.Product.create({"name": "مكون تسليم"})
        bom = registry.get("mrp.bom").create({"name": "BOM تسليم", "product_id": finished})
        registry.get("mrp.bom.line").create(
            {"bom_id": bom, "product_id": component, "quantity": 1})
        Req = registry.get("stock.requisition")
        req = Req.create({"request_type": "finished", "branch_id": branch})
        registry.get("stock.requisition.line").create(
            {"requisition_id": req, "product_id": finished, "qty_needed": 4})
        Req.action_send(req)
        mos = Req.action_create_production(req)
        MO = registry.get("mrp.production")
        MO.action_confirm(mos[0])
        MO.action_done(mos[0])
        lot_id = MO.read(mos[0], load=False)[0]["lot_id"]
        self.assertTrue(lot_id)
        Quant = registry.get("stock.quant")
        def qty_at(loc):
            total = 0.0
            for q in Quant.search([("product_lot_id", "=", lot_id),
                                   ("location_id", "=", loc)]):
                total += Quant.read(q, load=False)[0]["quantity"] or 0
            return total
        self.assertEqual(qty_at(branch_loc), 0.0)
        total_main = 0.0
        for q in Quant.search([("product_lot_id", "=", lot_id)]):
            qr = Quant.read(q, load=False)[0]
            loc = Loc.read(qr["location_id"], load=False)[0]
            if loc.get("usage") == "internal" and qr["location_id"] != branch_loc:
                total_main += qr["quantity"] or 0
        self.assertEqual(total_main, 4.0, "finished lot should be produced at main first")
        # cannot close the requisition before shipping it to the branch
        with self.assertRaises(ValueError):
            Req.action_done(req)
        pk = Req.action_create_delivery(req)
        registry.get("stock.picking").action_done(pk)
        self.assertEqual(qty_at(branch_loc), 4.0, "branch should receive the lot")
        Req.action_done(req)
        self.assertEqual(Req.read(req, load=False)[0]["state"], "done")
    def test_branch_phone_receipt_counts_shortage_and_extra(self):
        Loc = registry.get("stock.location")
        Quant = registry.get("stock.quant")
        main_loc = Loc.create({"name": "مخزن رئيسي استلام فرع", "usage": "internal"})
        branch = registry.get("res.branch").create({"name": "فرع اختبار استلام", "code": "TSTRCV"})
        wh = registry.get("stock.warehouse").create(
            {"name": "مستودع فرع الاستلام", "code": "TSTR", "branch_id": branch})
        branch_loc = Loc.create({"name": "مخزن فرع الاستلام", "usage": "internal",
                                 "warehouse_id": wh})
        prod_a = self.Product.create({"name": "منتج استلام أ", "tracking": "lot"})
        prod_b = self.Product.create({"name": "منتج استلام ب"})
        prod_c = self.Product.create({"name": "منتج استلام ج"})
        prod_d = self.Product.create({"name": "منتج استلام د"})
        lot_a = self.Lot.create({"name": "LOT-RCV-A", "product_id": prod_a})
        Quant.create({"product_id": prod_a, "product_lot_id": lot_a,
                      "location_id": main_loc, "quantity": 10})
        Quant.create({"product_id": prod_b, "location_id": main_loc, "quantity": 5})
        Quant.create({"product_id": prod_c, "location_id": main_loc, "quantity": 7})

        def qty_at(pid, loc, lot=None):
            dom = [("product_id", "=", pid), ("location_id", "=", loc)]
            if lot:
                dom.append(("product_lot_id", "=", lot))
            total = 0.0
            for q in Quant.search(dom):
                total += Quant.read(q, load=False)[0]["quantity"] or 0
            return total

        Picking = registry.get("stock.picking")
        Move = registry.get("stock.move")
        pk = Picking.create({"picking_type": "internal", "branch_id": branch,
                             "location_id": main_loc, "location_dest_id": branch_loc})
        Move.create({"picking_id": pk, "product_id": prod_a, "product_lot_id": lot_a,
                     "product_uom_qty": 10, "location_id": main_loc,
                     "location_dest_id": branch_loc})
        Move.create({"picking_id": pk, "product_id": prod_b, "product_uom_qty": 5,
                     "location_id": main_loc, "location_dest_id": branch_loc})
        Move.create({"picking_id": pk, "product_id": prod_c, "product_uom_qty": 7,
                     "location_id": main_loc, "location_dest_id": branch_loc})
        Picking.action_confirm(pk)
        with self.assertRaises(ValueError):
            Picking.action_receive_confirm(
                pk, [{"product_id": prod_a, "lot_id": lot_a, "qty": -1}])
        result = Picking.action_receive_confirm(pk, [
            {"product_id": prod_a, "lot_id": lot_a, "qty": 6},
            {"product_id": prod_a, "lot_id": lot_a, "qty": 4},
            {"product_id": prod_b, "qty": 3},
            {"product_id": prod_d, "qty": 2},
        ])
        self.assertEqual(result["state"], "done")
        self.assertEqual(result["total_counted"], 15.0)
        self.assertEqual(result["extra_lines"], 1)
        short = dict((s["product_id"], s) for s in result["shortages"])
        self.assertEqual(short[prod_b]["missing"], 2.0)
        self.assertEqual(short[prod_c]["missing"], 7.0)
        self.assertEqual(qty_at(prod_a, branch_loc, lot_a), 10.0)
        self.assertEqual(qty_at(prod_b, branch_loc), 3.0)
        self.assertEqual(qty_at(prod_c, branch_loc), 0.0)
        self.assertEqual(qty_at(prod_d, branch_loc), 2.0)
        self.assertEqual(qty_at(prod_a, main_loc, lot_a), 0.0)
        self.assertEqual(qty_at(prod_b, main_loc), 2.0)
        self.assertEqual(qty_at(prod_c, main_loc), 7.0)
        with self.assertRaises(ValueError):
            Picking.action_receive_confirm(
                pk, [{"product_id": prod_b, "qty": 1}])
        other_loc = Loc.create({"name": "مخزن داخلي بلا فرع", "usage": "internal"})
        pk2 = Picking.create({"picking_type": "internal",
                              "location_id": main_loc, "location_dest_id": other_loc})
        Move.create({"picking_id": pk2, "product_id": prod_b, "product_uom_qty": 1,
                     "location_id": main_loc, "location_dest_id": other_loc})
        with self.assertRaises(ValueError):
            Picking.action_receive_confirm(pk2, [{"product_id": prod_b, "qty": 1}])

    def test_traceability_tolerates_deleted_picking(self):
        Loc = registry.get("stock.location")
        internal = Loc.create({"name": "مخزن يتيم التتبع", "usage": "internal"})
        supplier_loc = Loc.create({"name": "موقع مورد يتيم", "usage": "supplier"})
        p = self.Product.create({"name": "منتج يتيم التتبع", "tracking": "lot"})
        Picking = registry.get("stock.picking")
        Move = registry.get("stock.move")
        pk = Picking.create({"picking_type": "incoming", "location_id": supplier_loc,
                             "location_dest_id": internal})
        mid = Move.create({"picking_id": pk, "product_id": p, "product_uom_qty": 4,
                           "location_id": supplier_loc, "location_dest_id": internal})
        Picking.action_done(pk)
        lot_id = Move.read(mid, load=False)[0]["product_lot_id"]
        self.assertTrue(lot_id)
        Move.write(mid, {"picking_id": 999999})  # orphan: picking deleted upstream
        data = self.Lot.traceability(lot_id)  # must not raise IndexError
        self.assertEqual(len(data["moves"]), 1)
        self.assertEqual(data["moves"][0]["picking"], "")
        self.assertEqual(data["moves"][0]["qty"], 4.0)


if __name__ == "__main__":
    unittest.main()
