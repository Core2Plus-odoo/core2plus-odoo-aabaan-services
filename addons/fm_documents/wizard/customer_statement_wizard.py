# -*- coding: utf-8 -*-
from odoo import fields, models


class FmCustomerStatementWizard(models.TransientModel):
    _name = 'fm.customer.statement.wizard'
    _description = 'Print Customer Statement'

    as_of = fields.Date(string='Statement as of', required=True, default=fields.Date.context_today)
    partner_ids = fields.Many2many('res.partner', string='Customers', required=True,
                                   default=lambda self: self.env.context.get('active_ids', []))
    skip_empty = fields.Boolean(string='Skip customers with nothing open', default=True)
    with_credits = fields.Boolean(string='Also list unapplied payments and credit notes', default=False,
                                  help='Off: outstanding invoices only, like the old Open Statement.')

    def action_print(self):
        self.ensure_one()
        return self.env.ref('fm_documents.action_report_fm_customer_statement').report_action(
            self.partner_ids, data={'as_of': fields.Date.to_string(self.as_of),
                                    'partner_ids': self.partner_ids.ids,
                                    'skip_empty': self.skip_empty,
                                    'with_credits': self.with_credits})
