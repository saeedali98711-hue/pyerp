"""QWeb engine tests: t-esc/t-if/t-elif/t-else chains, t-foreach+loop,
t-set, attribute/text fidelity, and safe-expression handling."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from erp.qweb import QWebEngine


def render(arch, values):
    eng = QWebEngine({})
    eng.load_template("t", arch)
    return eng.render("t", values)


class QWebEngineTest(unittest.TestCase):

    def test_esc_on_empty_t_and_defaults(self):
        out = render(
            '<div><t t-esc="$doc.name or \'شركتي\'"/>|<t t-esc="$doc.missing"/>|'
            '<t t-esc="\'{:,.2f}\'.format($doc.amount or 0)"/></div>',
            {"doc": {"amount": 1234.5}},
        )
        self.assertIn("شركتي", out)
        self.assertIn("1,234.50", out)
        self.assertNotIn("<t", out)

    def test_if_elif_else_chain(self):
        arch = (
            '<div><t t-if="$doc.move_type == \'out_invoice\'">فاتورة مبيعات</t>'
            '<t t-elif="$doc.move_type == \'in_invoice\'">فاتورة مشتريات</t>'
            '<t t-else="">أخرى</t></div>'
        )
        self.assertIn("فاتورة مبيعات", render(arch, {"doc": {"move_type": "out_invoice"}}))
        self.assertIn("فاتورة مشتريات", render(arch, {"doc": {"move_type": "in_invoice"}}))
        self.assertIn("أخرى", render(arch, {"doc": {"move_type": "entry"}}))

    def test_foreach_loop_index_and_tset(self):
        arch = (
            '<div><t t-set="partner" t-value="$doc.partner_id"/>'
            '<span><t t-esc="partner.street or \'-\'"/></span>'
            '<t t-foreach="$doc.order_line" t-as="line">'
            '<p><t t-esc="$line.sequence or loop.index"/>:<t t-esc="line.name"/></p>'
            '</t></div>'
        )
        out = render(arch, {"doc": {
            "partner_id": {"street": "شارع النيل"},
            "order_line": [{"name": "أ"}, {"name": "ب", "sequence": 7}],
        }})
        self.assertIn("شارع النيل", out)
        self.assertIn("1:أ", out.replace(" ", ""))
        self.assertIn("7:ب", out.replace(" ", ""))

    def test_attributes_and_text_preserved(self):
        out = render(
            '<div class="report" style="background:#2c3e50;">نص عادي <b>غامق</b> tail</div>',
            {},
        )
        self.assertIn('class="report"', out)
        self.assertIn('style="background:#2c3e50;"', out)
        self.assertIn("نص عادي", out)
        self.assertIn("tail", out)

    def test_templates_root_and_raw_style(self):
        out = render(
            '<templates><style>.a { color: red; }</style>'
            '<div class="report"><t t-esc="$doc.name"/></div></templates>',
            {"doc": {"name": "X"}},
        )
        self.assertIn(".a { color: red; }", out)
        self.assertIn(">X<", out)

    def test_arithmetic_and_compare(self):
        arch = (
            '<div><t t-if="$doc.amount_residual > 0">'
            '<t t-esc="\'{:,.2f}\'.format($doc.amount_total - $doc.amount_residual or 0)"/>'
            '</t></div>'
        )
        out = render(arch, {"doc": {"amount_total": 1000, "amount_residual": 250}})
        self.assertIn("750.00", out)
        out2 = render(arch, {"doc": {"amount_total": 1000, "amount_residual": 0}})
        self.assertNotIn("750.00", out2)

    def test_unsafe_expressions_blank_not_crash(self):
        out = render(
            '<div><t t-esc="$doc.__class__"/><t t-esc="__import__(\'os\')"/></div>',
            {"doc": {"name": "x"}},
        )
        self.assertEqual(out, "<div></div>")

    def test_time_now_strftime(self):
        import datetime
        out = render(
            '<div><t t-esc="time.datetime.now().strftime(\'%Y\')"/></div>',
            {"time": datetime.datetime},
        )
        self.assertIn(str(datetime.datetime.now().year), out)


if __name__ == "__main__":
    unittest.main()
