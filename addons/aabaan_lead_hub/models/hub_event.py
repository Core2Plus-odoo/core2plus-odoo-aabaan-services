# -*- coding: utf-8 -*-
import hashlib
import json
import logging
from datetime import timedelta

import psycopg2
import requests
from markupsafe import Markup

from odoo import api, fields, models, tools
from odoo.exceptions import UserError

from ..tools import parsers
from .hub_channel import RE_PORTAL

_logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 5
GRAPH_VERSION_PARAM = 'aabaan_lead_hub.graph_version'
RETENTION_PARAM = 'aabaan_lead_hub.payload_retention_days'


class HubEvent(models.Model):
    _name = 'lead.hub.event'
    _description = 'Lead Hub Event'
    _order = 'id desc'

    channel_id = fields.Many2one('lead.hub.channel', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(related='channel_id.company_id', store=True, index=True)
    kind = fields.Char(required=True)
    external_id = fields.Char(index=True)
    data = fields.Text(help='What the source sent, reduced to the fields the hub reads. Erased after the retention period.')
    state = fields.Selection(
        [('received', 'Received'), ('processed', 'Processed'), ('duplicate', 'Duplicate'),
         ('ignored', 'Ignored'), ('failed', 'Failed')], default='received', index=True, required=True)
    attempts = fields.Integer(readonly=True)
    error = fields.Text(readonly=True)
    lead_id = fields.Many2one('crm.lead', readonly=True, ondelete='set null')
    received_at = fields.Datetime(default=fields.Datetime.now, readonly=True)

    _channel_ext_uniq = models.Constraint(
        'unique(channel_id, external_id)', 'This event was already received.')

    # ---------------------------------------------------------------- intake
    @api.model
    def _register(self, channel, entries):
        """Store each event first, then process it. Returns the number stored."""
        created = self.browse()
        for external_id, kind, data in entries:
            raw = json.dumps(data, sort_keys=True)
            external_id = external_id or 'h:' + hashlib.sha1(raw.encode()).hexdigest()
            if self.search_count([('channel_id', '=', channel.id), ('external_id', '=', external_id)]):
                continue
            try:
                with self.env.cr.savepoint():
                    created |= self.create({
                        'channel_id': channel.id, 'kind': kind, 'external_id': external_id,
                        'data': raw, 'state': 'ignored' if kind == 'ignored' else 'received'})
            except psycopg2.IntegrityError:
                continue  # the same call arrived twice at once
        channel.write({'last_event_at': fields.Datetime.now()})
        created.filtered(lambda e: e.state == 'received')._process()
        return len(created)

    # ------------------------------------------------------------ processing
    def _process(self):
        for ev in self:
            try:
                with self.env.cr.savepoint():
                    lead, state = ev._process_one()
                ev.write({'state': state, 'lead_id': lead.id or False, 'error': False,
                          'attempts': ev.attempts + 1})
            except Exception as e:  # keep the event, retry later
                _logger.warning('Lead hub event %s failed: %s', ev.id, e)
                ev.write({'state': 'failed', 'error': str(e)[:1000], 'attempts': ev.attempts + 1})
                ev.channel_id.sudo().write({'last_error': str(e)[:200]})

    def action_retry(self):
        self.filtered(lambda e: e.state == 'failed')._process()
        return True

    def _process_one(self):
        self.ensure_one()
        data = json.loads(self.data or '{}')
        if self.kind == 'meta_fetch':
            data = self._fetch_meta_lead(data)
        return self._upsert_lead(data)

    def _fetch_meta_lead(self, ids):
        ch = self.channel_id.sudo()
        version = self.env['ir.config_parameter'].sudo().get_param(GRAPH_VERSION_PARAM)
        if not version:
            raise UserError('Set the system parameter %s (the Graph API version in use, for example v23.0).' % GRAPH_VERSION_PARAM)
        resp = requests.get('https://graph.facebook.com/%s/%s' % (version, ids['leadgen_id']),
                            params={'access_token': ch.access_token}, timeout=15)
        resp.raise_for_status()
        parsed = parsers.parse_meta_lead(resp.json())
        parsed['extra'].update({k: v for k, v in ids.items() if v})
        return parsed

    def _upsert_lead(self, parsed):
        self.ensure_one()
        ch = self.channel_id.sudo()
        company = ch.company_id
        Lead = self.env['crm.lead'].sudo().with_company(company).with_context(active_test=False)
        ref = parsed.get('external_ref')
        if ref:
            found = Lead.search([('hub_channel_id', '=', ch.id), ('hub_external_ref', '=', ref)], limit=1)
            if found:
                return found, 'duplicate'
        thread = parsed.get('thread_key')
        if thread:
            found = Lead.search([('hub_channel_id', '=', ch.id), ('hub_thread_key', '=', thread)],
                                limit=1, order='id desc')
            if found:
                found.message_post(body=Markup('<b>New message</b><br/>%s') % (parsed.get('message') or ''))
                return found, 'processed'
        same_person = []
        if parsed.get('phone'):
            same_person.append(('phone', '=', parsed['phone']))
        if parsed.get('email'):
            same_person.append(('email_from', '=ilike', parsed['email']))
        if same_person:
            domain = [('company_id', '=', company.id), ('active', '=', True),
                      ('stage_id.is_won', '=', False)] + ['|'] * (len(same_person) - 1) + same_person
            found = Lead.search(domain, limit=1)
            if found:
                found.message_post(body=Markup('<b>Repeat enquiry from %s</b><br/>%s') % (
                    ch.name, parsed.get('message') or ''))
                return found, 'duplicate'
        return self._create_lead(ch, company, parsed), 'processed'

    def _create_lead(self, ch, company, parsed):
        env = self.env
        team = ch.team_id or env['crm.team'].sudo().search(
            [('re_is_real_estate', '=', True), ('company_id', 'in', [company.id, False])], limit=1)
        unit = env['re.unit']
        if parsed.get('property_ref'):
            unit = env['re.unit'].sudo().search(
                [('reference', '=', parsed['property_ref']), '|',
                 ('company_id', '=', False), ('company_id', '=', company.id)], limit=1)
        contact = parsed.get('name') or 'Enquiry'
        vals = {
            'type': 'opportunity',
            'name': '%s · %s' % (contact, unit.display_name if unit else ch.name),
            'contact_name': contact,
            'email_from': parsed.get('email') or False,
            'phone': parsed.get('phone') or False,
            'description': tools.plaintext2html(parsed.get('message') or ''),
            'company_id': company.id,
            'team_id': team.id or False,
            'user_id': ch.user_id.id or False,
            'source_id': ch.source_id.id or False,
            're_portal': RE_PORTAL.get(ch.code, 'other'),
            're_temperature': 'warm',
            're_unit_id': unit.id or False,
            'hub_channel_id': ch.id,
            'hub_external_ref': parsed.get('external_ref') or False,
            'hub_thread_key': parsed.get('thread_key') or False,
        }
        if unit:
            vals.update({
                're_unit_type': unit.unit_type, 're_emirate': unit.emirate, 're_bedrooms': unit.bedrooms,
                're_purpose': 'rent' if unit.purpose == 'rent' else 'buy',
                're_shortlist_ids': [(4, unit.id)]})
        lead = env['crm.lead'].sudo().with_company(company).create(vals)
        extra = parsed.get('extra') or {}
        if extra:
            lead.message_post(body='Source details: ' + ', '.join('%s=%s' % kv for kv in sorted(extra.items())))
        return lead

    # ------------------------------------------------------------------ crons
    @api.model
    def _cron_retry_failed(self):
        self.search([('state', '=', 'failed'), ('attempts', '<', MAX_ATTEMPTS)], limit=100)._process()

    @api.model
    def _cron_purge_payloads(self):
        days = int(self.env['ir.config_parameter'].sudo().get_param(RETENTION_PARAM, 90))
        cutoff = fields.Datetime.now() - timedelta(days=days)
        old = self.search([('received_at', '<', cutoff), ('state', '!=', 'failed'), ('data', '!=', '{}')])
        old.write({'data': '{}'})
