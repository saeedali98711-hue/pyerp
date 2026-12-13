"""Operations linkage tests: main-warehouse routing, location-scoped
reservations, single-execution guards, branch propagation sale/purchase."""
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


class OperationsLinkageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.Product = registry.get("product.product")
        cls.Loc = registry.get("stock.location")
        cls.Quant = registry.get("stock.quant")
        cls.Picking = registry.get("stock.picking")
        cls.Move = registry.get("stock.move")

    def _loc(self, name):
        return self.Loc.create({"name": name, "usage": "internal"})

    def _qty(self, pid, loc, lot=None):
        dom = [("product_id", "=", pid), ("location_id", "=", loc)]
        if lot:
            dom.append(("product_lot_id", "=", lot))
        total = 0.0
        for q in self.Quant.search(dom):
            total += self.Quant.read(q, load=False)[0]["quantity"] or 0
        return total

    def _branch_with_loc(self, code, prefix):
        branch = registry.get("res.branch").create(
            {"name": prefix + " فرع", "code": code})
        wh = registry.get("stock.warehouse").create(
            {"name": prefix + " مستودع", "code": code, "branch_id": branch})
        loc = self.Loc.create({"name": prefix + " مخزن",
                               "usage": "internal", "warehouse_id": wh})
        return branch, wh, loc

    def test_main_location_is_not_a_branch_location(self):
        from modules.stock import _branch_location_id, _main_location_id
        branch, _wh, bloc = self._branch_with_loc("LNK1", "ربط1")
        self.assertEqual(_branch_location_id(branch), bloc)
        main_loc = _main_location_id()
        self.assertTrue(main_loc)
        self.assertNotEqual(main_loc, bloc)

    def test_reserve_and_done_only_at_move_location(self):
        from modules.stock import _main_location_id
        main_loc = _main_location_id()
        _b, _w, bloc = self._branch_with_loc("LNK2", "ربط2")
        prod = self.Product.create({"name": "منتج حجز موقع"})
        qm = self.Quant.create({"product_id": prod, "location_id": main_loc,
                                "quantity": 10})
        qb = self.Quant.create({"product_id": prod, "location_id": bloc,
                                "quantity": 10})
        pk = self.Picking.create({"picking_type": "internal",
                                  "location_id": main_loc,
                                  "location_dest_id": bloc})
        self.Move.create({"picking_id": pk, "product_id": prod,
                          "product_uom_qty": 6, "location_id": main_loc,
                          "location_dest_id": bloc})
        self.Picking.action_confirm(pk)
        self.assertEqual(self.Quant.read(qm, load=False)[0]["reserved"], 6.0)
        self.assertEqual(self.Quant.read(qb, load=False)[0]["reserved"] or 0, 0.0)
        self.Picking.action_done(pk)
        self.assertEqual(self._qty(prod, main_loc), 4.0)
        self.assertEqual(self._qty(prod, bloc), 16.0)
        self.assertEqual(self.Quant.read(qm, load=False)[0]["reserved"], 0.0)
        with self.assertRaises(ValueError):
            self.Picking.action_done(pk)
        mv_ids = self.Move.search([("picking_id", "=", pk)])
        mv = self.Move.read(mv_ids[0], load=False)[0]
        self.assertEqual(mv["quantity_done"], 6.0)

    def test_mrp_done_once_at_main_and_cost_posting_guards(self):
        from modules.stock import _main_location_id
        main_loc = _main_location_id()
        comp = self.Product.create({"name": "خامة ربط إنتاج"})
        self.Product.write(comp, {"avg_cost": 10.0, "standard_price": 10.0})
        self.Quant.create({"product_id": comp, "location_id": main_loc,
                           "quantity": 100})
        fin = self.Product.create({"name": "منتج ربط إنتاج", "tracking": "lot"})
        bom = registry.get("mrp.bom").create(
            {"name": "BOM ربط", "product_id": fin, "quantity": 1})
        registry.get("mrp.bom.line").create(
            {"bom_id": bom, "product_id": comp, "quantity": 2})
        branch, _w, _bloc = self._branch_with_loc("LNK3", "ربط3")
        mo = registry.get("mrp.production").create(
            {"product_id": fin, "bom_id": bom, "quantity": 3,
             "branch_id": branch})
        with self.assertRaises(ValueError):
            registry.get("cost.analysis").post_entry(mo)
        MO = registry.get("mrp.production")
        MO.action_confirm(mo)
        MO.action_done(mo)
        self.assertEqual(self._qty(comp, main_loc), 94.0)
        self.assertEqual(self._qty(fin, main_loc), 3.0)
        self.assertEqual(self.Product.read(fin, load=False)[0]["avg_cost"], 20.0)
        with self.assertRaises(ValueError):
            MO.action_done(mo)
        self.assertEqual(self._qty(fin, main_loc), 3.0)
        for code, name in (("1500", "مخزون"), ("5000", "تكلفة إنتاج")):
            if not registry.get("account.account").search([("code", "=", code)]):
                registry.get("account.account").create(
                    {"code": code, "name": name})
        if not registry.get("account.journal").search([("type", "=", "general")]):
            registry.get("account.journal").create(
                {"name": "عامة", "code": "GENX", "type": "general"})
        mv = registry.get("cost.analysis").post_entry(mo)
        rec = registry.get("account.move").read(mv, load=False)[0]
        self.assertEqual(rec["branch_id"], branch)
        with self.assertRaises(ValueError):
            registry.get("cost.analysis").post_entry(mo)

    def test_sale_delivery_from_branch_and_invoice_branch(self):
        from modules.stock import _main_location_id
        main_loc = _main_location_id()
        branch, _w, bloc = self._branch_with_loc("LNK4", "ربط4")
        prod = self.Product.create({"name": "منتج بيع فرع"})
        self.Quant.create({"product_id": prod, "location_id": bloc,
                           "quantity": 10})
        self.Quant.create({"product_id": prod, "location_id": main_loc,
                           "quantity": 10})
        partner = registry.get("res.partner").create({"name": "عميل ربط"})
        SO = registry.get("sale.order")
        so = SO.create({"partner_id": partner, "branch_id": branch})
        registry.get("sale.order.line").create(
            {"order_id": so, "product_id": prod, "product_uom_qty": 2,
             "price_unit": 10})
        SO.recompute(so)
        SO.action_confirm(so)
        order = SO.read(so, load=False)[0]
        pk = order["delivery_id"]
        self.assertTrue(pk)
        mv = self.Move.read(self.Move.search([("picking_id", "=", pk)])[0],
                            load=False)[0]
        self.assertEqual(mv["location_id"], bloc)
        self.Picking.action_done(pk)
        self.assertEqual(self._qty(prod, bloc), 8.0)
        self.assertEqual(self._qty(prod, main_loc), 10.0)
        order = SO.read(so, load=False)[0]
        self.assertTrue(order["invoice_id"])
        inv = registry.get("account.move").read(order["invoice_id"],
                                                load=False)[0]
        self.assertEqual(inv["branch_id"], branch)

    def test_purchase_receipt_defaults_to_main(self):
        from modules.stock import _main_location_id
        main_loc = _main_location_id()
        _b, _w, bloc = self._branch_with_loc("LNK5", "ربط5")
        prod = self.Product.create({"name": "خامة شراء ربط"})
        vendor = registry.get("res.partner").create(
            {"name": "مورد ربط", "supplier": True})
        PO = registry.get("purchase.order")
        po = PO.create({"partner_id": vendor})
        registry.get("purchase.order.line").create(
            {"order_id": po, "product_id": prod, "product_qty": 5,
             "price_unit": 3})
        PO.recompute(po)
        PO.action_confirm(po)
        order = PO.read(po, load=False)[0]
        pk = order["receipt_id"]
        mv = self.Move.read(self.Move.search([("picking_id", "=", pk)])[0],
                            load=False)[0]
        self.assertEqual(mv["location_dest_id"], main_loc)
        self.assertNotEqual(mv["location_dest_id"], bloc)
        self.Picking.action_done(pk)
        self.assertEqual(self._qty(prod, main_loc), 5.0)


if __name__ == "__main__":
    unittest.main()
