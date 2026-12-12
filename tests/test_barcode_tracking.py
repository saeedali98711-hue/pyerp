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


if __name__ == "__main__":
    unittest.main()
