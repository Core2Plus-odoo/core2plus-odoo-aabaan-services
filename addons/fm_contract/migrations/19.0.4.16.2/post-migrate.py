# -*- coding: utf-8 -*-
"""Every order now prints its quotation template's current wording.

Template edits used to stop at the copy taken when the order was made, so
existing quotations and contracts hold stale wording. Re-copy it once, for
orders (not cancelled) whose template has wording and whose copy differs.
"""
from odoo import SUPERUSER_ID, api


def _key(lines):
    return [(l.sequence, l.kind, l.name, str(l.body_html or "")) for l in lines]


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    templates = env["sale.order.template"].search([("fm_quote_line_ids", "!=", False)])
    orders = env["sale.order"].search([
        ("sale_order_template_id", "in", templates.ids), ("state", "!=", "cancel")])
    stale = orders.filtered(
        lambda o: _key(o.fm_quote_line_ids) != _key(o.sale_order_template_id.fm_quote_line_ids))
    stale._fm_apply_quote_wording()
