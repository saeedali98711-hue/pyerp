"""P1 accounting tests (temp SQLite DB): fiscal position, ZATCA TLV,
sale/purchase credit notes, purchase 3-way match, stock reservation
release, and mrp cost posting."""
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


def _acc(code):
    found = registry.get("account.account").search([("code", "=", code)], limit=1)
    return found[0] if found else None


def _move_lines(move_id):
    Line = registry.get("account.move.line")
    return Line.read(Line.search([("move_id", "=", move_id)]), load=False)


def _assert_balanced(testcase, move_id):
    lines = _move_lines(move_id)
    deb = round(sum(l["debit"] or 0 for l in lines), 2)
    cred = round(sum(l["credit"] or 0 for l in lines), 2)
    testcase.assertEqual(deb, cred, "move %s unbalanced: %s != %s" % (move_id, deb, cred))
    testcase.assertGreater(deb, 0)
    return lines


def _partner(name, **kw):
    vals = {"name": name}
    vals.update(kw)
    return registry.get("res.partner").create(vals)


def _product(name, **kw):
    vals = {"name": name}
    vals.update(kw)
    return registry.get("product.product").create(vals)


class P1FiscalAndZatcaTest(unittest.TestCase):
    def test_zatca_tlv_tags(self):
        comp_id = registry.get("res.company").search([], limit=1)[0]
        registry.get("res.company").write(
            comp_id, {"name": "P1 Seller Co", "vat": "300123456700003"})
        partner = _partner("P1 ZATCA Buyer")
        journal = registry.get("account.journal").search(
            [("type", "=", "sale")], limit=1)[0]
        mv = registry.get("account.move").create({
            "journal_id": journal, "partner_id": partner, "state": "posted",
            "move_type": "out_invoice", "date": "2026-01-15"})
        Line = registry.get("account.move.line")
        Line.create({"move_id": mv, "account_id": _acc("1200"), "debit": 115.0})
        Line.create({"move_id": mv, "account_id": _acc("4000"), "credit": 100.0})
        Line.create({"move_id": mv, "account_id": _acc("2100"), "credit": 15.0})
        registry.get("account.move").action_zatca(mv)
        qr = registry.get("account.move").read(mv, load=False)[0]["zatca_qr"]
        tags = registry.get("account.move").zatca_decode(qr)
        self.assertEqual(tags.get(1), "P1 Seller Co")
        self.assertEqual(tags.get(2), "300123456700003")
        self.assertTrue(tags.get(3, "").startswith("2026-01-15T"))
        self.assertEqual(tags.get(4), "115.00")
        self.assertEqual(tags.get(5), "15.00")

    def test_general_ledger_tolerates_missing_partner(self):
        journal = registry.get("account.journal").search(
            [("type", "=", "sale")], limit=1)[0]
        mv = registry.get("account.move").create({
            "journal_id": journal, "state": "posted",
            "move_type": "out_invoice", "date": "2026-02-01"})
        Line = registry.get("account.move.line")
        Line.create({"move_id": mv, "account_id": _acc("1200"), "debit": 50.0,
                     "partner_id": 999999})  # orphan: partner deleted upstream
        Line.create({"move_id": mv, "account_id": _acc("4000"), "credit": 50.0})
        rows = registry.get("account.report").general_ledger()  # must not raise IndexError
        gl = [r for r in rows if r["debit"] == 50.0]
        self.assertTrue(gl)
        self.assertEqual(gl[0]["partner"], "")

    def test_fiscal_position_maps_tax_and_account_on_sale_invoice(self):
        Tax = registry.get("account.tax")
        src = Tax.create({"name": "P1 SRC 15%", "amount": 15.0, "type": "percent",
                          "account_id": _acc("2100")})
        dest = Tax.create({"name": "P1 DST 5%", "amount": 5.0, "type": "percent",
                           "account_id": _acc("2100")})
        alt_income = registry.get("account.account").create(
            {"code": "P1INC", "name": "P1 Alt Income", "user_type": "income"})
        FP = registry.get("account.fiscal.position")
        pos = FP.create({"name": "P1 Export Position"})
        registry.get("account.fiscal.position.tax").create(
            {"position_id": pos, "tax_src_id": src, "tax_dest_id": dest})
        registry.get("account.fiscal.position.account").create(
            {"position_id": pos, "account_src_id": _acc("4000"),
             "account_dest_id": alt_income})
        partner = _partner("P1 Export Customer", fiscal_position_id=pos)
        product = _product("P1 FPS Prod", sale_price=200)
        order = registry.get("sale.order").create({"partner_id": partner})
        line = registry.get("sale.order.line").create({
            "order_id": order, "product_id": product, "product_uom_qty": 1,
            "price_unit": 200.0, "tax_id": src})
        registry.get("sale.order").recompute(order)
        ln = registry.get("sale.order.line").read(line, load=False)[0]
        self.assertAlmostEqual(ln["price_tax"], 10.0)  # 5% mapped, not 15%
        registry.get("sale.order").action_confirm(order)
        inv = registry.get("sale.order").action_create_invoice(order)
        mv = registry.get("account.move").read(inv, load=False)[0]
        self.assertEqual(mv["move_type"], "out_invoice")
        self.assertAlmostEqual(mv["amount_total"], 210.0)
        lines = _assert_balanced(self, inv)
        income_lines = [l for l in lines if l["credit"] and l["account_id"] == alt_income]
        self.assertEqual(len(income_lines), 1)
        self.assertAlmostEqual(income_lines[0]["credit"], 200.0)
        tax_lines = [l for l in lines if l["name"] == "ضريبة"]
        self.assertEqual(len(tax_lines), 1)
        self.assertAlmostEqual(tax_lines[0]["credit"], 10.0)


class P1CreditNotesTest(unittest.TestCase):
    def _confirmed_sale(self, name, qty, price):
        partner = _partner(name + " Cust")
        product = _product(name + " Prod", sale_price=price)
        order = registry.get("sale.order").create({"partner_id": partner})
        line = registry.get("sale.order.line").create({
            "order_id": order, "product_id": product,
            "product_uom_qty": qty, "price_unit": price})
        registry.get("sale.order").recompute(order)
        registry.get("sale.order").action_confirm(order)
        return partner, order, line

    def test_sale_partial_credit_note(self):
        partner, order, line = self._confirmed_sale("P1 SCN", 4, 100.0)
        inv = registry.get("sale.order").action_create_invoice(order)
        self.assertAlmostEqual(
            registry.get("account.move").read(inv, load=False)[0]["amount_total"], 400.0)
        note = registry.get("sale.order").action_create_credit_note(order, {line: 1})
        mv = registry.get("account.move").read(note, load=False)[0]
        self.assertEqual(mv["move_type"], "out_refund")
        self.assertEqual(mv["state"], "posted")
        self.assertEqual(mv["reversed_entry_id"], inv)
        self.assertAlmostEqual(mv["amount_total"], 100.0)
        self.assertAlmostEqual(mv["amount_total_signed"], -100.0)
        _assert_balanced(self, note)
        ln = registry.get("sale.order.line").read(line, load=False)[0]
        self.assertAlmostEqual(ln["qty_invoiced"], 3.0)
        prec = registry.get("res.partner").read(partner, load=False)[0]
        self.assertAlmostEqual(prec["balance"], 300.0)

    def test_purchase_three_way_partial_bills_and_credit_note(self):
        partner = _partner("P1 PO Vendor", supplier=True)
        product = _product("P1 PO Prod", sale_price=10)
        tax = registry.get("account.tax").create(
            {"name": "P1 PO TAX 15%", "amount": 15.0, "type": "percent"})
        order = registry.get("purchase.order").create({"partner_id": partner})
        line = registry.get("purchase.order.line").create({
            "order_id": order, "product_id": product, "product_qty": 10,
            "price_unit": 10.0, "tax_id": tax})
        registry.get("purchase.order").action_confirm(order)
        # nothing received yet: billing must be refused (3-way match)
        with self.assertRaises(Exception):
            registry.get("purchase.order").action_create_bill(order)
        Line = registry.get("purchase.order.line")
        Line.write(line, {"qty_received": 4.0})
        bill1 = registry.get("purchase.order").action_create_bill(order)
        mv1 = registry.get("account.move").read(bill1, load=False)[0]
        self.assertEqual(mv1["move_type"], "in_invoice")
        self.assertAlmostEqual(mv1["amount_total"], 46.0)  # 40 + 15% tax
        _assert_balanced(self, bill1)
        self.assertAlmostEqual(Line.read(line, load=False)[0]["qty_billed"], 4.0)
        with self.assertRaises(Exception):
            registry.get("purchase.order").action_create_bill(order)
        Line.write(line, {"qty_received": 10.0})
        bill2 = registry.get("purchase.order").action_create_bill(order, {line: 3})
        self.assertNotEqual(bill1, bill2)
        self.assertAlmostEqual(Line.read(line, load=False)[0]["qty_billed"], 7.0)
        self.assertEqual(
            registry.get("purchase.order").read(order, load=False)[0]["state"], "purchase")
        note = registry.get("purchase.order").action_create_credit_note(order, {line: 2})
        nmv = registry.get("account.move").read(note, load=False)[0]
        self.assertEqual(nmv["move_type"], "in_refund")
        self.assertEqual(nmv["reversed_entry_id"], bill2)
        self.assertAlmostEqual(nmv["amount_total"], 23.0)  # 20 + 15% tax
        _assert_balanced(self, note)
        self.assertAlmostEqual(Line.read(line, load=False)[0]["qty_billed"], 5.0)


class P1StockAndMrpTest(unittest.TestCase):
    def _internal(self):
        loc = registry.get("stock.location").search(
            [("usage", "=", "internal")], limit=1)
        return loc[0] if loc else 1

    def _reserved_of(self, quant_id):
        return registry.get("stock.quant").read(quant_id, load=False)[0]["reserved"] or 0

    def test_reserved_released_on_done_and_cancel(self):
        Quant = registry.get("stock.quant")
        Picking = registry.get("stock.picking")
        Move = registry.get("stock.move")
        # done path
        p1 = _product("P1 STK Done Prod")
        q1 = Quant.create({"product_id": p1, "location_id": self._internal(),
                           "quantity": 10})
        pk1 = Picking.create({"picking_type": "outgoing"})
        Move.create({"picking_id": pk1, "product_id": p1, "product_uom_qty": 4,
                     "location_id": self._internal()})
        Picking.action_reserve(pk1)
        self.assertAlmostEqual(self._reserved_of(q1), 4.0)
        Picking.action_done(pk1)
        rec = Quant.read(q1, load=False)[0]
        self.assertAlmostEqual(rec["quantity"], 6.0)
        self.assertAlmostEqual(rec["reserved"], 0.0)
        # cancel path
        p2 = _product("P1 STK Cancel Prod")
        q2 = Quant.create({"product_id": p2, "location_id": self._internal(),
                           "quantity": 5})
        pk2 = Picking.create({"picking_type": "outgoing"})
        Move.create({"picking_id": pk2, "product_id": p2, "product_uom_qty": 3,
                     "location_id": self._internal()})
        Picking.action_reserve(pk2)
        self.assertAlmostEqual(self._reserved_of(q2), 3.0)
        Picking.action_cancel(pk2)
        self.assertAlmostEqual(self._reserved_of(q2), 0.0)

    def test_mrp_cost_post_entry_balanced(self):
        finished = _product("P1 MRP Finished")
        component = _product("P1 MRP Component", standard_price=25.0, avg_cost=25.0)
        mo = registry.get("mrp.production").create(
            {"product_id": finished, "quantity": 2})
        registry.get("mrp.production.line").create(
            {"production_id": mo, "product_id": component, "quantity": 4})
        with self.assertRaises(ValueError):
            registry.get("cost.analysis").post_entry(mo)
        registry.get("mrp.production").action_done(mo)
        mv_id = registry.get("cost.analysis").post_entry(mo)
        with self.assertRaises(ValueError):
            registry.get("cost.analysis").post_entry(mo)
        mv = registry.get("account.move").read(mv_id, load=False)[0]
        self.assertEqual(mv["state"], "posted")
        self.assertAlmostEqual(mv["amount_total"], 100.0)  # 4 x 25 material
        lines = _assert_balanced(self, mv_id)
        self.assertEqual({l["account_id"] for l in lines},
                         {_acc("1500"), _acc("5000")})


if __name__ == "__main__":
    unittest.main()
