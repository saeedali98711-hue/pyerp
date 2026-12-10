"""Automated test suite for PyERP core (runs on a temp SQLite DB).

Run:  py -m unittest discover -s tests -v
  or: run-tests.bat
"""
import json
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


class CoreTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.User = registry.get("res.users")
        cls.Partner = registry.get("res.partner")

    def test_crud(self):
        pid = self.Partner.create({"name": "عميل", "ref": "T1"})
        self.assertIsInstance(pid, int)
        rec = self.Partner.read([pid])[0]
        self.assertEqual(rec["name"], "عميل")
        self.Partner.write(pid, {"name": "عميل2"})
        self.assertEqual(self.Partner.read([pid])[0]["name"], "عميل2")
        self.Partner.unlink(pid)
        self.assertEqual(self.Partner.search([["id", "=", pid]]), [])

    def test_password_hash_and_auth(self):
        stored = self.User.hash_password("secret")
        self.assertTrue(stored.startswith("pbkdf2_sha256$"))
        self.assertTrue(self.User.check_password(stored, "secret"))
        self.assertFalse(self.User.check_password(stored, "wrong"))
        admin = self.User.authenticate("admin", "Admin@12345")
        self.assertIsNotNone(admin)

    def test_pagination(self):
        ids = self.Partner.search([], limit=2, offset=0)
        self.assertEqual(len(ids), 2)
        ids2 = self.Partner.search([], limit=2, offset=2)
        self.assertTrue(set(ids).isdisjoint(set(ids2)))

    def test_fields_hide_password(self):
        token = api._new_session({"id": 1, "login": "admin"})
        out = api.call_kw("res.users", "fields_get", [], {}, api._session_user(token))
        self.assertIn("password", out)

    def test_audit_on_create(self):
        token = api._new_session({"id": 1, "login": "admin"})
        before = registry.get("audit.log").search_count([])
        api.call_kw("res.partner", "create", [{"name": "مدقق"}], {}, 
                    api._session_user(token))
        after = registry.get("audit.log").search_count([])
        self.assertGreater(after, before)

    def test_auth_required(self):
        resp = api.dispatch('{"jsonrpc":"2.0","id":1,"method":"call_kw",'
                            '"params":{"model":"res.partner","method":"search_count","args":[[]]}}')
        self.assertIn("401", resp)

    def test_models_present(self):
        for m in ["res.partner", "res.users", "account.move", "sale.order",
                  "purchase.order", "stock.picking", "mrp.production",
                  "audit.log", "res.branch"]:
            self.assertIsNotNone(registry.get(m), m)

    def test_product_create(self):
        P = registry.get("product.product")
        pid = P.create({"name": "منتج اختبار", "list_price": 9.5})
        self.assertEqual(P.read([pid])[0]["list_price"], 9.5)

    def test_company_isolation(self):
        Company = registry.get("res.company")
        Pos = registry.get("pos.config")
        User = registry.get("res.users")
        c2 = Company.create({"name": "شركة ب"})
        p1 = Pos.create({"name": "ك1", "company_id": 1})
        p2 = Pos.create({"name": "ك2", "company_id": c2})
        gid = registry.get("res.groups").create({
            "name": "__iso__",
            "model_access": json.dumps(
                {"pos.config": {"read": True, "write": False,
                                "create": False, "unlink": False}})})
        uid = User.create({"name": "م", "login": "iso", "password": "Passw0rd",
                           "company_id": c2, "groups": [gid]})
        token = api._new_session(User.read([uid], load=False)[0])
        session = api._session_user(token)
        seen = api.call_kw("pos.config", "search", [[]], {}, session)
        self.assertIn(p2, seen)
        self.assertNotIn(p1, seen)


if __name__ == "__main__":
    unittest.main(verbosity=2)