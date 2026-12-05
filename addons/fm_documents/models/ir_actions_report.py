# -*- coding: utf-8 -*-
from odoo import api, models


class IrActionsReport(models.Model):
    _inherit = "ir.actions.report"

    @api.model
    def _fm_tax_invoice_own_design(self):
        """The Tax Invoice carries its own letterhead band and footer (client
        design, 1 Dec 2026), so the company letterhead that
        report_qweb_pdf_watermark lays over every PDF must stay off it.
        Resolved at runtime: this module does not depend on that one."""
        for xmlid in ("fm_documents.action_report_fm_tax_invoice",
                      "fm_documents.action_report_fm_customer_statement"):
            report = self.env.ref(xmlid, raise_if_not_found=False)
            if report and "no_company_letterhead" in self._fields:
                report.no_company_letterhead = True
