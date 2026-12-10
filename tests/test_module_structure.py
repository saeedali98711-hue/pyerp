"""Module-structure tests (temp SQLite DB): unified mail.message, the
previously-missing ir.* models, corrected manifests/placement, and a
no-duplicate-definitions guard."""
import ast
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import erp.db as db
from erp import loader
from erp.orm import registry

ORDER = []


def setUpModule():
    global ORDER
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    db.bootstrap_db(path)
    ORDER = loader.load_modules()
    loader.create_all_tables()


class ModuleStructureTest(unittest.TestCase):
    def test_mail_message_unified_in_base(self):
        Msg = registry.get("mail.message")
        self.assertEqual(Msg.__module__, "modules.base")
        fields = Msg.fields_get()
        for fname in ("parent_id", "date", "author_id", "subject", "email_from"):
            self.assertIn(fname, fields)
        author = registry.get("res.partner").create({"name": "STRUCT AUTHOR"})
        parent = Msg.post("res.partner", 1, "parent body", author_id=author)
        child = Msg.post("res.partner", 1, "reply body", author_id=author,
                         parent_id=parent)
        rec = Msg.read(child, load=False)[0]
        self.assertEqual(rec["parent_id"], parent)
        self.assertEqual(rec["author_id"], author)
        self.assertTrue(rec["date"])
        Msg.unlink([child, parent])

    def test_ir_config_parameter_and_overhead_rate(self):
        Param = registry.get("ir.config_parameter")
        self.assertIsNotNone(Param)
        self.assertEqual(Param.__module__, "modules.base")
        pid = Param.set_param("mrp.overhead_rate", "0.5")
        try:
            self.assertEqual(Param.get_param("mrp.overhead_rate"), "0.5")
            self.assertEqual(Param.set_param("mrp.overhead_rate", "0.5"), pid)
            from modules.mrp_cost import overhead_rate
            self.assertAlmostEqual(overhead_rate(), 0.5)
        finally:
            Param.unlink([pid])
        self.assertIsNone(Param.get_param("mrp.overhead_rate"))

    def test_act_window_model_and_filter_link(self):
        Act = registry.get("ir.actions.act_window")
        self.assertIsNotNone(Act)
        user = registry.get("res.users").search([], limit=1)
        self.assertTrue(user, "seeded user expected")
        aw = Act.create({"name": "STRUCT WIN", "res_model": "res.partner"})
        fid = registry.get("ir.filters").create(
            {"name": "STRUCT FILTER", "model": "res.partner",
             "user_id": user[0], "action_id": aw})
        try:
            rec = registry.get("ir.filters").read([fid], load=True)[0]
            val = rec["action_id"]
            got = val[0] if isinstance(val, (list, tuple)) else val
            self.assertEqual(got, aw)
        finally:
            registry.get("ir.filters").unlink([fid])
            Act.unlink([aw])

    def test_models_live_in_correct_modules(self):
        expected = {
            "account.bank": "modules.account",
            "contract.recurring": "modules.contract",
            "mrp.timesheet": "modules.hr",
            "maintenance.equipment": "modules.maintenance",
            "maintenance.request": "modules.maintenance",
            "quality.check": "modules.quality",
            "quality.inspection": "modules.quality",
            "mail.message": "modules.base",
            "ir.config_parameter": "modules.base",
            "ir.actions.act_window": "modules.base",
        }
        for model, module in expected.items():
            cls = registry.get(model)
            self.assertIsNotNone(cls, model)
            self.assertEqual(cls.__module__, module, model)

    def test_manifests_corrected_and_load_order(self):
        mods = registry.modules
        self.assertTrue({"base", "account", "product"} <= set(mods["integration"]["depends"]))
        self.assertTrue({"mrp", "account", "hr"} <= set(mods["mrp_cost"]["depends"]))
        self.assertIn("stock", mods["sale"]["depends"])
        self.assertIn("stock", mods["purchase"]["depends"])
        self.assertTrue({"base", "account", "product"} <= set(mods["contract"]["depends"]))
        self.assertTrue({"base", "mrp"} <= set(mods["hr"]["depends"]))
        idx = {name: i for i, name in enumerate(ORDER)}
        for first, second in [("account", "integration"), ("stock", "sale"),
                              ("stock", "purchase"), ("mrp", "hr"),
                              ("hr", "mrp_cost"), ("mrp", "quality"),
                              ("mrp", "maintenance"), ("account", "contract")]:
            self.assertIn(first, idx)
            self.assertIn(second, idx)
            self.assertLess(idx[first], idx[second], f"{first} must load before {second}")

    def test_no_duplicate_model_definitions(self):
        moddir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "modules")
        seen = {}
        for fname in sorted(os.listdir(moddir)):
            if not fname.endswith(".py") or fname == "__init__.py":
                continue
            with open(os.path.join(moddir, fname), encoding="utf-8-sig") as fh:
                tree = ast.parse(fh.read())
            for node in tree.body:
                if not isinstance(node, ast.ClassDef):
                    continue
                for stmt in node.body:
                    if (isinstance(stmt, ast.Assign) and stmt.targets
                            and isinstance(stmt.targets[0], ast.Name)
                            and stmt.targets[0].id == "_name"
                            and isinstance(stmt.value, ast.Constant)
                            and isinstance(stmt.value.value, str)):
                        model = stmt.value.value
                        self.assertNotIn(
                            model, seen,
                            f"{model} defined in {seen.get(model)} and {fname}")
                        seen[model] = fname


if __name__ == "__main__":
    unittest.main()
