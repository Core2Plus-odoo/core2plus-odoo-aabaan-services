# -*- coding: utf-8 -*-
import hmac
import json
import uuid

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..tools import parsers

CODES = [
    ('bayut', 'Bayut'),
    ('dubizzle', 'Dubizzle'),
    ('property_finder', 'Property Finder'),
    ('google_ads', 'Google Ads lead forms'),
    ('facebook_leads', 'Facebook Lead Ads'),
    ('instagram_leads', 'Instagram Lead Ads'),
    ('messenger', 'Facebook Messenger'),
    ('instagram_dm', 'Instagram Direct'),
    ('whatsapp', 'WhatsApp'),
]
CATEGORY = {
    'bayut': 'portal', 'dubizzle': 'portal', 'property_finder': 'portal',
    'google_ads': 'ads', 'facebook_leads': 'ads', 'instagram_leads': 'ads',
    'messenger': 'messaging', 'instagram_dm': 'messaging', 'whatsapp': 'messaging',
}
META_CODES = ('facebook_leads', 'instagram_leads', 'messenger', 'instagram_dm', 'whatsapp')
# What must be filled before a channel can be switched on.
REQUIRED = {
    'bayut': ['api_key'], 'dubizzle': ['api_key'], 'property_finder': ['api_key'],
    'google_ads': ['api_key'],
    'facebook_leads': ['api_secret', 'verify_token', 'access_token'],
    'instagram_leads': ['api_secret', 'verify_token', 'access_token'],
    'messenger': ['api_secret', 'verify_token'],
    'instagram_dm': ['api_secret', 'verify_token'],
    'whatsapp': ['api_secret', 'verify_token'],
}
# Value of crm.lead.re_portal (Aabaan Real Estate) for each channel.
RE_PORTAL = {
    'bayut': 'bayut', 'dubizzle': 'dubizzle', 'property_finder': 'propertyfinder',
    'google_ads': 'google', 'facebook_leads': 'meta', 'instagram_leads': 'meta',
    'messenger': 'meta', 'instagram_dm': 'meta', 'whatsapp': 'whatsapp',
}
ADMIN = 'aabaan_lead_hub.group_hub_admin'


def _same(a, b):
    return bool(a) and bool(b) and hmac.compare_digest(str(a).encode(), str(b).encode())


class HubChannel(models.Model):
    _name = 'lead.hub.channel'
    _description = 'Lead Hub Channel'
    _inherit = ['mail.thread']
    _order = 'sequence, id'

    name = fields.Char(required=True, tracking=True)
    code = fields.Selection(CODES, required=True, index=True)
    category = fields.Selection(
        [('portal', 'Property portal'), ('ads', 'Ads'), ('messaging', 'Messaging')],
        compute='_compute_category', store=True)
    sequence = fields.Integer(default=10)
    enabled = fields.Boolean(default=False, tracking=True,
                             help='A disabled channel rejects every call to its address.')
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company,
                                 index=True)

    token = fields.Char(readonly=True, copy=False, index=True, default=lambda s: uuid.uuid4().hex)
    webhook_url = fields.Char(compute='_compute_webhook_url')
    api_key = fields.Char('Shared key', groups=ADMIN,
                          help='Portals: sent in the X-Lead-Hub-Key header. Google Ads: the key set on the lead form webhook.')
    api_secret = fields.Char('App secret', groups=ADMIN, help='Meta app secret, used to check each call.')
    verify_token = fields.Char('Verify token', groups=ADMIN, help='Typed into the Meta webhook setup.')
    access_token = fields.Char('Access token', groups=ADMIN, help='Used to read Lead Ads details from Meta.')
    account_ref = fields.Char('Page / account ID')
    leads_json_path = fields.Char('Leads list key', help='Portals: key holding the list of leads in the call, for example "data".')
    field_mapping = fields.Text('Field mapping (JSON)',
                                help='Portals: maps lead fields to the portal keys, for example {"external_ref": "lead_id", "property_ref": "reference"}.')

    source_id = fields.Many2one('utm.source', string='Lead source')
    team_id = fields.Many2one('crm.team', string='Sales team',
                              domain="[('company_id', 'in', [company_id, False])]",
                              help='Empty: the real-estate team of the company.')
    user_id = fields.Many2one('res.users', string='Assign to',
                              help='Empty: the lead goes to the pool for the team to pick up.')
    last_event_at = fields.Datetime(readonly=True)
    last_error = fields.Char(readonly=True)
    event_ids = fields.One2many('lead.hub.event', 'channel_id')
    event_count = fields.Integer(compute='_compute_event_count')
    failed_count = fields.Integer(compute='_compute_event_count')

    _code_company_uniq = models.Constraint(
        'unique(code, company_id)', 'This channel already exists for the company.')
    _token_uniq = models.Constraint('unique(token)', 'Address token must be unique.')

    @api.depends('code')
    def _compute_category(self):
        for ch in self:
            ch.category = CATEGORY.get(ch.code)

    def _compute_webhook_url(self):
        base = self.env['ir.config_parameter'].sudo().get_param('web.base.url') or ''
        for ch in self:
            ch.webhook_url = '%s/lead-hub/%s' % (base, ch.token) if ch.token else False

    def _compute_event_count(self):
        groups = self.env['lead.hub.event']._read_group(
            [('channel_id', 'in', self.ids)], ['channel_id', 'state'], ['__count'])
        total, failed = {}, {}
        for channel, state, count in groups:
            total[channel.id] = total.get(channel.id, 0) + count
            if state == 'failed':
                failed[channel.id] = count
        for ch in self:
            ch.event_count = total.get(ch.id, 0)
            ch.failed_count = failed.get(ch.id, 0)

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records.filtered('enabled')._check_can_enable()
        return records

    def write(self, vals):
        res = super().write(vals)
        if vals.get('enabled') or any(k in vals for k in REQUIRED_FIELDS):
            self.filtered('enabled')._check_can_enable()
        return res

    def _check_can_enable(self):
        for ch in self.sudo():
            missing = [ch._fields[f].string for f in REQUIRED.get(ch.code, []) if not ch[f]]
            if missing:
                raise UserError('Fill in %s before switching on %s.' % (', '.join(missing), ch.name))

    def action_regenerate_token(self):
        for ch in self:
            ch.token = uuid.uuid4().hex
        return True

    def action_open_events(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': self.name, 'res_model': 'lead.hub.event',
            'view_mode': 'list,form', 'domain': [('channel_id', '=', self.id)],
            'context': {'default_channel_id': self.id},
        }

    # ------------------------------------------------------------------ intake
    def _authenticate(self, body, headers, payload):
        """True when the call really comes from the source (body is bytes)."""
        self.ensure_one()
        if self.code == 'google_ads':
            return parsers.check_google_key(payload if isinstance(payload, dict) else {}, self.api_key)
        if self.code in META_CODES:
            return parsers.verify_meta_signature(body, self.api_secret, headers.get('X-Hub-Signature-256'))
        key = headers.get('X-Lead-Hub-Key') or (headers.get('Authorization') or '').replace('Bearer ', '', 1)
        return _same(key, self.api_key)

    def _split_events(self, payload):
        """Turn one call into a list of (external_id, kind, data)."""
        self.ensure_one()
        out = []
        code = self.code
        if code == 'google_ads' and isinstance(payload, dict):
            if payload.get('is_test'):
                return [('gads:test:%s' % payload.get('lead_id', ''), 'ignored', {})]
            parsed = parsers.parse_google_ads(payload)
            out.append((parsed['external_ref'], 'lead', parsed))
        elif code in ('facebook_leads', 'instagram_leads') and isinstance(payload, dict):
            for leadgen_id, page_id, form_id, ad_id in parsers.iter_meta_leadgen(payload):
                out.append(('meta:%s' % leadgen_id, 'meta_fetch',
                            {'leadgen_id': leadgen_id, 'page_id': page_id, 'form_id': form_id, 'ad_id': ad_id}))
        elif code in ('messenger', 'instagram_dm') and isinstance(payload, dict):
            out = [(p['external_ref'], 'lead', p) for p in parsers.iter_meta_messages(payload)]
        elif code == 'whatsapp' and isinstance(payload, dict):
            out = [(p['external_ref'], 'lead', p) for p in parsers.iter_whatsapp_messages(payload)]
        else:
            try:
                mapping = json.loads(self.field_mapping) if self.field_mapping else {}
            except ValueError:
                mapping = {}
            for row in parsers.extract_rows(payload, self.leads_json_path):
                if isinstance(row, dict):
                    p = parsers.map_portal_row(row, mapping, code)
                    out.append((p['external_ref'], 'lead', p))
        return out


REQUIRED_FIELDS = {'api_key', 'api_secret', 'verify_token', 'access_token'}
