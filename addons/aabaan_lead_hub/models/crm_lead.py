# -*- coding: utf-8 -*-
from odoo import fields, models


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    hub_channel_id = fields.Many2one('lead.hub.channel', string='Hub channel', copy=False,
                                     index=True, ondelete='set null')
    hub_external_ref = fields.Char('Source reference', copy=False, index=True,
                                   help='The id the source gave this lead. Used so it is never created twice.')
    hub_thread_key = fields.Char('Conversation key', copy=False, index=True,
                                 help='Sender id of a messaging thread: later messages join this lead.')

    _hub_ref_uniq = models.Constraint(
        'unique(hub_channel_id, hub_external_ref)',
        'This source reference already has a lead.')
