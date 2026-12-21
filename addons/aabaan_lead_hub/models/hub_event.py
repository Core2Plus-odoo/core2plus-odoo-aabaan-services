# -*- coding: utf-8 -*-
import hashlib
import json
import logging
from datetime import timedelta

import psycopg2
import requests
from markupsafe import Markup

from odoo import api, fields, models, tools
from odoo.fields import Domain
from odoo.exceptions import UserError

from ..tools import parsers
from .hub_channel import RE_PORTAL

_logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 5
GRAPH_VERSION_PARAM = 'aabaan_lead_hub.graph_version'
# Optional: the fields to ask Meta for on a lead, comma-separated (for example
# "created_time,id,ad_id,form_id,field_data,platform"). Empty: Meta's default.
# Not set at install: an unknown field name makes Meta refuse the whole call.
META_FIELDS_PARAM = 'aabaan_lead_hub.meta_lead_fields'
RETENTION_PARAM = 'aabaan_lead_hub.payload_retention_days'
# Kinds that call the source back. They are never processed inside the
# source's own call: Meta expects its answer within seconds.
ASYNC_KINDS = ('meta_fetch',)


class HubEvent(models.Model):
    _name = 'lead.hub.event'
    _description = 'Lead Hub Event'
    _order = 'id desc'

    channel_id = fields.Many2one('lead.hub.channel', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(related='channel_id.company_id', store=True, index=True)
    kind = fields.Char(required=True)
    external_id = fields.Char('Source reference', index=True)
    data = fields.Text(help='What the source sent. Erased after the retention period.')
    state = fields.Selection(
        [('received', 'Received'), ('processed', 'Processed'), ('duplicate', 'Duplicate'),
         ('ignored', 'Ignored'), ('failed', 'Failed')],
        string='Status', default='received', index=True, required=True)
    attempts = fields.Integer(readonly=True)
    error = fields.Text('Note', readonly=True)
    lead_id = fields.Many2one('crm.lead', readonly=True, ondelete='set null')
    received_at = fields.Datetime(default=fields.Datetime.now, readonly=True)

    _channel_ext_uniq = models.Constraint(
        'unique(channel_id, external_id)', 'This event was already received.')

    # ---------------------------------------------------------------- intake
    # Not called "_register": every Odoo model class carries an attribute of
    # that name, and the registry sets it to False on the final class, which
    # silently replaces a method of the same name ('bool' is not callable).
    @api.model
    def _ingest(self, channel, entries):
        """Store each event first, then process it. Returns the number stored.

        ``entries`` are (external_id, kind, data) or, when one address serves
        several channels, (external_id, kind, data, channel code).
        """
        created = self.browse()
        for entry in entries:
            external_id, kind, data = entry[:3]
            target, note = channel._route(entry[3] if len(entry) > 3 else None)
            if note:
                # Belongs to a channel that is off or missing: log that it came, keep nothing of it.
                kind, data = 'ignored', {}
            elif kind == 'ignored':
                # Nothing to do with it (a test, an event that is not a lead): say why, keep nothing.
                note, data = (data or {}).get('note'), {}
            raw = json.dumps(data, sort_keys=True)
            external_id = external_id or 'h:' + hashlib.sha1(raw.encode()).hexdigest()
            if self.search_count([('channel_id', '=', target.id), ('external_id', '=', external_id)]):
                continue
            try:
                with self.env.cr.savepoint():
                    created |= self.create({
                        'channel_id': target.id, 'kind': kind, 'external_id': external_id,
                        'data': raw, 'error': note or False,
                        'state': 'ignored' if kind == 'ignored' else 'received'})
            except psycopg2.IntegrityError:
                continue  # the same call arrived twice at once
        (created.channel_id | channel).write({'last_event_at': fields.Datetime.now()})
        waiting = created.filtered(lambda e: e.state == 'received')
        waiting.filtered(lambda e: e.kind not in ASYNC_KINDS)._process()
        if waiting.filtered(lambda e: e.kind in ASYNC_KINDS):
            cron = self.env.ref('aabaan_lead_hub.ir_cron_hub_process', raise_if_not_found=False)
            if cron:
                cron.sudo()._trigger()
        return len(created)

    # ------------------------------------------------------------ processing
    def _process(self):
        for ev in self:
            channel = ev.channel_id.sudo()
            try:
                with self.env.cr.savepoint():
                    lead, state = ev._process_one()
                ev.write({'state': state, 'lead_id': lead.id or False, 'error': False,
                          'attempts': ev.attempts + 1})
                if channel.last_error:
                    channel.write({'last_error': False})
            except Exception as e:  # keep the event, retry later
                _logger.warning('Lead hub event %s failed: %s', ev.id, e)
                ev.write({'state': 'failed', 'error': str(e)[:1000], 'attempts': ev.attempts + 1})
                channel.write({'last_error': str(e)[:200]})

    def action_retry(self):
        self.filtered(lambda e: e.state == 'failed')._process()
        return True

    def _process_one(self):
        self.ensure_one()
        data = json.loads(self.data or '{}')
        if self.kind == 'meta_fetch':
            data = self._fetch_meta_lead(data)
        elif self.kind == 'portal_row':
            ch = self.channel_id.sudo()
            data = parsers.map_portal_row(data.get('row') or {}, ch._mapping(), ch.code)
            if not (data['name'] or data['phone'] or data['email']):
                # Better a failed event that can be retried than an empty lead.
                raise UserError(
                    'No name, phone or email was found under the names the hub looks for. '
                    'Set the field mapping on the channel from the names in "What the source sent", '
                    'then press Retry.')
        return self._upsert_lead(data)

    def _fetch_meta_lead(self, ids):
        """Read a Lead Ads lead from Meta.

        The token travels in a header, never in the address, so it cannot end
        up in an error message, an event note or a log line.
        """
        ch = self.channel_id.sudo()
        version = self.env['ir.config_parameter'].sudo().get_param(GRAPH_VERSION_PARAM)
        if not version:
            raise UserError('Set the system parameter %s (the Graph API version in use, for example v27.0).' % GRAPH_VERSION_PARAM)
        if not ch.access_token:
            raise UserError('%s has no Page access token, so the lead cannot be read from Meta.' % ch.name)
        wanted = self.env['ir.config_parameter'].sudo().get_param(META_FIELDS_PARAM)
        try:
            resp = requests.get('https://graph.facebook.com/%s/%s' % (version, ids['leadgen_id']),
                                params={'fields': wanted} if wanted else None,
                                headers={'Authorization': 'Bearer %s' % ch.access_token}, timeout=15)
        except requests.RequestException as e:
            raise UserError('Meta could not be reached (%s).' % type(e).__name__)
        try:
            body = resp.json()
        except ValueError:
            body = {}
        if resp.status_code >= 400 or not isinstance(body, dict) or body.get('error'):
            err = body.get('error') if isinstance(body, dict) else None
            reason = err.get('message') if isinstance(err, dict) else None
            raise UserError('Meta refused to give the lead (HTTP %s): %s' % (
                resp.status_code, reason or 'no reason given'))
        parsed = parsers.parse_meta_lead(body)
        parsed['external_ref'] = parsed['external_ref'] or 'meta:%s' % ids['leadgen_id']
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
            # phone_sanitized as well: once an agent edits the number, Odoo
            # reformats "phone" with spaces and only the sanitized copy still
            # equals what the source sends.
            same_person.append(Domain('phone_sanitized', '=', parsed['phone'])
                               | Domain('phone', '=', parsed['phone']))
        if parsed.get('email'):
            email = tools.email_normalize(parsed['email']) or parsed['email'].strip().lower()
            same_person.append(Domain('email_normalized', '=', email))
        if same_person:
            # Open = active and not won. A lead that has no stage at all is open too:
            # without that branch it is never matched and the person gets a second lead.
            domain = (Domain('company_id', '=', company.id) & Domain('active', '=', True)
                      & (Domain('stage_id', '=', False) | Domain('stage_id.is_won', '=', False))
                      & Domain.OR(same_person))
            found = Lead.search(domain, limit=1, order='id desc')
            if found:
                found.message_post(body=Markup('<b>Repeat enquiry from %s</b><br/>%s') % (
                    ch.name, parsed.get('message') or ''))
                return found, 'duplicate'
        return self._create_lead(ch, company, parsed), 'processed'

    def _create_lead(self, ch, company, parsed):
        env = self.env
        team = ch.team_id or env['crm.team'].sudo().search(
            [('re_is_real_estate', '=', True), ('company_id', 'in', [company.id, False])],
            limit=1, order='company_id')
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
        # What the enquirer said they want (Google lead forms ask for it).
        if parsed.get('areas'):
            vals['re_areas'] = parsed['areas']
        if parsed.get('bedrooms'):
            vals['re_bedrooms'] = parsed['bedrooms']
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
    def _cron_process(self):
        """Events waiting for a call back to the source, and failed ones that may still succeed."""
        self.search([('state', 'in', ('received', 'failed')), ('attempts', '<', MAX_ATTEMPTS)],
                    limit=100, order='id')._process()

    @api.model
    def _cron_purge_payloads(self):
        days = int(self.env['ir.config_parameter'].sudo().get_param(RETENTION_PARAM, 90))
        cutoff = fields.Datetime.now() - timedelta(days=days)
        old = self.search([('received_at', '<', cutoff), ('state', '!=', 'failed'), ('data', '!=', '{}')])
        old.write({'data': '{}'})
