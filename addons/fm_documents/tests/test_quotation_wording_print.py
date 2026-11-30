# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestQuotationWordingPrint(TransactionCase):

    def test_printed_quotation_shows_the_template_edit(self):
        partner = self.env["res.partner"].create({"name": "Wording Print Customer"})
        template = self.env["sale.order.template"].create({
            "name": "Wording Print Template",
            "fm_quote_client_layout": True,
            "fm_quote_line_ids": [(0, 0, {
                "sequence": 1, "kind": "article", "name": "Dear Sir,",
                "body_html": "<p>Old opening text</p>"})],
        })
        order = self.env["sale.order"].create({
            "partner_id": partner.id, "sale_order_template_id": template.id})
        template.fm_quote_line_ids.body_html = "<p>Printed new text</p>"
        html = self.env["ir.actions.report"]._render_qweb_html(
            "fm_documents.report_fm_quotation_document", order.ids)[0].decode()
        self.assertIn("Printed new text", html)
        self.assertNotIn("Old opening text", html)
