"""PyERP v14 feature tests (temp SQLite DB)."""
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


class V14Test(unittest.TestCase):
    def setUp(self):
        self.Partner = registry.get("res.partner")
        self.Product = registry.get("product.product")
        self.Picking = registry.get("stock.picking")
        self.Move = registry.get("stock.move")
        self.Lot = registry.get("stock.lot")
        self.Move0 = None
        self.partner = self.Partner.create({"name": "v14", "customer": True})

    def test_production_picking_type(self):
        pk = self.Picking.create({"picking_type": "production"})
        r = self.Picking.read([pk])[0]
        self.assertEqual(r["picking_type"], "production")
        self.assertTrue(str(r["name"]).startswith("ISS"))
        self.Picking.unlink([pk])

    def test_auto_lot_incoming(self):
        pk = self.Picking.create({"picking_type": "incoming", "partner_id": self.partner})
        name = self.Picking.read([pk])[0]["name"]
        mv = self.Move.create({"picking_id": pk, "product_id": 1, "product_uom_qty": 2})
        r = self.Move.read([mv])[0]
        self.assertTrue(r["product_lot_id"])
        self.assertEqual(self.Lot.read([r["product_lot_id"]])[0]["name"], name + "-1")
        self.assertTrue(r["expiration_date"])
        self.Picking.unlink([pk])

    def test_manual_dates(self):
        pk = self.Picking.create({"picking_type": "incoming", "partner_id": self.partner})
        mv = self.Move.create({"picking_id": pk, "product_id": 1, "product_uom_qty": 1,
                               "production_date": "2026-02-02", "expiration_date": "2026-12-31"})
        r = self.Move.read([mv])[0]
        self.assertEqual(r["production_date"], "2026-02-02")
        self.assertEqual(r["expiration_date"], "2026-12-31")
        self.Picking.unlink([pk])

    def test_uom_field(self):
        f = self.Move.fields_get()
        self.assertIn("uom_id", f)
        self.assertIn("expiration_date", f)
        self.assertEqual(f["expiration_date"]["string"], "تاريخ الانتهاء")

    def test_availability(self):
        q = registry.get("stock.quant")
        qty = q.create({"product_id": 1, "location_id": 1, "quantity": 7})
        self.assertAlmostEqual(self.Move.availability(1, None, 1), 7.0)
        q.unlink([qty])

    def test_invoice_numbering(self):
        am = registry.get("account.move")
        j = registry.get("account.journal").search([], limit=1)
        mv = am.create({"journal_id": j[0], "partner_id": self.partner})
        self.assertTrue(str(am.read([mv])[0]["name"]).startswith("INV/"))
        am.unlink([mv])

    def test_crm_pipeline(self):
        st = registry.get("crm.stage").create({"name": "test", "sequence": 99})
        lead = registry.get("crm.lead").create({"name": "lead", "partner_id": self.partner,
                                                "amount": 500, "stage_id": st})
        self.assertEqual(registry.get("crm.lead").read([lead])[0]["stage_id"], st)
        registry.get("crm.lead").action_won(lead)
        self.assertEqual(registry.get("crm.lead").read([lead])[0]["state"], "won")
        registry.get("crm.lead").unlink([lead])
        registry.get("crm.stage").unlink([st])

    def test_sale_delivery_invoice_chain(self):
        so = registry.get("sale.order").create({"partner_id": self.partner})
        registry.get("sale.order.line").create({"order_id": so, "product_id": 1,
                                                "product_uom_qty": 2, "price_unit": 10})
        registry.get("sale.order").action_confirm(so)
        dk = registry.get("sale.order").action_create_delivery(so)
        registry.get("stock.picking").action_done(dk)
        rec = registry.get("sale.order").read([so])[0]
        self.assertTrue(rec["invoice_id"])
        registry.get("sale.order").unlink([so])


if __name__ == "__main__":
    unittest.main()