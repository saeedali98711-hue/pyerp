"""PyERP v14 feature tests (temp SQLite DB)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import erp.db as db
from erp import api
from erp import loader
from erp.orm import BaseModel, registry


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


class SecurityAccountingTest(unittest.TestCase):
    def setUp(self):
        self.Partner = registry.get("res.partner")
        self.Group = registry.get("res.groups")
        self.User = registry.get("res.users")
        self.Move = registry.get("account.move")
        self.Line = registry.get("account.move.line")
        self.Acc = registry.get("account.account")
        self.partner = self.Partner.create({"name": "secaudit", "customer": True})
        j = registry.get("account.journal").search([], limit=1)
        self.journal = j[0] if j else registry.get("account.journal").create(
            {"name": "test", "code": "TST", "type": "general"})

    def _acc(self, code, name, utype="asset"):
        found = self.Acc.search([("code", "=", code)], limit=1)
        if found:
            return found[0]
        return self.Acc.create({"code": code, "name": name, "user_type": utype})

    def _user(self, login, group_vals=None):
        vals = {"name": login, "login": login, "password": "Audit12345"}
        gid = None
        if group_vals is not None:
            gid = self.Group.create(group_vals)
            vals["groups"] = [gid]
        uid = self.User.create(vals)
        return uid, gid, {"user_id": uid, "login": login}

    def _force_delete_move(self, mv):
        db.execute('DELETE FROM "account_move_line" WHERE move_id = ?', [mv])
        db.execute('DELETE FROM "account_move" WHERE id = ?', [mv])

    def test_default_deny_and_custom_gate(self):
        import json
        ma = {"account.move": {"read": True, "write": False,
                               "create": True, "unlink": False},
              "account.report": {"read": True, "write": False,
                                  "create": False, "unlink": False}}
        uid, gid, session = self._user(
            "sec_a", {"name": "__sec_a__", "model_access": json.dumps(ma)})
        try:
            self.assertTrue(api._can(session, "account.move", "read"))
            self.assertFalse(api._can(session, "account.move", "write"))
            self.assertFalse(api._can(session, "res.users", "read"))
            self.assertFalse(api._can(session, "account.move", "action_post"))
            self.assertTrue(api._can(session, "account.report", "trial_balance"))
            self.assertFalse(api._can(None, "account.move", "read"))
        finally:
            self.User.unlink([uid])
            self.Group.unlink([gid])

    def test_record_rule_and_field_deny_on_write(self):
        import json
        ma = {"account.move": {"read": True, "write": True,
                               "create": True, "unlink": False}}
        uid, gid, session = self._user(
            "sec_b", {"name": "__sec_b__", "model_access": json.dumps(ma),
                      "field_access": json.dumps({"account.move": {"ref": "hide"}})})
        mv = self.Move.create({"journal_id": self.journal,
                               "partner_id": self.partner, "ref": "orig"})
        rule_model = registry.get("record.rule")
        rule = rule_model.create({
            "name": "__sec_rule__", "model": "account.move",
            "domain": '[["id", "=", 999999]]', "global_rule": True,
            "groups": [gid]})
        try:
            found = api.call_kw("account.move", "search", [[]], {}, session)
            self.assertNotIn(mv, found)
            read_back = api.call_kw("account.move", "read", [[mv]], {}, session)
            self.assertEqual(read_back, [])
            rule_model.unlink([rule])
            api.call_kw("account.move", "write",
                        [[mv], {"ref": "hacked", "date": "2026-01-02"}], {}, session)
            rec = self.Move.read([mv], load=False)[0]
            self.assertEqual(rec["ref"], "orig")
            self.assertEqual(rec["date"], "2026-01-02")
        finally:
            try:
                rule_model.unlink([rule])
            except Exception:
                pass
            self.Move.unlink([mv])
            self.User.unlink([uid])
            self.Group.unlink([gid])

    def test_scalar_read_ids_normalized(self):
        # openForm() sends a bare int id: rpc(model, "read", [id])
        admin = {"user_id": 1, "login": "admin"}
        rows = api.call_kw("res.partner", "read", [self.partner], {}, admin)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], self.partner)

    def test_string_id_write_normalized(self):
        # rights editor grant-select sends gid as a string: write [gid_str, vals]
        import json
        admin = {"user_id": 1, "login": "admin"}
        gid = self.Group.create({"name": "__sec_strid__"})
        try:
            api.call_kw("res.groups", "write",
                        [str(gid), {"model_access": json.dumps(
                            {"res.partner": {"read": True}})}], {}, admin)
            rec = self.Group.read([gid], load=False)[0]
            self.assertIn("res.partner", json.loads(rec["model_access"] or "{}"))
            api.call_kw("res.groups", "write",
                        [[str(gid)], {"menu_access": "pos"}], {}, admin)
            rec = self.Group.read([gid], load=False)[0]
            self.assertEqual(rec["menu_access"], "pos")
        finally:
            self.Group.unlink([gid])

    def test_predefined_template_merged_on_setup(self):
        # a predefined group saved with a partial model_access (e.g. via UI)
        # must regain the missing template models on setup, keeping customs
        import json
        from modules import base as base_mod
        gids = self.Group.search([("name", "=", "محاسب")])
        self.assertTrue(gids)
        gid = gids[0]
        orig = self.Group.read([gid], load=False)[0].get("model_access")
        try:
            self.Group.write(gid, {"model_access": json.dumps(
                {"res.partner": {"read": True, "write": False,
                                 "create": False, "unlink": False}})})
            base_mod.setup()
            merged = json.loads(
                self.Group.read([gid], load=False)[0]["model_access"] or "{}")
            self.assertIn("account.move", merged)
            self.assertIn("res.partner", merged)
        finally:
            if orig is not None:
                self.Group.write(gid, {"model_access": orig})

    def test_reports_posted_only(self):
        cash = self._acc("9100", "sec cash")
        rev = self._acc("9200", "sec rev", "income")
        before = registry.get("account.report")._balance(cash)
        mv = self.Move.create({"journal_id": self.journal,
                               "partner_id": self.partner,
                               "amount_total": 777})
        self.Line.create({"move_id": mv, "account_id": cash, "debit": 777})
        self.assertEqual(registry.get("account.report")._balance(cash), before)
        self.Line.create({"move_id": mv, "account_id": rev, "credit": 777})
        self.Move.action_post(mv)
        after = registry.get("account.report")._balance(cash)
        self.assertEqual(round(after[0] - before[0], 2), 777.0)
        self._force_delete_move(mv)

    def test_posted_immutable_and_reverse(self):
        cash = self._acc("9100", "sec cash")
        rev = self._acc("9200", "sec rev", "income")
        mv = self.Move.create({"journal_id": self.journal,
                               "partner_id": self.partner,
                               "amount_total": 100})
        l1 = self.Line.create({"move_id": mv, "account_id": cash, "debit": 100})
        l2 = self.Line.create({"move_id": mv, "account_id": rev, "credit": 100})
        self.Move.action_post(mv)
        with self.assertRaises(ValueError):
            self.Move.write([mv], {"ref": "x"})
        with self.assertRaises(ValueError):
            self.Move.unlink([mv])
        with self.assertRaises(ValueError):
            self.Line.write([l1], {"debit": 1})
        with self.assertRaises(ValueError):
            self.Move.action_cancel(mv)
        rev_id = self.Move.action_reverse(mv)
        rlines = self.Line.search([("move_id", "=", rev_id)])
        deb = sum(self.Line.read([x], load=False)[0]["debit"] or 0 for x in rlines)
        cred = sum(self.Line.read([x], load=False)[0]["credit"] or 0 for x in rlines)
        self.assertEqual((deb, cred), (100.0, 100.0))
        self._force_delete_move(rev_id)
        self._force_delete_move(mv)

    def test_payment_posts_balanced_journal(self):
        cash = self._acc("1000", "النقدية")
        ar = self._acc("1200", "العملاء (مدينون)")
        journals = registry.get("account.journal")
        jc = journals.search([("type", "=", "cash")], limit=1) or \
            journals.search([], limit=1)
        Pay = registry.get("account.payment")
        before = registry.get("account.report")._balance(cash)
        pay = Pay.create({"partner_id": self.partner, "journal_id": jc[0],
                          "amount": 250, "payment_type": "inbound",
                          "date": "2026-12-01"})
        Pay.action_post(pay)
        rec = Pay.read([pay], load=False)[0]
        self.assertEqual(rec["state"], "posted")
        self.assertTrue(rec["move_id"])
        deb = cred = 0.0
        for lid in self.Line.search([("move_id", "=", rec["move_id"])]):
            ln = self.Line.read([lid], load=False)[0]
            deb += ln["debit"] or 0
            cred += ln["credit"] or 0
        self.assertEqual((deb, cred), (250.0, 250.0))
        after = registry.get("account.report")._balance(cash)
        self.assertEqual(round(after[0] - before[0], 2), 250.0)
        self._force_delete_move(rec["move_id"])
        Pay.unlink([pay])

    def test_audit_redacts_password(self):
        ga = self.Group.create({"name": "__sec_admin__", "menu_access": "all"})
        admin_id = self.User.create({"name": "secadmin", "login": "secadmin",
                                     "password": "Admin12345",
                                     "groups": [ga]})
        target_id = self.User.create({"name": "sectarget", "login": "sectarget",
                                      "password": "Target12345"})
        try:
            api.call_kw("res.users", "write",
                        [[target_id], {"password": "Newpass123"}],
                        {}, {"user_id": admin_id, "login": "secadmin"})
            logs = registry.get("audit.log").search(
                [("model", "=", "res.users"), ("action", "=", "write")])
            datas = [registry.get("audit.log").read([x], load=False)[0].get("data") or ""
                     for x in logs]
            self.assertTrue(any("Newpass123" not in d for d in datas))
            self.assertFalse(any("Newpass123" in d for d in datas))
        finally:
            self.User.unlink([target_id])
            self.User.unlink([admin_id])
            self.Group.unlink([ga])

    def test_seeded_role_template_fill(self):
        from modules import base as basemod
        existing = self.Group.search([("name", "=", "محاسب")])
        created_here = None
        if not existing:
            created_here = self.Group.create({"name": "محاسب"})
        basemod.setup()
        gid = self.Group.search([("name", "=", "محاسب")])[0]
        rec = self.Group.read([gid], load=False)[0]
        self.assertIn("account.move", rec.get("model_access") or "")
        if created_here:
            self.Group.unlink([created_here])


class P0HardeningTest(unittest.TestCase):
    """Regression tests for the P0 security hardening batch."""

    def setUp(self):
        self.Partner = registry.get("res.partner")
        self.User = registry.get("res.users")
        self.Group = registry.get("res.groups")
        self.Move = registry.get("account.move")
        self.Line = registry.get("account.move.line")
        self.partner = self.Partner.create({"name": "p0", "customer": True})
        j = registry.get("account.journal").search([], limit=1)
        self.journal = j[0] if j else registry.get("account.journal").create(
            {"name": "p0", "code": "P0T", "type": "general"})

    def _force_delete_move(self, mv):
        db.execute('DELETE FROM "account_move_line" WHERE move_id = ?', [mv])
        db.execute('DELETE FROM "account_move" WHERE id = ?', [mv])

    def test_safe_report_name_no_eval(self):
        rec = {"name": "INV/00001", "id": 7}
        self.assertEqual(api._safe_report_name("object.name", rec), "INV/00001")
        self.assertEqual(api._safe_report_name("'INV-%s' % object['name']", rec),
                         "INV-INV/00001")
        self.assertEqual(api._safe_report_name("object.name + '-' + str(object.id)", rec),
                         "INV/00001-7")
        for evil in ("__import__('os').system('echo pwned')",
                     "object.__class__.__init__.__globals__",
                     "[x for x in ().__class__.__base__.__subclasses__()]",
                     "open('/etc/passwd').read()",
                     "object.name.upper()"):
            self.assertIsNone(api._safe_report_name(evil, rec), evil)

    def test_order_whitelist_and_domain_field_validation(self):
        Order = registry.get("sale.order")
        with self.assertRaises(ValueError):
            Order.search([], order="name; DROP TABLE sale_order")
        with self.assertRaises(ValueError):
            Order.search([], order="(CASE WHEN 1=1 THEN name END)")
        with self.assertRaises(ValueError):
            Order.search([("name\"; DROP TABLE x; --", "=", "a")])
        with self.assertRaises(ValueError):
            Order.search([("no_such_field", "=", 1)])
        ok = Order.search([], order="name desc", limit=1)
        self.assertIsInstance(ok, list)

    def test_global_search_respects_permissions(self):
        import json
        ma = {"account.move": {"read": True, "write": False,
                               "create": False, "unlink": False}}
        ses = SecurityAccountingTest()
        ses.Group = self.Group
        ses.User = self.User
        uid, gid, session = ses._user(
            "p0_gs", {"name": "__p0_gs__", "model_access": json.dumps(ma)})
        comp = registry.get("res.company").search([], limit=1)
        comp_id = comp[0] if comp else None
        if comp_id:
            self.User.write(uid, {"company_id": comp_id})
        mv = self.Move.create({"journal_id": self.journal,
                               "partner_id": self.partner, "name": "P0GSINV1",
                               "company_id": comp_id})
        try:
            out = api._global_search("P0GSINV1", 5, session)
            names = [m["model"] for m in out["models"]]
            self.assertIn("account.move", names)
            self.assertNotIn("res.users", names)
            out2 = api._global_search("admin", 5, session)
            self.assertNotIn("res.users", [m["model"] for m in out2["models"]])
            out3 = api._global_search("P0GSINV1", 5, None)
            self.assertEqual(out3["models"], [])
        finally:
            self._force_delete_move(mv)
            self.User.unlink([uid])
            self.Group.unlink([gid])

    def test_totp_secret_never_exposed(self):
        admin = {"user_id": 1, "login": "admin"}
        rows = api.call_kw("res.users", "read", [[1]], {}, admin)
        self.assertTrue(rows)
        self.assertNotIn("totp_secret", rows[0])
        self.assertNotIn("password", rows[0])
        api._FIELDS_CACHE.pop("res.users", None)
        import json as _json
        gid2 = self.Group.create({
            "name": "__p0_fg__",
            "model_access": _json.dumps({"res.users": {"read": True}})})
        tmp = self.User.create({"name": "p0 tmp", "login": "__p0_tmp__",
                                "password": "Tmp12345x", "groups": [gid2]})
        try:
            plain = {"user_id": tmp, "login": "__p0_tmp__"}
            fg = api.call_kw("res.users", "fields_get", [[]], {}, plain)
            self.assertNotIn("totp_secret", fg)
        finally:
            self.User.unlink([tmp])
            self.Group.unlink([gid2])
            api._FIELDS_CACHE.pop("res.users", None)

    def test_legacy_plaintext_password_migrates_on_login(self):
        uid = self.User.create({"name": "legacy", "login": "__p0_legacy__",
                                "password": "Legacy123"})
        try:
            db.execute('UPDATE "res_users" SET password = ? WHERE id = ?',
                       ("PlainLegacy1", uid))
            self.assertFalse(self.User.check_password("PlainLegacy1", "PlainLegacy1"))
            rec = self.User.authenticate("__p0_legacy__", "PlainLegacy1")
            self.assertIsNotNone(rec)
            stored = self.User.read([uid], load=False)[0]["password"]
            self.assertTrue(stored.startswith("pbkdf2_sha256$"))
            self.assertTrue(self.User.check_password(stored, "PlainLegacy1"))
            self.assertIsNone(self.User.authenticate("__p0_legacy__", "wrong-pass"))
        finally:
            self.User.unlink([uid])

    def test_next_ref_unique_under_threads(self):
        import threading
        Order = registry.get("sale.order")
        got = []
        lock = threading.Lock()

        def worker():
            v = Order._next_ref("P0T/")
            with lock:
                got.append(v)

        threads = [threading.Thread(target=worker) for _ in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(got), 12)
        self.assertEqual(len(set(got)), 12)

    def test_transaction_rollback_and_commit(self):
        before = self.Move.search_count([])
        with self.assertRaises(RuntimeError):
            with db.transaction():
                self.Move.create({"journal_id": self.journal,
                                  "partner_id": self.partner})
                raise RuntimeError("boom")
        self.assertEqual(self.Move.search_count([]), before)
        with db.transaction():
            mv = self.Move.create({"journal_id": self.journal,
                                   "partner_id": self.partner})
        self.assertEqual(self.Move.search_count([]), before + 1)
        self._force_delete_move(mv)

    def test_create_with_o2m_lines_and_recurring_invoice(self):
        Acc = registry.get("account.account")
        ar = Acc.search([("code", "=", "1200")], limit=1)
        inc = Acc.search([("code", "=", "4000")], limit=1)
        self.assertTrue(ar and inc)
        mv = self.Move.create({
            "journal_id": self.journal, "partner_id": self.partner,
            "line_ids": [(0, 0, {"account_id": ar[0], "name": "p0 line",
                                 "debit": 50.0}),
                         (0, 0, {"account_id": inc[0], "name": "p0 line",
                                 "credit": 50.0})]})
        try:
            lines = self.Line.search([("move_id", "=", mv)])
            self.assertEqual(len(lines), 2)
        finally:
            self._force_delete_move(mv)
        Rec = registry.get("contract.recurring")
        Prod = registry.get("product.product").search([], limit=1)
        self.assertTrue(Prod)
        rec = Rec.create({"name": "__p0_rec__", "partner_id": self.partner,
                          "product_id": Prod[0], "qty": 2, "price": 30.0,
                          "interval": "month"})
        inv = None
        try:
            inv = Rec.action_generate(rec)
            self.assertTrue(inv)
            lines = self.Line.search([("move_id", "=", inv)])
            self.assertEqual(len(lines), 2)
            total_debit = sum(l["debit"] for l in self.Line.read(lines, load=False))
            self.assertEqual(round(total_debit, 2), 60.0)
        finally:
            if inv:
                self._force_delete_move(inv)
            Rec.unlink([rec])


if __name__ == "__main__":
    unittest.main()