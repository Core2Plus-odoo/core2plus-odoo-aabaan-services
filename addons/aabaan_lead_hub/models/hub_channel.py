# -*- coding: utf-8 -*-
import base64
import hmac
import json
import uuid

import requests
from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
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
# Property Finder Enterprise API (api-docs.propertyfinder.net, read 5 Dec 2026).
# Project leads never send lead.created, so all three events are needed.
PF_BASE = 'https://atlas.propertyfinder.com'
PF_BASE_PARAM = 'aabaan_lead_hub.pf_base_url'
PF_EVENTS = ('lead.created', 'lead.updated', 'lead.assigned')
PF_SECRET_MAX = 32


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
                          help='Portals: optional, proves a call comes from the source. '
                               'Property Finder: the webhook secret, at most 32 characters. '
                               'Google Ads: the Key set on the lead form webhook.')
    source_api_key = fields.Char('Source API key', groups=ADMIN,
                                 help='The key the source issued for its own API. Property Finder: the API key '
                                      'created in PF Expert, Developer Resources.')
    source_api_secret = fields.Char('Source API secret', groups=ADMIN,
                                    help='The secret that goes with the source API key.')
    source_subscribed_at = fields.Datetime(
        'Registered at the source', readonly=True, copy=False,
        help='When the source last accepted this channel\'s address. Emptied when the address or '
             'the shared key changes: the source then has to be given the new one.')
    api_secret = fields.Char('App secret', groups=ADMIN, help='Meta app secret, used to check each call.')
    verify_token = fields.Char('Verify token', groups=ADMIN,
                               help='Any text of your choice. Type the same text into the Meta webhook setup.')
    access_token = fields.Char('Page access token', groups=ADMIN,
                               help='Used to read Lead Ads answers from Meta.')
    account_ref = fields.Char('Account / Page ID', help='The account this channel belongs to at the source.')
    leads_json_path = fields.Char('Leads list key',
                                  help='Portals: key holding the list of leads in the call, for example "data".')
    field_mapping = fields.Text('Field mapping (JSON)',
                                help='Portals: the portal\'s own names for the lead fields name, phone, email, message, '
                                     'external_ref and property_ref. A dot goes into a nested value and a number picks '
                                     'from a list ("sender.contacts.0.value"). Several names in square brackets are '
                                     'tried in turn.')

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
    def _real_estate_company(self):
        """The company of the real-estate sales team. Empty when the team has none."""
        team = self.env.ref('aabaan_real_estate.crm_team_real_estate', raise_if_not_found=False)
        return team.sudo().company_id if team else self.env['res.company']

    @api.model
    def _default_company(self):
        """The company of the real-estate team, as Aabaan Real Estate does for
        projects; the company the user is working in when that team has none."""
        company = self._real_estate_company()
        if company and (self.env.su or company in self.env.user.company_ids):
            return company
        return self.env.company

    @api.model
    def _install_company(self):
        """Where the standard channels go at install; empty when that would be a guess.

        The real-estate team's company, or the only company of the database.
        Never "the current company": at install that is OdooBot's, and on the
        production database the hook put all eight channels in the
        facility-management company because the team had no company.
        """
        company = self._real_estate_company()
        if company:
            return company
        companies = self.env['res.company'].sudo().search([], limit=2)
        return companies if len(companies) == 1 else self.env['res.company']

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

    def _pf_next_step(self):
        """Property Finder is the one source the hub registers itself with: what is left to do."""
        ch = self.sudo()
        if ch.code != 'property_finder' or ch.source_subscribed_at:
            return False
        if not (ch.source_api_key and ch.source_api_secret):
            return 'Enter the Property Finder API key and secret'
        if not ch.enabled:
            return 'Test the key, then switch on and subscribe'
        return 'Press "Subscribe at Property Finder"'

    @api.depends('setup_state', 'code', 'name', 'enabled', 'api_key', 'api_secret', 'verify_token',
                 'access_token', 'source_api_key', 'source_api_secret', 'source_subscribed_at', 'last_error')
    def _compute_guide(self):
        for ch in self:
            spec = SPECS.get(ch.code) or {}
            missing = ch._missing_fields()
            if ch.setup_state == 'todo':
                hint = 'Missing: %s' % ', '.join(missing)
            elif ch.setup_state == 'error':
                hint = ch.last_error
            elif ch.setup_state == 'live':
                hint = 'Receiving leads'
            elif ch._pf_next_step():
                hint = ch._pf_next_step()
            elif ch.setup_state == 'ready':
                hint = spec.get('hint') or 'Ready to switch on'
            else:
                hint = 'Switched on. Nothing received yet.'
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
        if ch.code == 'property_finder':
            checks.append(Markup('<li class="list-unstyled">%s%s</li>') % (
                ok if ch.source_api_key and ch.source_api_secret else no,
                'Property Finder API key and secret'))
            checks.append(Markup('<li class="list-unstyled">%s%s</li>') % (
                ok if ch.source_subscribed_at else no, 'Address registered at Property Finder'))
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
        stale = self.browse()
        if 'api_key' in vals and 'source_subscribed_at' not in vals:
            # The source keeps signing with the key it was given at registration.
            stale = self.sudo().filtered(
                lambda ch: ch.source_subscribed_at and (ch.api_key or False) != (vals['api_key'] or False))
        res = super().write(vals)
        if stale:
            super(HubChannel, stale).write({'source_subscribed_at': False})
        if vals.get('enabled') or REQUIRED_FIELDS & set(vals):
            self.filtered('enabled')._check_can_enable()
        return res

    def _check_can_enable(self):
        for ch in self:
            missing = ch._missing_fields()
            if missing:
                raise UserError('Fill in %s before switching on %s.' % (', '.join(missing), ch.name))

    @api.constrains('api_key', 'code')
    def _check_pf_secret_length(self):
        for ch in self.sudo():
            if ch.code == 'property_finder' and ch.api_key and len(ch.api_key) > PF_SECRET_MAX:
                raise ValidationError(
                    'Property Finder accepts a webhook secret of at most %s characters.' % PF_SECRET_MAX)

    def _mapping(self):
        """The portal's own names for the lead fields, as set on the channel."""
        self.ensure_one()
        try:
            mapping = json.loads(self.field_mapping) if self.field_mapping else {}
        except ValueError:
            mapping = {}
        return mapping if isinstance(mapping, dict) else {}

    # ----------------------------------------------------------------- actions
    def action_switch_on(self):
        self.write({'enabled': True, 'last_error': False})
        return True

    def action_switch_off(self):
        self.write({'enabled': False})
        return True

    def action_regenerate_token(self):
        for ch in self:
            ch.write({'token': uuid.uuid4().hex, 'source_subscribed_at': False})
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

    # ------------------------------------------------------- Property Finder
    def _scrub(self, text):
        """What a source answers may be shown and logged, never with a key of ours in it."""
        self.ensure_one()
        ch = self.sudo()
        text = str(text or '')
        for secret in (ch.source_api_key, ch.source_api_secret, ch.api_key, ch.access_token):
            if secret and len(secret) >= 6:  # shorter than that is no secret, and would garble the text
                text = text.replace(secret, '***')
        return text[:300]

    def _pf_call(self, method, path, token=None, payload=None, params=None):
        """One call to Property Finder's Enterprise API. Returns (status, body, reason)."""
        self.ensure_one()
        base = self.env['ir.config_parameter'].sudo().get_param(PF_BASE_PARAM) or PF_BASE
        headers = {'Accept': 'application/json'}
        if token:
            headers['Authorization'] = 'Bearer %s' % token
        try:
            resp = requests.request(method, base.rstrip('/') + path, json=payload, params=params,
                                    headers=headers, timeout=20)
        except requests.RequestException as e:
            # Only the kind of failure: the text of the exception holds the address.
            raise UserError('Property Finder could not be reached (%s).' % type(e).__name__)
        try:
            body = resp.json()
        except ValueError:
            body = {}
        reason = ''
        if isinstance(body, dict):
            reason = next((body[k] for k in ('detail', 'message', 'title', 'error')
                           if isinstance(body.get(k), str) and body[k]), '')
        return resp.status_code, body, self._scrub(reason)

    def _pf_token(self):
        """A Property Finder access token from the API key and secret (it lasts 30 minutes)."""
        self.ensure_one()
        ch = self.sudo()
        if ch.code != 'property_finder':
            raise UserError('Only the Property Finder channel is connected this way.')
        if not (ch.source_api_key and ch.source_api_secret):
            raise UserError('Enter the Property Finder API key and secret first (Connection page).')
        status, body, reason = ch._pf_call('POST', '/v1/auth/token', payload={
            'apiKey': ch.source_api_key, 'apiSecret': ch.source_api_secret})
        token = body.get('accessToken') if isinstance(body, dict) else None
        if status >= 300 or not token:
            raise UserError('Property Finder refused the API key (HTTP %s): %s' % (
                status, reason or 'no reason given'))
        return token

    def _pf_report(self, title, lines, level, message=None):
        """Keep what Property Finder answered in the channel's log, and tell the user."""
        self.message_post(body=Markup('<b>%s</b><br/>%s') % (title, Markup('<br/>').join(lines)))
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'title': title, 'message': message or lines[0], 'type': level,
                       'sticky': level != 'success',
                       'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}},
        }

    def action_pf_test(self):
        """Check the Property Finder key without changing anything there.

        Signs in, asks for one lead and lists the names of its fields, so the
        field mapping can be set before the first real lead. Only the names are
        kept: no value of the lead is stored or shown.
        """
        self.ensure_one()
        self.check_access('write')  # the keys are read as superuser below: administrators only
        ch = self.sudo()
        token = ch._pf_token()
        status, body, reason = ch._pf_call('GET', '/v1/leads', token=token, params={'page': 1, 'perPage': 1})
        if status == 400:  # the paging names are those of its other lists: ask again without them
            status, body, reason = ch._pf_call('GET', '/v1/leads', token=token)
        if status >= 300:
            return self._pf_report('Property Finder key', [
                'The key is accepted, but reading leads was refused (HTTP %s). %s' % (status, reason),
                'Give the key the leads:read scope in PF Expert, Developer Resources.'], 'warning')
        # The first list of objects in the answer. Not the channel's "Leads list key":
        # that one describes the calls Property Finder makes, not this answer.
        rows, _key = parsers.find_rows(body, '')
        if not rows:
            top = ', '.join(sorted(str(k) for k in body)[:20]) if isinstance(body, dict) else ''
            return self._pf_report('Property Finder key', [
                'The key is accepted and leads can be read. No lead came back, so the field names could not be checked.',
                'Names at the top of the answer: %s' % (top or 'none')], 'success')
        mapped = parsers.map_portal_row(rows[0], ch._mapping(), ch.code)
        wanted = (('external_ref', 'lead number'), ('name', 'name'), ('phone', 'phone'), ('email', 'email'),
                  ('message', 'message'), ('property_ref', 'listing reference'))
        found = [label for field, label in wanted if mapped[field]]
        absent = [label for field, label in wanted if not mapped[field]]
        lines = [
            'The key is accepted and leads can be read.',
            'A lead carries these names: %s' % (', '.join(parsers.field_names(rows[0])) or 'none'),
            'With the current field mapping the hub finds: %s.' % (', '.join(found) or 'nothing'),
        ]
        if absent:
            lines.append('Not found in this lead: %s. If Property Finder sends them under another name, '
                         'add that name to the field mapping.' % ', '.join(absent))
        if mapped['name'] or mapped['phone'] or mapped['email']:
            return self._pf_report('Property Finder key', lines, 'success')
        return self._pf_report('Property Finder key', lines, 'warning', message=(
            'The key works, but the hub finds no name, phone or email under the current field mapping. '
            'The names Property Finder uses are in the log: set the mapping from them.'))

    def action_pf_subscribe(self):
        """Ask Property Finder to send new and changed leads to this channel's address.

        One webhook subscription per lead event, signed with the shared key
        when there is one. Project leads never send lead.created, hence all three.
        """
        self.ensure_one()
        self.check_access('write')  # the keys are read as superuser below: administrators only
        ch = self.sudo()
        if ch.code != 'property_finder':
            raise UserError('Only the Property Finder channel is registered this way.')
        if not ch.enabled:
            raise UserError('Switch the channel on first: while it is off, every call from Property Finder is refused.')
        if not (ch.webhook_url or '').startswith('https://'):
            raise UserError('Property Finder can only call a public https address, and this database answers on %s.' % (
                self.env['ir.config_parameter'].sudo().get_param('web.base.url') or 'no address'))
        token = ch._pf_token()
        lines, accepted = [], 0
        for event in PF_EVENTS:
            payload = {'eventId': event, 'callbackUrl': ch.webhook_url}
            if ch.api_key:
                payload['secret'] = ch.api_key
            status, _body, reason = ch._pf_call('POST', '/v1/webhooks', token=token, payload=payload)
            if status < 300:
                accepted += 1
                lines.append('%s: registered' % event)
            else:
                lines.append('%s: refused (HTTP %s) %s' % (event, status, reason))
        if accepted:
            ch.source_subscribed_at = fields.Datetime.now()
        if not ch.api_key:
            lines.append('No shared key is set, so Property Finder does not sign its calls.')
        summary = 'Property Finder registered %s of %s lead events.' % (accepted, len(PF_EVENTS))
        if accepted < len(PF_EVENTS):
            summary += ' Its answers are in the log. The key may lack the scope that allows webhooks.'
        level = 'success' if accepted == len(PF_EVENTS) else ('warning' if accepted else 'danger')
        return self._pf_report('Property Finder subscription', [summary] + lines, level)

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
        """Add the missing channels, and say for which company: it decides who sees the leads."""
        company = self._default_company()
        added = self._add_standard_channels(company)
        if added:
            message = '%s channels were added for %s, all switched off.' % (len(added), company.name)
        else:
            message = '%s already has every standard channel.' % company.name
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'title': 'Lead Hub', 'message': message, 'type': 'success' if added else 'info',
                'next': self.env['ir.actions.act_window']._for_xml_id('aabaan_lead_hub.action_hub_channel'),
            },
        }

    # ------------------------------------------------------------------ intake
    def _authenticate(self, body, headers, payload, params=None):
        """True when the call really comes from the source (body is bytes)."""
        self.ensure_one()
        if self.code == 'google_ads':
            return parsers.check_google_key(payload if isinstance(payload, dict) else {}, self.api_key)
        if self.code in META_CODES:
            # One Meta app serves several channels, and an app that signs in
            # with Instagram signs with its Instagram app secret, not the Meta
            # one. So a call may be signed with the secret of any Meta channel
            # of this company that is switched on.
            siblings = self.sudo().search([
                ('company_id', '=', self.company_id.id), ('code', 'in', META_CODES),
                ('enabled', '=', True), ('id', '!=', self.id)])
            header = headers.get('X-Hub-Signature-256')
            return any(parsers.verify_meta_signature(body, secret, header)
                       for secret in [self.api_secret] + siblings.mapped('api_secret') if secret)
        if not self.api_key:
            return True  # a portal that cannot send a key: the address is the secret
        key = (headers.get('X-Lead-Hub-Key')
               or (headers.get('Authorization') or '').replace('Bearer ', '', 1)
               or (params or {}).get('key'))
        if _same(key, self.api_key):
            return True
        # Or the call is signed with the key: Property Finder's X-Signature,
        # or X-Lead-Hub-Signature for a website or another system of our own.
        signature = headers.get('X-Signature') or headers.get('X-Lead-Hub-Signature')
        return parsers.verify_hex_signature(body, self.api_key, signature)

    def _split_events(self, payload):
        """Turn one call into a list of (external_id, kind, data, channel code)."""
        self.ensure_one()
        out = []
        code = self.code
        if code == 'google_ads' and isinstance(payload, dict):
            if payload.get('is_test'):
                return [('gads:test:%s' % payload.get('lead_id', ''), 'ignored',
                         {'note': 'Test lead sent from Google Ads.'}, code)]
            parsed = parsers.parse_google_ads(payload)
            out.append((parsed['external_ref'], 'lead', parsed, code))
        elif code in META_CODES and isinstance(payload, dict):
            for target, external_id, kind, data in parsers.iter_meta_events(payload, code):
                out.append((external_id, kind, data, target))
        elif code not in META_CODES and code != 'google_ads':
            mapping = self._mapping()
            for row, event_id, event_type in parsers.iter_portal_rows(
                    payload, self.leads_json_path, envelope=code == 'property_finder'):
                event_ref = '%s:event:%s' % (code, event_id) if event_id else ''
                if event_type and not event_type.startswith('lead.'):
                    out.append((event_ref, 'ignored', {'note': 'Not about a lead: %s.' % event_type}, code))
                    continue
                # The row is kept as the portal sent it and read when the event is
                # processed, so a mapping corrected later applies on retry.
                ref = parsers.map_portal_row(row, mapping, code)['external_ref']
                data = {'row': row, 'event': event_type} if event_type else {'row': row}
                out.append((ref or event_ref, 'portal_row', data, code))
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
