# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestQuotationWordingFollowsTemplate(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({"name": "Wording Test Customer"})
        cls.template = cls.env["sale.order.template"].create({
            "name": "Wording Test Template",
            "fm_quote_client_layout": True,
            "fm_quote_line_ids": [
                (0, 0, {"sequence": 1, "kind": "article", "name": "Dear Sir,",
                        "body_html": "<p>Old opening</p>"}),
                (0, 0, {"sequence": 2, "kind": "article", "name": "Payment",
                        "body_html": "<p>Old payment</p>"}),
            ],
        })

    def _quotation(self):
        return self.env["sale.order"].create({
            "partner_id": self.partner.id,
            "sale_order_template_id": self.template.id,
        })

    def _bodies(self, order):
        return [str(b) for b in order.fm_quote_line_ids.mapped("body_html")]

    def test_template_edit_reaches_open_quotation(self):
        order = self._quotation()
        self.assertIn("Old opening", self._bodies(order)[0])
        line = self.template.fm_quote_line_ids[0]
        self.template.write({"fm_quote_line_ids": [
            (1, line.id, {"body_html": "<p>New opening</p>"})]})
        self.assertIn("New opening", self._bodies(order)[0])
        # a block added and a block removed on the template follow too
        self.template.write({"fm_quote_line_ids": [
            (2, self.template.fm_quote_line_ids[1].id),
            (0, 0, {"sequence": 3, "kind": "article", "name": "Validity",
                    "body_html": "<p>Valid 30 days</p>"})]})
        self.assertEqual(order.fm_quote_line_ids.mapped("name"), ["Dear Sir,", "Validity"])

    def test_renaming_the_heading_changes_the_printed_body(self):
        order = self._quotation()
        line = self.template.fm_quote_line_ids[1]
        line.body_html = "<p><u><b>01. Covered Area:</b></u></p><p>Lobbies</p>"
        line.name = "01. Covered Area:"
        self.template.write({"fm_quote_line_ids": [(1, line.id, {"name": "01. Area Covered:"})]})
        self.assertIn("<b>01. Area Covered:</b>", str(line.body_html))
        self.assertIn("Lobbies", str(line.body_html))
        self.assertIn("01. Area Covered:", self._bodies(order)[1])
        # a heading that only appears inside a word leaves the body alone
        line.write({"body_html": "<p><b>Scope</b></p><p>Glass areas</p>", "name": "Scope"})
        line.name = "as"
        line.name = "Scope 2"
        self.assertIn("Glass areas", str(line.body_html))

    def test_confirmed_contract_follows_the_template_too(self):
        order = self._quotation()
        order.order_line = [(0, 0, {
            "product_id": self.env["product.product"].create(
                {"name": "Wording Svc", "type": "service"}).id,
            "product_uom_qty": 1, "price_unit": 100})]
        order.action_confirm()
        self.template.fm_quote_line_ids[0].body_html = "<p>Changed later</p>"
        self.assertIn("Changed later", self._bodies(order)[0])
