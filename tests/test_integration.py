"""Integration tests for PyERP (temp SQLite DB)."""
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


class IntegrationTest(unittest.TestCase):
    def _order(self, prefix, model, line_model, partner_name, product_name, qty):
        partner = registry.get("res.partner").create({"name": partner_name})
        product = registry.get("product.product").create(
            {"name": product_name, "sale_price": 50, "cost": 10})
        order = registry.get(model).create({"partner_id": partner})
        registry.get(line_model).create({"order_id": order, "product_id": product, "qty": qty})
        return order

    def test_sale_to_invoice(self):
        so = self._order("SO", "sale.order", "sale.order.line", "INT SOLE", "INT SP", 2)
        registry.get("sale.order").action_confirm(so)
        name = registry.get("sale.order").read(so, load=False)[0]["name"]
        picking = registry.get("stock.picking").search([("origin", "=", name)])
        self.assertTrue(picking, "no picking for %s" % name)
        registry.get("stock.picking").action_done(picking[0])
        inv = registry.get("account.move").search([("ref", "=", name)])
        self.assertTrue(inv, "delivery should create invoice")

    def test_purchase_to_bill(self):
        po = self._order("PO", "purchase.order", "purchase.order.line", "INT PO", "INT P2", 3)
        registry.get("purchase.order").action_confirm(po)
        name = registry.get("purchase.order").read(po, load=False)[0]["name"]
        picking = registry.get("stock.picking").search([("origin", "=", name)])
        self.assertTrue(picking, "no picking for %s" % name)
        registry.get("stock.picking").action_done(picking[0])
        bill = registry.get("account.move").search([("ref", "=", name)])
        self.assertTrue(bill, "receipt should create bill")

    def test_zatca_and_csv(self):
        partner = registry.get("res.partner").create({"name": "INT ZATCA"})
        inv = registry.get("account.move").create({"partner_id": partner, "amount_total": 100})
        registry.get("account.move").action_zatca_submit(inv)
        rec = registry.get("account.move").read(inv, load=False)[0]
        self.assertEqual(rec["zatca_status"], "submitted")
        self.assertTrue(rec["zatca_qr"])
        self.assertIn("INT ZATCA", registry.get("account.move").action_export_csv())

    def test_bank_statement_mt940(self):
        bank = registry.get("account.bank").create({"name": "INT BANK"})
        st = registry.get("account.bank.statement").create(
            {"name": "INT STMT", "bank_id": bank, "balance_start": 100})
        registry.get("account.bank.statement").action_parse_mt940(
            st, ":61:260101D1,50\n:61:260102C2,00")
        lines = registry.get("account.bank.statement.line").search([("statement_id", "=", st)])
        self.assertEqual(len(lines), 2, "lines: %s" % lines)
        stmt = registry.get("account.bank.statement").read(st, load=False)[0]
        self.assertAlmostEqual(stmt["balance_end"], 100.5)

    def test_recurring_due(self):
        partner = registry.get("res.partner").create({"name": "INT REC"})
        product = registry.get("product.product").create({"name": "INT P3", "sale_price": 5})
        registry.get("contract.recurring").create(
            {"name": "INT RECUR", "partner_id": partner, "product_id": product,
             "price": 5, "next_date": "2000-01-01"})
        self.assertGreaterEqual(registry.get("contract.recurring").action_run_due(), 1)


if __name__ == "__main__":
    unittest.main()