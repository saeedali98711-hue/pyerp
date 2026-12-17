"""اختبارات استلام التوريدات في المخزن (الحركة):
- استلام خامات أولية من موردين (pick type incoming) للمخزن الرئيسي.
- استلام مرتجع من فرع (pick type internal من فرع إلى الرئيسي) للمخزن الرئيسي.
"""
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


class StockReceiveTest(unittest.TestCase):
    def _ids(self, model, domain=None):
        M = registry.get(model)
        return M.search(domain or [], limit=1)

    def test_receive_supplier_incoming_raw_materials(self):
        Prod = registry.get("product.product")
        Quant = registry.get("stock.quant")
        Loc = registry.get("stock.location")
        Picking = registry.get("stock.picking")
        Move = registry.get("stock.move")

        main_loc = Loc.search([("usage", "=", "internal")], limit=1)[0]
        supplier_loc = Loc.search([("usage", "=", "supplier")], limit=1)
        if not supplier_loc:
            supplier_loc = Loc.create({"name": "مورد توريد", "usage": "supplier"})
        else:
            supplier_loc = supplier_loc[0]

        rice = Prod.create({"name": "أرز مصري", "tracking": "lot"})
        # sublot for supplier lot
        Lot = registry.get("stock.lot")
        lot = Lot.create({"name": "LOT-RICE-001", "product_id": rice})

        pk = Picking.create({
            "picking_type": "incoming",
            "partner_id": None,
            "location_id": supplier_loc,
            "location_dest_id": main_loc,
            "origin": "PO/2026/0001",
        })
        Move.create({
            "picking_id": pk, "product_id": rice, "product_lot_id": lot,
            "product_uom_qty": 100.0, "location_id": supplier_loc,
            "location_dest_id": main_loc, "name": "استلام أرز من مورد",
            "state": "draft",
        })
        Picking.action_confirm(pk)
        self.assertEqual(Picking.read(pk, load=False)[0]["state"], "ready")

        # receive by scanning the full expected qty
        Picking.action_receive_confirm(pk, [{"product_id": rice, "lot_id": lot, "qty": 100.0}])
        p = Picking.read(pk, load=False)[0]
        self.assertEqual(p["state"], "done")
        # quant at main location for the lot
        q = Quant.search([("product_id", "=", rice), ("location_id", "=", main_loc), ("product_lot_id", "=", lot)], limit=1)
        self.assertTrue(q, "يجب إنشاء quantify للمخزون المستلم في المخزن الرئيسي")
        qr = Quant.read(q[0], load=False)[0]
        self.assertAlmostEqual(qr["quantity"], 100.0)

    def test_receive_branch_return_to_main(self):
        Prod = registry.get("product.product")
        Quant = registry.get("stock.quant")
        Loc = registry.get("stock.location")
        Wh = registry.get("stock.warehouse")
        Br = registry.get("res.branch")
        Picking = registry.get("stock.picking")
        Move = registry.get("stock.move")

        branch = Br.search([], limit=1)[0]
        wh = Wh.search([("branch_id", "=", branch)], limit=1)
        wh = wh[0] if wh else Wh.create({"name": "مستودع فرع اختبار", "code": "WH-TEST", "branch_id": branch})
        branch_loc = Loc.search([("warehouse_id", "=", wh), ("usage", "=", "internal")], limit=1)
        branch_loc = branch_loc[0] if branch_loc else Loc.create({"name": "موقع الفرع", "warehouse_id": wh, "usage": "internal"})
        main_locs = Loc.search([("usage", "=", "internal"), ("warehouse_id", "!=", wh)], limit=1)
        main_loc = main_locs[0] if main_locs else Loc.search([("usage", "=", "internal")], limit=1)[0]

        oil = Prod.create({"name": "زيت طعام", "tracking": "lot"})
        Lot = registry.get("stock.lot")
        lot = Lot.create({"name": "LOT-OIL-RET", "product_id": oil})
        # oil exists at branch loc (was delivered earlier)
        Quant.create({"product_id": oil, "product_lot_id": lot, "location_id": branch_loc, "quantity": 50.0})

        # reverse internal picking: branch -> main (return)
        pk = Picking.create({
            "picking_type": "internal",
            "branch_id": branch,
            "location_id": branch_loc,
            "location_dest_id": main_loc,
            "origin": "REQ/RET/0001",
        })
        Move.create({
            "picking_id": pk, "product_id": oil, "product_lot_id": lot,
            "product_uom_qty": 20.0, "location_id": branch_loc,
            "location_dest_id": main_loc, "name": "مرتجع زيت من فرع",
            "state": "draft",
        })
        Picking.action_confirm(pk)
        self.assertEqual(Picking.read(pk, load=False)[0]["state"], "ready")

        # main warehouse receives the branch return
        Picking.action_receive_confirm(pk, [{"product_id": oil, "lot_id": lot, "qty": 20.0}])
        p = Picking.read(pk, load=False)[0]
        self.assertEqual(p["state"], "done")
        # branch loc qty reduced
        qb = Quant.search([("product_id", "=", oil), ("location_id", "=", branch_loc), ("product_lot_id", "=", lot)], limit=1)
        qbr = Quant.read(qb[0], load=False)[0] if qb else {"quantity": 0}
        self.assertAlmostEqual(qbr["quantity"], 30.0, msg="يجب خصم المرتجع من مخزن الفرع")
        # main loc qty increased
        qm = Quant.search([("product_id", "=", oil), ("location_id", "=", main_loc), ("product_lot_id", "=", lot)], limit=1)
        self.assertTrue(qm, "يجب إضافة المرتجع لمخزن الرئيسي")
        qmr = Quant.read(qm[0], load=False)[0]
        self.assertAlmostEqual(qmr["quantity"], 20.0)

    def test_reject_wrong_picking_type(self):
        Picking = registry.get("stock.picking")
        Loc = registry.get("stock.location")
        Prod = registry.get("product.product")
        Move = registry.get("stock.move")
        main_loc = Loc.search([("usage", "=", "internal")], limit=1)[0]
        prod = Prod.create({"name": "صنجرد اختبار"})
        pk = Picking.create({
            "picking_type": "production",
            "location_id": main_loc, "location_dest_id": main_loc,
        })
        Move.create({"picking_id": pk, "product_id": prod, "product_uom_qty": 5,
                     "location_id": main_loc, "location_dest_id": main_loc})
        with self.assertRaises(ValueError):
            Picking.action_receive_confirm(pk, [{"product_id": prod, "qty": 5}])


if __name__ == "__main__":
    unittest.main()
