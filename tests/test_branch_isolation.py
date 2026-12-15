"""Branch isolation tests: branch A user must never see or act on branch B
orders/invoices/POS/supply. Temp SQLite DB, in-process api.call_kw."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import erp.db as db
from erp import api, loader
from erp.orm import registry


def setUpModule():
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    db.bootstrap_db(path)
    loader.load_modules()
    loader.create_all_tables()


class BranchIsolationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.R = registry.get
        R = cls.R
        Branch = R("res.branch"); WH = R("stock.warehouse"); Loc = R("stock.location")
        cls.bA = Branch.create({"name": "فرع A عزل", "code": "ISOBA"})
        cls.bB = Branch.create({"name": "فرع B عزل", "code": "ISOBB"})
        whA = WH.create({"name": "مستودع A", "code": "IWH A".replace(" ", ""), "branch_id": cls.bA})
        whB = WH.create({"name": "مستودع B", "code": "IWHB", "branch_id": cls.bB})
        cls.locA = Loc.create({"name": "مخزن A", "usage": "internal", "warehouse_id": whA})
        cls.locB = Loc.create({"name": "مخزن B", "usage": "internal", "warehouse_id": whB})
        from modules.stock import _main_location_id
        cls.main_loc = _main_location_id()

        access = {}
        for m in ("sale.order", "sale.order.line", "purchase.order", "purchase.order.line",
                  "pos.session", "pos.order", "pos.order.line", "pos.payment", "pos.config",
                  "stock.picking", "stock.move", "stock.quant", "stock.requisition",
                  "stock.requisition.line", "stock.inventory", "stock.inventory.line",
                  "account.move", "account.move.line", "account.report", "stock.lot",
                  "product.product", "res.partner"):
            access[m] = {"read": True, "write": True, "create": True, "unlink": True}
        gid = R("res.groups").create({"name": "عزل فرع group", "menu_access": "pos",
                                      "model_access": json.dumps(access)})
        User = R("res.users")
        cls.uA = User.create({"name": "عزل A", "login": "iso_a", "password": "Probe@12345",
                              "branch_id": cls.bA, "groups": [gid]})
        cls.uB = User.create({"name": "عزل B", "login": "iso_b", "password": "Probe@12345",
                              "branch_id": cls.bB, "groups": [gid]})
        cls.sessA = {"user_id": cls.uA, "login": "iso_a", "exp": 9999999999}
        cls.sessAdmin = {"user_id": 1, "login": "admin", "exp": 9999999999}

        cls.partner = R("res.partner").create(
            {"name": "شريك عزل", "customer": True, "supplier": True})
        cls.prod = 1
        SO = R("sale.order"); SOL = R("sale.order.line")
        cls.soA = SO.create({"partner_id": cls.partner, "branch_id": cls.bA})
        SOL.create({"order_id": cls.soA, "product_id": cls.prod,
                    "product_uom_qty": 2, "price_unit": 50})
        cls.soB = SO.create({"partner_id": cls.partner, "branch_id": cls.bB})
        cls.lineB = SOL.create({"order_id": cls.soB, "product_id": cls.prod,
                                "product_uom_qty": 3, "price_unit": 70})
        SO.action_confirm(cls.soA)
        SO.action_confirm(cls.soB)
        cls.amtA = SO.read([cls.soA], load=False)[0].get("amount_total") or 0

        PO = R("purchase.order"); POL = R("purchase.order.line")
        cls.poB = PO.create({"partner_id": cls.partner, "branch_id": cls.bB})
        POL.create({"order_id": cls.poB, "product_id": cls.prod,
                    "product_qty": 1, "price_unit": 10})

        cfg = R("pos.config").create({"name": "نقطة عزل"})
        cls.sessPosA = R("pos.session").create(
            {"config_id": cfg, "branch_id": cls.bA, "user_id": cls.uA})
        cls.sessPosB = R("pos.session").create(
            {"config_id": cfg, "branch_id": cls.bB, "user_id": cls.uB})
        PosO = R("pos.order")
        cls.posA = PosO.create({"session_id": cls.sessPosA, "partner_id": cls.partner})
        R("pos.order.line").create({"order_id": cls.posA, "product_id": cls.prod,
                                    "qty": 1, "price_unit": 30})
        cls.posB = PosO.create({"session_id": cls.sessPosB, "partner_id": cls.partner})
        R("pos.order.line").create({"order_id": cls.posB, "product_id": cls.prod,
                                    "qty": 1, "price_unit": 40})
        PosO.write([cls.posB], {"state": "done"})

        jr = R("account.journal").search([], limit=1)[0]
        acc = R("account.account").search([], limit=1)[0]
        AM = R("account.move")
        cls.mvA = AM.create({"journal_id": jr, "partner_id": cls.partner,
                             "branch_id": cls.bA})
        R("account.move.line").create({"move_id": cls.mvA, "account_id": acc, "debit": 100})
        cls.mvB = AM.create({"journal_id": jr, "partner_id": cls.partner,
                             "branch_id": cls.bB})
        cls.mvLineB = R("account.move.line").create(
            {"move_id": cls.mvB, "account_id": acc, "debit": 777})

        Pk = R("stock.picking"); Mv = R("stock.move"); Quant = R("stock.quant")
        Quant.create({"product_id": cls.prod, "location_id": cls.main_loc, "quantity": 100})
        Quant.create({"product_id": cls.prod, "location_id": cls.locA, "quantity": 11})
        Quant.create({"product_id": cls.prod, "location_id": cls.locB, "quantity": 22})
        cls.pkA = Pk.create({"picking_type": "internal", "branch_id": cls.bA,
                             "location_id": cls.main_loc, "location_dest_id": cls.locA})
        Mv.create({"picking_id": cls.pkA, "product_id": cls.prod, "product_uom_qty": 5,
                   "location_id": cls.main_loc, "location_dest_id": cls.locA})
        Pk.action_confirm(cls.pkA)
        cls.pkB = Pk.create({"picking_type": "internal", "branch_id": cls.bB,
                             "location_id": cls.main_loc, "location_dest_id": cls.locB})
        cls.mvPkB = Mv.create({"picking_id": cls.pkB, "product_id": cls.prod,
                               "product_uom_qty": 6, "location_id": cls.main_loc,
                               "location_dest_id": cls.locB})
        Pk.action_confirm(cls.pkB)
        Pk.write([cls.pkB], {"state": "done"})

        Req = R("stock.requisition")
        cls.reqA = Req.create({"branch_id": cls.bA})
        R("stock.requisition.line").create(
            {"requisition_id": cls.reqA, "product_id": cls.prod, "qty_needed": 1})
        cls.reqB = Req.create({"branch_id": cls.bB})
        R("stock.requisition.line").create(
            {"requisition_id": cls.reqB, "product_id": cls.prod, "qty_needed": 1})

    def call(self, model, method, args=None, kwargs=None):
        try:
            return api.call_kw(model, method, args or [], kwargs or {}, self.sessA)
        except api.ApiError as e:
            return {"__error__": e.message, "code": e.code}
        except Exception as e:
            return {"__error__": "%s: %s" % (type(e).__name__, e)}

    def test_orders_isolated(self):
        R = self.R
        ids = self.call("sale.order", "search", [[]])
        self.assertIn(self.soA, ids)
        self.assertNotIn(self.soB, ids)
        self.assertEqual(self.call("sale.order", "read", [[self.soB]]), [])
        self.call("sale.order", "write", [[self.soB], {"client_order_ref": "HACKED"}])
        self.assertNotEqual(
            R("sale.order").read([self.soB], load=False)[0].get("client_order_ref"), "HACKED")
        # explicit foreign branch on create is forced to own branch
        nid = self.call("sale.order", "create",
                        [{"partner_id": self.partner, "branch_id": self.bB}])
        self.assertEqual(R("sale.order").read([nid], load=False)[0].get("branch_id"), self.bA)
        # branch_id tamper on write is stripped
        self.call("sale.order", "write", [[self.soA], {"branch_id": self.bB}])
        self.assertEqual(R("sale.order").read([self.soA], load=False)[0].get("branch_id"), self.bA)
        # custom action on foreign order
        cnt_before = R("account.move").search_count([("branch_id", "=", self.bB)])
        inv = self.call("sale.order", "action_create_invoice", [self.soB])
        self.assertFalse(isinstance(inv, int))
        self.assertEqual(R("account.move").search_count([("branch_id", "=", self.bB)]),
                         cnt_before)
        # lines follow parent branch
        self.assertEqual(self.call("sale.order.line", "read", [[self.lineB]]), [])
        self.assertEqual(self.call("sale.order.line", "search",
                                   [[["order_id", "=", self.soB]]]), [])
        self.assertEqual(self.call("purchase.order", "read", [[self.poB]]), [])

    def test_pos_and_accounting_isolated(self):
        R = self.R
        self.assertEqual(self.call("pos.order", "read", [[self.posB]]), [])
        self.call("pos.session", "action_close", [self.sessPosB])
        self.assertNotEqual(
            R("pos.session").read([self.sessPosB], load=False)[0].get("state"), "closed")
        ref = self.call("pos.order", "action_refund", [self.posB])
        self.assertFalse(isinstance(ref, int))
        self.assertEqual(self.call("pos.order.line", "search",
                                   [[["order_id", "=", self.posB]]]), [])
        self.assertEqual(self.call("account.move", "read", [[self.mvB]]), [])
        self.assertEqual(self.call("account.move.line", "read", [[self.mvLineB]]), [])

    def test_supply_isolated(self):
        R = self.R
        pkids = self.call("stock.picking", "search", [[["picking_type", "=", "internal"]]])
        self.assertNotIn(self.pkB, pkids or [])
        self.assertEqual(self.call("stock.picking", "read", [[self.pkB]]), [])
        rcv = self.call("stock.picking", "action_receive_confirm",
                        [self.pkB, [{"product_id": self.prod, "qty": 1}]])
        self.assertIn("__error__", rcv)
        ret = self.call("stock.picking", "action_return_to_main",
                        [self.pkB, [{"product_id": self.prod, "qty": 1}], "اختبار"])
        self.assertIn("__error__", ret)
        self.assertEqual(self.call("stock.move", "search",
                                   [[["picking_id", "=", self.pkB]]]), [])
        self.assertEqual(self.call("stock.move", "read", [[self.mvPkB]]), [])
        qids = self.call("stock.quant", "search", [[["product_id", "=", self.prod]]])
        qrecs = R("stock.quant").read(qids, load=False) if qids else []
        self.assertTrue(qrecs)
        self.assertTrue(all(q["location_id"] == self.locA for q in qrecs))
        self.assertEqual(self.call("stock.requisition", "read", [[self.reqB]]), [])
        nreq = self.call("stock.requisition", "create", [{"branch_id": self.bB}])
        self.assertEqual(
            R("stock.requisition").read([nreq], load=False)[0].get("branch_id"), self.bA)
        self.call("stock.requisition", "action_send", [self.reqB])
        self.assertEqual(R("stock.requisition").read([self.reqB], load=False)[0].get("state"),
                         "draft")

    def test_aggregates_scoped(self):
        home = self.call("account.report", "home", [])
        self.assertEqual((home.get("kpi") or {}).get("sales"), round(self.amtA, 2))
        an = self.call("account.report", "analytics", [30])
        self.assertEqual(an.get("current_total"), round(self.amtA, 2))
        bb = self.call("account.report", "by_branch", [])
        self.assertEqual(len(bb), 1)
        self.assertIn("A", str(bb[0].get("الفرع")))

    def test_report_render_foreign_blocked(self):
        if not self.R("ir.qweb").search([["key", "=", "account.report_invoice"]]):
            self.skipTest("no invoice template seeded")
        with self.assertRaises(Exception):
            api._report_render("account.report_invoice", [self.mvB], self.sessA)

    def test_own_branch_actions_still_work(self):
        R = self.R
        # own invoice creation works
        inv = self.call("sale.order", "action_create_invoice", [self.soA])
        self.assertIsInstance(inv, int)
        # own requisition send works
        ok = self.call("stock.requisition", "action_send", [self.reqA])
        self.assertTrue(ok)
        self.assertEqual(R("stock.requisition").read([self.reqA], load=False)[0].get("state"),
                         "sent")
        # own picking moves visible in receipt flow
        mids = self.call("stock.move", "search", [[["picking_id", "=", self.pkA]]])
        self.assertTrue(mids)
        # own account report totals include own sales
        home = self.call("account.report", "home", [])
        self.assertGreaterEqual((home.get("kpi") or {}).get("sales") or 0, round(self.amtA, 2))


if __name__ == "__main__":
    unittest.main()
