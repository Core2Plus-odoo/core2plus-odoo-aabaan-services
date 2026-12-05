# -*- coding: utf-8 -*-
import base64
import hmac
import json
import uuid

from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import file_open

from ..tools import parsers
from .hub_specs import EVIDENCE_LABEL, SPECS

CODES = [
    ('bayut', 'Bayut'),
    ('dubizzle', 'Dubizzle'),
    ('property_finder', 'Property Finder'),
    ('google_ads', 'Google Ads lead forms'),
    ('facebook_leads', 'Facebook & Instagram Lead Ads'),
    ('messenger', 'Facebook Messenger'),
    ('instagram_dm', 'Instagram Direct'),
    ('whatsapp', 'WhatsApp'),
]
CATEGORY = {
    'bayut': 'portal', 'dubizzle': 'portal', 'property_finder': 'portal',
    'google_ads': 'ads', 'facebook_leads': 'ads',
    'messenger': 'messaging', 'instagram_dm': 'messaging', 'whatsapp': 'messaging',
}
META_CODES = ('facebook_leads', 'messenger', 'instagram_dm', 'whatsapp')
# What must be filled before a channel can be switched on. A portal needs
# nothing here: its shared key is optional, because a portal that cannot send
# a header is checked by its address alone (see _authenticate).
REQUIRED = {
    'bayut': [], 'dubizzle': [], 'property_finder': [],
    'google_ads': ['api_key'],
    'facebook_leads': ['api_secret', 'verify_token', 'access_token'],
    'messenger': ['api_secret', 'verify_token'],
    'instagram_dm': ['api_secret', 'verify_token'],
    'whatsapp': ['api_secret', 'verify_token'],
}
REQUIRED_FIELDS = {'api_key', 'api_secret', 'verify_token', 'access_token'}
# Value of crm.lead.re_portal (Aabaan Real Estate) for each channel.
RE_PORTAL = {
    'bayut': 'bayut', 'dubizzle': 'dubizzle', 'property_finder': 'propertyfinder',
    'google_ads': 'google', 'facebook_leads': 'meta',
    'messenger': 'meta', 'instagram_dm': 'meta', 'whatsapp': 'whatsapp',
}
STATES = [
    ('todo', 'Needs setup'),
    ('ready', 'Ready to switch on'),
    ('waiting', 'On, nothing received yet'),
    ('live', 'Live'),
    ('error', 'Needs attention'),
]
ADMIN = 'aabaan_lead_hub.group_hub_admin'


def _same(a, b):
    return bool(a) and bool(b) and hmac.compare_digest(str(a).encode(), str(b).encode())


def _default_logo(code):
    """The tile shipped with the module, until the source's own logo is uploaded."""
    try:
        with file_open('aabaan_lead_hub/static/img/channels/%s.png' % code, 'rb') as f:
            return base64.b64encode(f.read())
    except (FileNotFoundError, OSError):
        return False


class HubChannel(models.Model):
    _name = 'lead.hub.channel'
    _description = 'Lead Hub Channel'
    _inherit = ['mail.thread']
    _order = 'sequence, id'

    name = fields.Char(required=True, tracking=True)
    code = fields.Selection(CODES, string='Source', required=True, index=True)
    category = fields.Selection(
        [('portal', 'Property portal'), ('ads', 'Ads'), ('messaging', 'Messaging')],
        string='Type', compute='_compute_category', store=True)
    sequence = fields.Integer(default=10)
    logo = fields.Image('Logo', max_width=256, max_height=256,
                        help='Upload the source\'s official logo. A plain tile is used until then.')
    enabled = fields.Boolean('Switched on', default=False, tracking=True,
                             help='A channel that is off refuses every call to its address.')
    company_id = fields.Many2one('res.company', required=True, index=True,
                                 default=lambda s: s._default_company())

    token = fields.Char(readonly=True, copy=False, index=True, groups=ADMIN,
                        default=lambda s: uuid.uuid4().hex)
    webhook_url = fields.Char('Address', compute='_compute_webhook_url', groups=ADMIN,
                              compute_sudo=True)
    api_key = fields.Char('Shared key', groups=ADMIN,
                          help='Portals: optional, sent with each call. Google Ads: the Key set on the lead form webhook.')
    api_secret = fields.Char('App secret', groups=ADMIN, help='Meta app secret, used to check each call.')
    verify_token = fields.Char('Verify token', groups=ADMIN,
                               help='Any text of your choice. Type the same text into the Meta webhook setup.')
    access_token = fields.Char('Page access token', groups=ADMIN,
                               help='Used to read Lead Ads answers from Meta.')
    account_ref = fields.Char('Account / Page ID', help='The account this channel belongs to at the source.')
    leads_json_path = fields.Char('Leads list key',
                                  help='Portals: key holding the list of leads in the call, for example "data".')
    field_mapping = fields.Text('Field mapping (JSON)',
                                help='Portals: maps lead fields to the portal keys, for example {"external_ref": "lead_id", "property_ref": "reference"}.')

    source_id = fields.Many2one('utm.source', string='Lead source')
    team_id = fields.Many2one('crm.team', string='Sales team',
                              domain="[('company_id', 'in', [company_id, False])]",
                              help='Empty: the real-estate team of the company.')
    user_id = fields.Many2one('res.users', string='Assign to',
                              help='Empty: the lead goes to the pool for the team to pick up.')
    last_event_at = fields.Datetime('Last received', readonly=True)
    last_error = fields.Char('Last problem', readonly=True)
    event_ids = fields.One2many('lead.hub.event', 'channel_id')
    event_count = fields.Integer('Events', compute='_compute_counts')
    failed_count = fields.Integer('Failed', compute='_compute_counts')
    lead_count = fields.Integer('Leads', compute='_compute_counts')

    setup_state = fields.Selection(STATES, string='Status', compute='_compute_setup_state', store=True)
    setup_hint = fields.Char('Next step', compute='_compute_guide', compute_sudo=True)
    guide_html = fields.Html('What this source needs', compute='_compute_guide', compute_sudo=True)

    _code_company_uniq = models.Constraint(
        'unique(code, company_id)', 'This channel already exists for the company.')
    _token_uniq = models.Constraint('unique(token)', 'Address token must be unique.')

    # --------------------------------------------------------------- defaults
    @api.model
    def _default_company(self):
        """The company of the real-estate team, as Aabaan Real Estate does for projects.

        Unlike there, a superuser gets that company too: the install hook runs
        as OdooBot, who usually belongs to the first company only, and the
        channels must not land in the facility-management company.
        """
        team = self.env.ref('aabaan_real_estate.crm_team_real_estate', raise_if_not_found=False)
        company = team.sudo().company_id if team else False
        if company and (self.env.su or company in self.env.user.company_ids):
            return company
        return self.env.company

    # ---------------------------------------------------------------- computes
    @api.depends('code')
    def _compute_category(self):
        for ch in self:
            ch.category = CATEGORY.get(ch.code)

    @api.depends('token')
    def _compute_webhook_url(self):
        base = self.env['ir.config_parameter'].sudo().get_param('web.base.url') or ''
        for ch in self:
            ch.webhook_url = '%s/lead-hub/%s' % (base, ch.token) if ch.token else False

    def _compute_counts(self):
        events = self.env['lead.hub.event'].sudo()._read_group(
            [('channel_id', 'in', self.ids)], ['channel_id', 'state'], ['__count'])
        total, failed = {}, {}
        for channel, state, count in events:
            total[channel.id] = total.get(channel.id, 0) + count
            if state == 'failed':
                failed[channel.id] = count
        leads = dict(
            (channel.id, count) for channel, count in self.env['crm.lead'].sudo().with_context(
                active_test=False)._read_group(
                [('hub_channel_id', 'in', self.ids)], ['hub_channel_id'], ['__count']))
        for ch in self:
            ch.event_count = total.get(ch.id, 0)
            ch.failed_count = failed.get(ch.id, 0)
            ch.lead_count = leads.get(ch.id, 0)

    def _missing_fields(self):
        """Labels of what is still empty among the things this source cannot work without."""
        self.ensure_one()
        ch = self.sudo()
        return [ch._fields[f].string for f in REQUIRED.get(ch.code, []) if not ch[f]]

    @api.depends('enabled', 'code', 'api_key', 'api_secret', 'verify_token', 'access_token',
                 'last_error', 'last_event_at')
    def _compute_setup_state(self):
        for ch in self:
            if not ch.enabled:
                ch.setup_state = 'todo' if ch._missing_fields() else 'ready'
            elif ch.last_error:
                ch.setup_state = 'error'
            else:
                ch.setup_state = 'live' if ch.last_event_at else 'waiting'

    @api.depends('setup_state', 'code', 'name', 'api_key', 'api_secret', 'verify_token',
                 'access_token', 'last_error')
    def _compute_guide(self):
        for ch in self:
            spec = SPECS.get(ch.code) or {}
            missing = ch._missing_fields()
            if ch.setup_state == 'todo':
                hint = 'Missing: %s' % ', '.join(missing)
            elif ch.setup_state == 'ready':
                hint = spec.get('hint') or 'Ready to switch on'
            elif ch.setup_state == 'waiting':
                hint = 'Switched on. Nothing received yet.'
            elif ch.setup_state == 'error':
                hint = ch.last_error
            else:
                hint = 'Receiving leads'
            ch.setup_hint = hint
            ch.guide_html = ch._render_guide(spec, missing) if spec else False

    def _render_guide(self, spec, missing):
        """The "What this source needs" page: the spec, with a tick on what the hub can check."""
        self.ensure_one()
        ch = self.sudo()
        ok = Markup('<i class="fa fa-check-circle text-success me-2" title="Done"></i>')
        no = Markup('<i class="fa fa-circle-o text-warning me-2" title="To do"></i>')

        def bullets(items):
            return Markup('<ul class="mb-3">%s</ul>') % Markup('').join(
                Markup('<li>%s</li>') % item for item in items)

        def section(title, body):
            return Markup('<h4 class="mt-3 mb-2">%s</h4>%s') % (title, body)

        checks = []
        for fname in REQUIRED.get(ch.code, []):
            label = ch._fields[fname].string
            checks.append(Markup('<li class="list-unstyled">%s%s</li>') % (
                ok if ch[fname] else no, label))
        if ch.category == 'portal':
            checks.append(Markup('<li class="list-unstyled">%s%s</li>') % (
                ok if ch.api_key else no, 'Shared key (optional, recommended)'))
        checks.append(Markup('<li class="list-unstyled">%s%s</li>') % (
            ok if ch.enabled else no, 'Channel switched on'))
        checks.append(Markup('<li class="list-unstyled">%s%s</li>') % (
            ok if ch.last_event_at else no, 'First call received'))

        parts = [
            Markup('<p class="lead mb-2">%s</p>') % spec.get('summary', ''),
            Markup('<p class="text-muted small">%s</p>') % EVIDENCE_LABEL.get(spec.get('evidence'), ''),
            section('What you need from %s' % ch.name, bullets(spec.get('needs', []))),
            section('What to give %s' % ch.name, bullets(spec.get('give', []))),
            section('What the hub can see',
                    Markup('<ul class="ps-0 mb-3">%s</ul>') % Markup('').join(checks)),
            section('How each call is checked', Markup('<p>%s</p>') % spec.get('checks', '')),
        ]
        if spec.get('account_help'):
            parts.append(Markup('<p><strong>Account / Page ID:</strong> %s</p>') % spec['account_help'])
        if spec.get('notes'):
            parts.append(section('Good to know', bullets(spec['notes'])))
        if spec.get('links'):
            parts.append(section('Source documentation', bullets(
                Markup('<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>') % (url, label)
                for label, url in spec['links'])))
        return Markup('<div class="o_lead_hub_guide">%s</div>') % Markup('').join(parts)

    # ------------------------------------------------------------------- CRUD
    @api.model_create_multi
    def create(self, vals_list):
        labels = dict(CODES)
        for vals in vals_list:
            code = vals.get('code')
            if not code:
                continue
            vals.setdefault('name', labels.get(code))
            if not vals.get('logo'):
                vals['logo'] = _default_logo(code)
        records = super().create(vals_list)
        records.filtered('enabled')._check_can_enable()
        return records

    def write(self, vals):
        if 'code' in vals and any(ch.code != vals['code'] for ch in self):
            raise UserError('The source of a channel cannot be changed. Create a channel for the other source.')
        res = super().write(vals)
        if vals.get('enabled') or REQUIRED_FIELDS & set(vals):
            self.filtered('enabled')._check_can_enable()
        return res

    def _check_can_enable(self):
        for ch in self:
            missing = ch._missing_fields()
            if missing:
                raise UserError('Fill in %s before switching on %s.' % (', '.join(missing), ch.name))

    # ----------------------------------------------------------------- actions
    def action_switch_on(self):
        self.write({'enabled': True, 'last_error': False})
        return True

    def action_switch_off(self):
        self.write({'enabled': False})
        return True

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

    def action_open_failed(self):
        action = self.action_open_events()
        action['domain'] = [('channel_id', '=', self.id), ('state', '=', 'failed')]
        return action

    def action_open_leads(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': self.name, 'res_model': 'crm.lead',
            'view_mode': 'list,kanban,form', 'domain': [('hub_channel_id', '=', self.id)],
            'context': {'active_test': False},
        }

    @api.model
    def _add_standard_channels(self, company=None):
        """Create the channels the company does not have yet, all switched off."""
        company = company or self._default_company()
        have = set(self.sudo().with_context(active_test=False).search(
            [('company_id', '=', company.id)]).mapped('code'))
        vals_list = [
            {'code': code, 'name': label, 'company_id': company.id, 'sequence': 10 * (i + 1)}
            for i, (code, label) in enumerate(CODES) if code not in have]
        return self.create(vals_list)

    @api.model
    def action_add_standard_channels(self):
        self._add_standard_channels()
        return self.env['ir.actions.act_window']._for_xml_id('aabaan_lead_hub.action_hub_channel')

    # ------------------------------------------------------------------ intake
    def _authenticate(self, body, headers, payload, params=None):
        """True when the call really comes from the source (body is bytes)."""
        self.ensure_one()
        if self.code == 'google_ads':
            return parsers.check_google_key(payload if isinstance(payload, dict) else {}, self.api_key)
        if self.code in META_CODES:
            return parsers.verify_meta_signature(body, self.api_secret, headers.get('X-Hub-Signature-256'))
        if not self.api_key:
            return True  # a portal that cannot send a key: the address is the secret
        key = (headers.get('X-Lead-Hub-Key')
               or (headers.get('Authorization') or '').replace('Bearer ', '', 1)
               or (params or {}).get('key'))
        return _same(key, self.api_key)

    def _split_events(self, payload):
        """Turn one call into a list of (external_id, kind, data, channel code)."""
        self.ensure_one()
        out = []
        code = self.code
        if code == 'google_ads' and isinstance(payload, dict):
            if payload.get('is_test'):
                return [('gads:test:%s' % payload.get('lead_id', ''), 'ignored', {}, code)]
            parsed = parsers.parse_google_ads(payload)
            out.append((parsed['external_ref'], 'lead', parsed, code))
        elif code in META_CODES and isinstance(payload, dict):
            for target, external_id, kind, data in parsers.iter_meta_events(payload, code):
                out.append((external_id, kind, data, target))
        elif code not in META_CODES and code != 'google_ads':
            try:
                mapping = json.loads(self.field_mapping) if self.field_mapping else {}
            except ValueError:
                mapping = {}
            for row in parsers.extract_rows(payload, self.leads_json_path):
                if isinstance(row, dict):
                    p = parsers.map_portal_row(row, mapping, code)
                    out.append((p['external_ref'], 'lead', p, code))
        return out

    def _route(self, code):
        """The channel an event belongs to, and why not when it has none.

        One Meta app delivers several channels' events to a single address, so
        the channel that received the call is not always the one that owns it.
        """
        self.ensure_one()
        if not code or code == self.code:
            return self, False
        label = dict(CODES).get(code, code)
        sibling = self.sudo().search(
            [('company_id', '=', self.company_id.id), ('code', '=', code)], limit=1)
        if not sibling:
            return self, 'No %s channel exists for this company.' % label
        if not sibling.enabled:
            return self, '%s is switched off.' % label
        return sibling, False
