# -*- coding: utf-8 -*-
"""Customer Statement — open items as of a date (client, 3 Dec 2026).

The client's own words: customers ask for a statement, and what Odoo gave
them listed every invoice, so it could not be sent. What they sent before
was "Open Items": only what is still unpaid, as of a date, with a running
balance. This is that, on the FM letterhead.

* Lines are the customer's open receivable items: posted, not fully
  reconciled, dated on or before the statement date — unpaid invoices,
  and open credits (unapplied payments and credit notes) as negatives.
* Invoices dated after the statement date are left out, so invoices posted
  in advance for future AMC periods never appear on a statement.
* Grouped by company, because the statement is issued by the company that
  is owed: one block per company that has open items.
"""
from collections import OrderedDict
from datetime import date, timedelta

from odoo import api, fields, models


BUCKETS = [
    ('current', 'Not due', None, 0),
    ('d30', '1–30 days', 1, 30),
    ('d60', '31–60 days', 31, 60),
    ('d90', '61–90 days', 61, 90),
    ('d90p', '90+ days', 91, None),
]


class ResPartner(models.Model):
    _inherit = 'res.partner'

    def _fm_statement_lines(self, as_of, companies, with_credits=False):
        """Open receivable items of this customer as of ``as_of``.

        By default only outstanding invoices (and other debits): the client's
        old "Open Statement" listed exactly those, and its total is what
        Odoo's Open Items report shows. Unapplied payments and credit notes
        are added only when asked for."""
        self.ensure_one()
        partner = self.commercial_partner_id
        Line = self.env['account.move.line'].sudo()
        lines = Line.search([
            ('partner_id', 'child_of', partner.id),
            ('account_id.account_type', '=', 'asset_receivable'),
            ('parent_state', '=', 'posted'),
            ('reconciled', '=', False),
            ('amount_residual', '>' if not with_credits else '!=', 0),
            ('company_id', 'in', companies.ids),
            ('date', '<=', as_of),
        ], order='company_id, date, move_name, id')
        out = OrderedDict()
        for line in lines:
            move = line.move_id
            doc_date = move.invoice_date or line.date
            if doc_date and doc_date > as_of:
                continue
            due = line.date_maturity or move.invoice_date_due or doc_date
            out.setdefault(line.company_id, []).append({
                'ref': move.name or line.name or '',
                'kind': ('Credit note' if move.move_type == 'out_refund'
                         else 'Invoice' if move.move_type == 'out_invoice'
                         else 'Payment' if (line.payment_id or ('origin_payment_id' in move._fields and move.origin_payment_id)) else 'Entry'),
                'your_ref': move.ref or '',
                'date': doc_date,
                'due': due,
                'days': (as_of - due).days if due and due < as_of and line.amount_residual > 0 else 0,
                'residual': line.amount_residual,
            })
        blocks = []
        for company, rows in out.items():
            balance = 0.0
            ageing = OrderedDict((k, 0.0) for k, *_ in BUCKETS)
            for r in rows:
                balance += r['residual']
                r['balance'] = balance
                if r['residual'] < 0:
                    continue
                for key, _label, lo, hi in BUCKETS:
                    if (lo is None and r['days'] <= 0) or \
                            (lo is not None and r['days'] >= lo and (hi is None or r['days'] <= hi)):
                        ageing[key] += r['residual']
                        break
            blocks.append({
                'company': company.sudo(),
                'rows': rows,
                'total': balance,
                'overdue': sum(r['residual'] for r in rows if r['days'] > 0),
                'credits': sum(r['residual'] for r in rows if r['residual'] < 0),
                'ageing': [(label, ageing[key]) for key, label, *_ in BUCKETS],
                'currency': company.currency_id,
            })
        return blocks


class ReportCustomerStatement(models.AbstractModel):
    _name = 'report.fm_documents.report_fm_customer_statement'
    _description = 'Customer Statement (open items)'

    @api.model
    def _get_report_values(self, docids, data=None):
        data = data or {}
        as_of = fields.Date.to_date(data.get('as_of')) or fields.Date.context_today(self)
        partners = self.env['res.partner'].browse(data.get('partner_ids') or docids)
        companies = self.env.companies
        docs = []
        for partner in partners:
            blocks = partner._fm_statement_lines(as_of, companies, bool(data.get('with_credits')))
            if not blocks and not data.get('skip_empty'):
                blocks = [{'company': self.env.company.sudo(), 'rows': [], 'total': 0.0, 'overdue': 0.0,
                           'credits': 0.0, 'ageing': [(label, 0.0) for _k, label, *_ in BUCKETS],
                           'currency': self.env.company.currency_id}]
            for block in blocks:
                docs.append(dict(block, partner=partner.commercial_partner_id))
        return {
            'doc_ids': partners.ids,
            'doc_model': 'res.partner',
            'docs': docs,
            'as_of': as_of,
            'with_credits': bool(data.get('with_credits')),
            'dfmt': lambda d: d.strftime('%d/%m/%Y') if d else '',
        }
