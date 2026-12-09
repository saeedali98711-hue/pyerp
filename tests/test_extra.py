"""Extra PyERP tests (temp SQLite DB)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import erp.db as db
from erp import loader
from erp.orm import registry
from erp import api


def setUpModule():
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    db.bootstrap_db(path)
    loader.load_modules()
    loader.create_all_tables()


class ExtraTest(unittest.TestCase):
    def setUp(self):
        self.User = registry.get("res.users")
        self.Partner = registry.get("res.partner")
        self.Product = registry.get("product.product")
        self.Picking = registry.get("stock.picking")
        self.Move = registry.get("stock.move")

    def test_totp(self):
        secret = self.User.totp_provision(1)
        code = self.User.totp_now(secret)
        self.assertTrue(self.User.totp_verify(secret, code))
        self.assertFalse(self.User.totp_verify(secret, "000000"))
        self.User.write(1, {"totp_enabled": False})

    def test_password_hash(self):
        h = self.User.hash_password("x")
        self.assertTrue(self.User.check_password(h, "x"))
        self.assertFalse(self.User.check_password(h, "y"))

    def test_fifo_method(self):
        f = self.Product.fields_get()
        self.assertIn("fifo", [x[0] for x in f["costing_method"]["selection"]])

    def test_crm_stage(self):
        st = registry.get("crm.stage")
        self.assertTrue(st.search_count([]) >= 1)

    def test_picking_types(self):
        f = self.Picking.fields_get()
        types = [x[0] for x in f["picking_type"]["selection"]]
        for t in ("incoming", "outgoing", "internal", "production"):
            self.assertIn(t, types)

    def test_move_fields(self):
        f = self.Move.fields_get()
        for n in ("uom_id", "production_date", "expiration_date", "product_lot_id"):
            self.assertIn(n, f)

    def test_availability_empty(self):
        self.assertEqual(self.Move.availability(None), 0.0)

    def test_invoice_prefix(self):
        am = registry.get("account.move")
        j = registry.get("account.journal").search([], limit=1)
        mv = am.create({"journal_id": j[0], "partner_id": 1})
        self.assertTrue(am.read([mv])[0]["name"].startswith("INV/"))
        am.unlink([mv])

    def test_partner_contact(self):
        p = self.Partner.create({"name": "c", "phone": "0100", "email": "a@b.c",
                                 "customer": True})
        r = self.Partner.read([p])[0]
        self.assertEqual(r["phone"], "0100")
        self.Partner.unlink([p])

    def test_company_currency(self):
        self.assertTrue(registry.get("res.company").search_count([]) >= 1)
        self.assertTrue(registry.get("res.currency").search_count([]) >= 1)

    def test_audit_entry(self):
        self.assertGreaterEqual(registry.get("audit.log").search_count([]), 0)

    def test_user_groups(self):
        g = registry.get("res.groups").search([], limit=1)
        self.assertTrue(g)

    def test_product_uom(self):
        self.assertTrue(registry.get("product.uom").search_count([]) >= 1)

    def test_stock_location_usage(self):
        loc = registry.get("stock.location")
        self.assertTrue(loc.search_count([("usage", "=", "internal")]) >= 1)


if __name__ == "__main__":
    unittest.main()
