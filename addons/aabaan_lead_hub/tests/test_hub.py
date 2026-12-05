# -*- coding: utf-8 -*-
import hashlib
import hmac
import json
import random
import uuid
from unittest.mock import patch

import requests

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import HttpCase, TransactionCase, tagged
from odoo.tools import mute_logger
from odoo.tools.misc import file_open

from ..models.hub_channel import CODES

GET = 'odoo.addons.aabaan_lead_hub.models.hub_event.requests.get'
REQUEST = 'odoo.addons.aabaan_lead_hub.models.hub_channel.requests.request'
EVENT_LOG = 'odoo.addons.aabaan_lead_hub.models.hub_event'
PF_SECRET = 'pf-webhook-secret'
PF_MAPPING = json.dumps({'name': 'sender.name', 'phone': 'sender.contacts.0.value',
                         'property_ref': 'listing.reference'})


def _page(leadgen=None, message=None, sender='9'):
    """A Meta call on the Page object: Lead Ads and Messenger arrive together."""
    entry = []
    if leadgen:
        entry.append({'changes': [{'field': 'leadgen', 'value': {
            'leadgen_id': leadgen, 'page_id': '5', 'form_id': '7'}}]})
    if message:
        entry.append({'messaging': [{'sender': {'id': sender}, 'message': {'mid': message, 'text': 'Hello'}}]})
    return {'object': 'page', 'entry': entry}


class _Answer:
    """Stands in for a requests.Response."""
    def __init__(self, status, body):
        self.status_code = status
        self._body = body

    def json(self):
        return self._body


class HubCase:
    """Helpers shared by the two test classes.

    The channels are the ones the module creates at install, so nothing here
    trips unique(code, company). Every reference, phone number and email is
    unique to the test, so the tests also pass on a database that already
    holds leads and events.
    """

    def _fresh(self):
        self.tag = uuid.uuid4().hex[:8]
        self.phone = '+97150%07d' % random.randrange(10 ** 7)

    def _channel(self, code, **vals):
        Channel = self.env['lead.hub.channel']
        company = Channel._default_company()
        ch = Channel.search([('code', '=', code), ('company_id', '=', company.id)], limit=1)
        if not ch:
            ch = Channel.create({'code': code, 'company_id': company.id})
        ch.write(dict({'last_event_at': False, 'last_error': False}, **vals))
        return ch

    def _pf(self, **vals):
        """The Property Finder channel, as it is before anything is entered."""
        return self._channel('property_finder', **dict({
            'api_key': PF_SECRET, 'enabled': True, 'field_mapping': False, 'leads_json_path': False,
            'source_api_key': False, 'source_api_secret': False, 'source_subscribed_at': False}, **vals))

    def _pf_event(self, kind, lead_id, **entity):
        """A lead as Property Finder's Enterprise API sends it: wrapped in an event."""
        return {'id': 'lead-%s-%s' % (kind, lead_id), 'type': 'lead.%s' % kind,
                'timestamp': '2026-12-05T10:00:00Z',
                'entity': dict({'type': 'lead', 'id': lead_id, 'sender': {
                    'name': 'Mona', 'contacts': [{'type': 'phone', 'value': self.phone}]}}, **entity)}

    def _other_company(self, than):
        """A second company. An existing one when there is one: building a company on
        the full Enterprise stack trips an attendance-overlap check in its calendar."""
        Company = self.env['res.company']
        return Company.search([('id', '!=', than.id)], limit=1) or Company.create({
            'name': 'Hub Test Other', 'resource_calendar_id': self.env.company.resource_calendar_id.id})

    def _ref(self, n):
        return '%s-%s' % (self.tag, n)

    def _parsed(self, ref, **kw):
        d = {'name': 'Ali Khan', 'phone': self.phone, 'email': '%s@example.com' % self.tag,
             'message': 'Interested in 2BR', 'external_ref': ref, 'thread_key': '',
             'property_ref': '', 'extra': {}}
        d.update(kw)
        return d

    def _leads(self, channel):
        """Leads this test created through the channel."""
        return self.env['crm.lead'].with_context(active_test=False).search(
            [('hub_channel_id', '=', channel.id), ('hub_external_ref', 'like', self.tag)])

    def _user(self, login, group, company):
        return self.env['res.users'].create({
            'name': login, 'login': login,
            'company_id': company.id, 'company_ids': [(6, 0, [company.id])],
            'group_ids': [(6, 0, [self.env.ref(group).id, self.env.ref('base.group_user').id])]})


@tagged('post_install', '-at_install')
class TestLeadHub(HubCase, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Event = cls.env['lead.hub.event']
        cls.company = cls.env['lead.hub.channel']._default_company()
        cls.env['ir.config_parameter'].sudo().set_param('aabaan_lead_hub.graph_version', 'v26.0')

    def setUp(self):
        super().setUp()
        self._fresh()
        # Whatever the database already holds is not this test's business.
        self.Event.search([('state', 'in', ('received', 'failed'))]).write({'state': 'ignored'})
        self.bayut = self._channel('bayut', api_key='key-1', enabled=True)

    # ------------------------------------------------------------ the channels
    def test_standard_channels_are_created_once(self):
        Channel = self.env['lead.hub.channel']
        Channel._add_standard_channels(self.company)
        channels = Channel.search([('company_id', '=', self.company.id)])
        self.assertEqual(sorted(channels.mapped('code')), sorted(code for code, _label in CODES))
        self.assertFalse(Channel._add_standard_channels(self.company), 'a second run must add nothing')
        wa = self._channel('whatsapp')
        self.assertTrue(wa.logo, 'every channel starts with a tile')
        self.assertTrue(wa.guide_html)

    def test_install_never_guesses_the_company(self):
        """Found on the staging copy of production: the real-estate team has no
        company there, and the hook, running as OdooBot, put all eight channels
        in the facility-management company."""
        Channel = self.env['lead.hub.channel']
        team = self.env.ref('aabaan_real_estate.crm_team_real_estate')
        other = self._other_company(self.env.company)  # the database now has two companies at least
        team.company_id = False
        self.assertFalse(Channel._install_company(), 'several companies and no rule to pick one: none')
        team.company_id = other
        self.assertEqual(Channel._install_company(), other)
        self.assertEqual(Channel._default_company(), other)

    def test_add_standard_channels_says_for_which_company(self):
        Channel = self.env['lead.hub.channel']
        self.env.ref('aabaan_real_estate.crm_team_real_estate').company_id = False
        other = self._other_company(self.env.company)
        Channel.search([('company_id', '=', other.id)]).unlink()
        first = Channel.with_company(other).action_add_standard_channels()
        self.assertEqual(sorted(Channel.search([('company_id', '=', other.id)]).mapped('code')),
                         sorted(code for code, _label in CODES), 'in the company the user works in')
        self.assertIn('%s channels were added for %s' % (len(CODES), other.name), first['params']['message'])
        self.assertEqual(first['params']['next']['res_model'], 'lead.hub.channel')
        again = Channel.with_company(other).action_add_standard_channels()
        self.assertIn('already has every standard channel', again['params']['message'])

    def test_status_follows_what_is_filled(self):
        wa = self._channel('whatsapp', enabled=False, api_secret=False, verify_token=False)
        self.assertEqual(wa.setup_state, 'todo')
        self.assertEqual(wa.setup_hint, 'Missing: App secret, Verify token')
        with self.assertRaises(UserError), self.cr.savepoint():
            wa.action_switch_on()
        wa.write({'api_secret': 's', 'verify_token': 'v'})
        self.assertEqual(wa.setup_state, 'ready')
        wa.action_switch_on()
        self.assertEqual(wa.setup_state, 'waiting')
        self.Event._ingest(wa, [(self._ref('wa'), 'lead', self._parsed(self._ref('wa')))])
        self.assertEqual(wa.setup_state, 'live')

    def test_guide_is_readable_without_seeing_a_secret(self):
        wa = self._channel('whatsapp', enabled=False, api_secret='top-secret', verify_token=False)
        monitor = self._user('hub_monitor_test', 'aabaan_lead_hub.group_hub_monitor', self.company)
        as_monitor = wa.with_user(monitor)
        guide = str(as_monitor.guide_html)
        self.assertIn('WhatsApp Business Account', guide)
        self.assertIn('Verify token', guide)
        self.assertNotIn('top-secret', guide)
        for secret_field in ('api_secret', 'token', 'webhook_url'):
            with self.assertRaises(AccessError):
                as_monitor.read([secret_field])

    def test_portal_key_is_optional_but_binding_once_set(self):
        self.bayut.api_key = False
        self.assertTrue(self.bayut._authenticate(b'{}', {}, {}), 'no key: the address is the secret')
        self.bayut.api_key = 'key-1'
        self.assertTrue(self.bayut._authenticate(b'{}', {'X-Lead-Hub-Key': 'key-1'}, {}))
        self.assertTrue(self.bayut._authenticate(b'{}', {'Authorization': 'Bearer key-1'}, {}))
        self.assertTrue(self.bayut._authenticate(b'{}', {}, {}, params={'key': 'key-1'}))
        self.assertFalse(self.bayut._authenticate(b'{}', {'X-Lead-Hub-Key': 'nope'}, {}))
        self.assertFalse(self.bayut._authenticate(b'{}', {}, {}))

    # --------------------------------------------------------------- the leads
    def test_lead_created_in_channel_company(self):
        ref = self._ref(1)
        self.assertEqual(self.Event._ingest(self.bayut, [(ref, 'lead', self._parsed(ref))]), 1)
        lead = self.env['crm.lead'].search([('hub_external_ref', '=', ref)])
        self.assertEqual(len(lead), 1)
        self.assertEqual(lead.company_id, self.company)
        self.assertTrue(lead.team_id.re_is_real_estate)
        self.assertEqual(lead.re_portal, 'bayut')

    def test_same_reference_never_twice(self):
        entry = [(self._ref(2), 'lead', self._parsed(self._ref(2)))]
        self.Event._ingest(self.bayut, entry)
        self.assertEqual(self.Event._ingest(self.bayut, entry), 0)
        self.assertEqual(len(self._leads(self.bayut)), 1)

    def test_repeat_person_joins_open_lead(self):
        self.Event._ingest(self.bayut, [(self._ref(3), 'lead', self._parsed(self._ref(3)))])
        self.Event._ingest(self.bayut, [(self._ref(4), 'lead', self._parsed(self._ref(4)))])
        self.assertEqual(len(self._leads(self.bayut)), 1)
        ev = self.Event.search([('external_id', '=', self._ref(4))])
        self.assertEqual(ev.state, 'duplicate')

    def test_repeat_person_is_recognised_after_the_number_was_reformatted(self):
        """Odoo reformats a phone number the moment an agent edits it, so the
        stored text no longer equals what the source sends. The email is
        matched whatever its case."""
        self.Event._ingest(self.bayut, [(self._ref(7), 'lead', self._parsed(self._ref(7), email=''))])
        lead = self._leads(self.bayut)
        spaced = '%s %s %s %s' % (self.phone[:4], self.phone[4:6], self.phone[6:9], self.phone[9:])
        lead.phone = spaced
        if lead.phone_sanitized == self.phone:  # needs the phonenumbers library, as on Odoo.sh
            self.Event._ingest(self.bayut, [(self._ref(8), 'lead', self._parsed(self._ref(8), email=''))])
            self.assertEqual(len(self._leads(self.bayut)), 1, 'matched on the sanitized number')
        lead.write({'phone': False, 'email_from': '%s@Example.com' % self.tag})
        self.Event._ingest(self.bayut, [(self._ref(9), 'lead', self._parsed(
            self._ref(9), phone='', email='%s@EXAMPLE.com' % self.tag.upper()))])
        self.assertEqual(len(self._leads(self.bayut)), 1, 'matched on the email')

    def test_repeat_person_joins_a_lead_that_has_no_stage(self):
        """A lead without a stage is open. Leaving it out of the search gave
        the same person a second lead."""
        self.Event._ingest(self.bayut, [(self._ref(5), 'lead', self._parsed(self._ref(5)))])
        self._leads(self.bayut).stage_id = False
        self.Event._ingest(self.bayut, [(self._ref(6), 'lead', self._parsed(self._ref(6)))])
        self.assertEqual(len(self._leads(self.bayut)), 1)

    def test_google_test_lead_ignored(self):
        ch = self._channel('google_ads', api_key='g', enabled=True)
        self.Event._ingest(ch, ch._split_events({'is_test': True, 'lead_id': self.tag, 'google_key': 'g'}))
        ev = self.Event.search([('channel_id', '=', ch.id), ('external_id', '=', 'gads:test:%s' % self.tag)])
        self.assertEqual((ev.state, ev.data), ('ignored', '{}'))
        self.assertIn('Test lead', ev.error, 'the event says why nothing was done with it')
        self.assertFalse(ev.lead_id)

    def test_google_lead_carries_what_the_form_asked(self):
        """Google's own test leads spell the key Google_key. The community and
        the bedrooms asked on a real-estate form go to the lead's requirements."""
        ch = self._channel('google_ads', api_key='g', enabled=True)
        payload = {'lead_id': self.tag, 'Google_key': 'g', 'lead_source': 'LEAD_FORM', 'user_column_data': [
            {'column_id': 'FULL_NAME', 'string_value': 'Sara Ali'},
            {'column_id': 'PHONE_NUMBER', 'string_value': self.phone},
            {'column_id': 'PROPERTY_COMMUNITY', 'string_value': 'Dubai Marina'},
            {'column_id': 'NUMBER_OF_BEDROOMS', 'string_value': '2'}]}
        self.assertTrue(ch._authenticate(b'', {}, payload))
        self.assertFalse(ch._authenticate(b'', {}, dict(payload, Google_key='x')))
        self.Event._ingest(ch, ch._split_events(payload))
        lead = self._leads(ch)
        self.assertEqual((lead.contact_name, lead.re_areas, lead.re_bedrooms, lead.re_portal),
                         ('Sara Ali', 'Dubai Marina', 2, 'google'))

    def test_whatsapp_sender_without_phone_still_gets_one_lead(self):
        wa = self._channel('whatsapp', api_secret='s', verify_token='v', enabled=True)

        def call(msg_id, text):
            return {'object': 'whatsapp_business_account', 'entry': [{'changes': [{
                'field': 'messages', 'value': {
                    'contacts': [{'user_id': who, 'profile': {'name': 'Omar', 'username': 'omar.k'}}],
                    'messages': [{'from_user_id': who, 'id': msg_id, 'type': 'text',
                                  'text': {'body': text}}]}}]}]}

        who = 'US.%s' % self.tag
        self.Event._ingest(wa, wa._split_events(call(self._ref('w1'), 'Is the villa available?')))
        self.Event._ingest(wa, wa._split_events(call(self._ref('w2'), 'Any update?')))
        lead = self._leads(wa)
        self.assertEqual(len(lead), 1, 'the second message joins the first lead')
        self.assertEqual(lead.contact_name, 'Omar')
        self.assertFalse(lead.phone)
        self.assertEqual(lead.hub_thread_key, who)

    # --------------------------------------------------------------- portals
    def test_portal_lead_the_hub_cannot_read_waits_for_the_mapping(self):
        """No portal publishes its field names. A lead under names the hub does
        not know must not become an empty lead, and must not be lost either."""
        row = {'leadId': self.tag, 'enquirer': {'fullName': 'Ravi', 'mobile': self.phone}, 'text': 'Call me'}
        with mute_logger(EVENT_LOG):
            self.assertEqual(self.Event._ingest(self.bayut, self.bayut._split_events(row)), 1)
        ev = self.Event.search([('channel_id', '=', self.bayut.id), ('state', '=', 'failed')])
        self.assertEqual(len(ev), 1)
        self.assertIn('field mapping', ev.error)
        self.assertIn('fullName', ev.data, 'what the portal sent is kept, to set the mapping from')
        self.assertFalse(ev.lead_id)
        self.assertEqual(self.bayut.setup_state, 'error')
        self.bayut.field_mapping = json.dumps({
            'external_ref': 'leadId', 'name': 'enquirer.fullName',
            'phone': ['enquirer.phone', 'enquirer.mobile'], 'message': 'text'})
        ev.action_retry()
        self.assertEqual(ev.state, 'processed')
        self.assertEqual((ev.lead_id.contact_name, ev.lead_id.phone, ev.lead_id.hub_external_ref),
                         ('Ravi', self.phone, 'bayut:%s' % self.tag))
        self.assertEqual(self.bayut.setup_state, 'live')

    def test_property_finder_call_is_checked_by_its_signature(self):
        pf = self._pf()
        body = json.dumps(self._pf_event('created', self.tag)).encode()
        good = hmac.new(PF_SECRET.encode(), body, hashlib.sha256).hexdigest()
        self.assertTrue(pf._authenticate(body, {'X-Signature': good}, {}))
        self.assertFalse(pf._authenticate(body + b' ', {'X-Signature': good}, {}), 'the body was changed')
        self.assertFalse(pf._authenticate(body, {'X-Signature': good[::-1]}, {}))
        self.assertFalse(pf._authenticate(body, {}, {}), 'a secret is set, so an unsigned call is refused')
        with self.assertRaises(ValidationError), self.cr.savepoint():
            pf.api_key = 'x' * 33  # Property Finder takes 32 characters at most

    def test_property_finder_events_for_one_lead_make_one_lead(self):
        """A project lead never sends lead.created, so all three events are
        taken, and the lead number keeps them to one lead."""
        pf = self._pf(field_mapping=PF_MAPPING)
        ref = 'property_finder:%s' % self.tag
        self.assertEqual(self.Event._ingest(pf, pf._split_events(self._pf_event('assigned', self.tag))), 1)
        self.assertEqual(self.Event._ingest(pf, pf._split_events(self._pf_event('updated', self.tag))), 0)
        self.assertEqual(self.Event._ingest(pf, pf._split_events(self._pf_event('created', self.tag))), 0)
        lead = self._leads(pf)
        self.assertEqual(len(lead), 1)
        self.assertEqual((lead.contact_name, lead.phone, lead.re_portal, lead.hub_external_ref),
                         ('Mona', self.phone, 'propertyfinder', ref))
        ev = self.Event.search([('channel_id', '=', pf.id), ('external_id', '=', ref)])
        self.assertEqual((ev.state, json.loads(ev.data)['event']), ('processed', 'lead.assigned'))
        # Property Finder sends other events to the same address
        other = {'id': 'listing-published-%s' % self.tag, 'type': 'listing.published',
                 'timestamp': '2026-12-05T10:00:00Z', 'entity': {'type': 'listing', 'id': 1}}
        self.Event._ingest(pf, pf._split_events(other))
        ev = self.Event.search([('channel_id', '=', pf.id),
                                ('external_id', '=', 'property_finder:event:listing-published-%s' % self.tag)])
        self.assertEqual((ev.state, ev.data), ('ignored', '{}'))
        self.assertIn('listing.published', ev.error)

    def test_property_finder_key_is_tested_without_keeping_a_lead(self):
        pf = self._pf(source_api_key='abcde.KEY', source_api_secret='SECRET-1', enabled=False)
        self.assertEqual(pf.setup_hint, 'Test the key, then switch on and subscribe')
        calls = []

        def answer(method, url, json=None, params=None, headers=None, timeout=None):
            calls.append((method, url, json, params, headers))
            if url.endswith('/v1/auth/token'):
                return _Answer(200, {'accessToken': 'JWT-1', 'expiresIn': 1800})
            return _Answer(200, {'pagination': {'page': 1}, 'data': [{'id': 9, 'sender': {
                'name': 'Private Person', 'contacts': [{'type': 'phone', 'value': '+971500000000'}]}}]})

        with patch(REQUEST, answer):
            first = pf.action_pf_test()
        self.assertEqual(calls[0][:3], ('POST', 'https://atlas.propertyfinder.com/v1/auth/token',
                                        {'apiKey': 'abcde.KEY', 'apiSecret': 'SECRET-1'}))
        method, url, _json, params, headers = calls[1]
        self.assertEqual((method, url, params), ('GET', 'https://atlas.propertyfinder.com/v1/leads',
                                                 {'page': 1, 'perPage': 1}))
        self.assertEqual(headers['Authorization'], 'Bearer JWT-1')
        self.assertEqual(first['params']['type'], 'warning', 'no name or phone under the usual names')
        self.assertIn('set the mapping', first['params']['message'])
        note = str(pf.message_ids[0].body)
        self.assertIn('sender.contacts.0.value', note, 'the names Property Finder uses are listed')
        for private in ('Private Person', '+971500000000', 'SECRET-1', 'JWT-1'):
            self.assertNotIn(private, note)
        pf.field_mapping = PF_MAPPING
        with patch(REQUEST, answer):
            self.assertEqual(pf.action_pf_test()['params']['type'], 'success')
        self.assertFalse(self.Event.search([('channel_id', '=', pf.id), ('external_id', 'like', ':9')]),
                         'the test reads a lead and keeps nothing of it')
        # a key that may sign in but not read leads
        with patch(REQUEST, lambda method, url, **kw: _Answer(200, {'accessToken': 'J'})
                   if url.endswith('/token') else _Answer(403, {'detail': 'Insufficient scope'})):
            refused = pf.action_pf_test()
        self.assertEqual(refused['params']['type'], 'warning')
        self.assertIn('leads:read', str(pf.message_ids[0].body))
        with patch(REQUEST, lambda method, url, **kw: _Answer(401, {'detail': 'Invalid credentials'})), \
                self.assertRaises(UserError):
            pf.action_pf_test()
        # the paging names come from Property Finder's other lists: if leads refuse them, ask without
        asked = []

        def strict(method, url, json=None, params=None, headers=None, timeout=None):
            asked.append(params)
            if url.endswith('/v1/auth/token'):
                return _Answer(200, {'accessToken': 'JWT-1'})
            return _Answer(400, {'detail': 'Unknown parameter'}) if params else _Answer(200, {'data': []})

        with patch(REQUEST, strict):
            empty = pf.action_pf_test()
        self.assertEqual(asked, [None, {'page': 1, 'perPage': 1}, None])
        self.assertEqual(empty['params']['type'], 'success')
        self.assertIn('No lead came back', str(pf.message_ids[0].body))

    def test_property_finder_subscription(self):
        ICP = self.env['ir.config_parameter'].sudo()
        ICP.set_param('web.base.url', 'https://hub.example.com')
        pf = self._pf(source_api_key='abcde.KEY', source_api_secret='SECRET-1', enabled=False)
        pf.invalidate_recordset(['webhook_url'])
        sent = []

        def answer(method, url, json=None, params=None, headers=None, timeout=None):
            if url.endswith('/v1/auth/token'):
                return _Answer(200, {'accessToken': 'JWT-1', 'expiresIn': 1800})
            sent.append((url, json, headers))
            if json['eventId'] == 'lead.updated':
                return _Answer(403, {'detail': 'Key abcde.KEY lacks the scope'})
            return _Answer(201, {'id': 1})

        with self.assertRaises(UserError), patch(REQUEST, answer):
            pf.action_pf_subscribe()  # off: every call from Property Finder would be refused
        pf.action_switch_on()
        self.assertEqual(pf.setup_hint, 'Press "Subscribe at Property Finder"')
        monitor = self._user('hub_monitor_pf', 'aabaan_lead_hub.group_hub_monitor', self.company)
        with self.assertRaises(AccessError), patch(REQUEST, answer):
            pf.with_user(monitor).action_pf_subscribe()
        self.assertFalse(sent, 'nothing left the database so far')
        with patch(REQUEST, answer):
            result = pf.action_pf_subscribe()
        self.assertEqual(result['params']['type'], 'warning', 'two of three')
        self.assertEqual([json['eventId'] for _url, json, _h in sent],
                         ['lead.created', 'lead.updated', 'lead.assigned'])
        url, body, headers = sent[0]
        self.assertEqual(url, 'https://atlas.propertyfinder.com/v1/webhooks')
        self.assertEqual(body, {'eventId': 'lead.created', 'secret': PF_SECRET,
                                'callbackUrl': 'https://hub.example.com/lead-hub/%s' % pf.token})
        self.assertEqual(headers['Authorization'], 'Bearer JWT-1')
        note = str(pf.message_ids[0].body)
        self.assertIn('lead.updated: refused (HTTP 403)', note)
        self.assertNotIn('abcde.KEY', note, 'a key of ours never reaches a log, even when the source repeats it')
        self.assertTrue(pf.source_subscribed_at)
        self.assertEqual(pf.setup_hint, 'Switched on. Nothing received yet.')
        # Property Finder keeps the address and the secret it was given
        pf.api_key = 'another-secret'
        self.assertFalse(pf.source_subscribed_at)
        pf.source_subscribed_at = fields.Datetime.now()
        pf.action_regenerate_token()
        self.assertFalse(pf.source_subscribed_at)
        # a database that is not reachable over https cannot be registered
        ICP.set_param('web.base.url', 'http://localhost:8069')
        pf.invalidate_recordset(['webhook_url'])
        with self.assertRaises(UserError), patch(REQUEST, answer):
            pf.action_pf_subscribe()

    def test_a_copy_of_the_database_is_cut_off_from_the_sources(self):
        """Odoo runs data/neutralize.sql on a staging or development copy."""
        fb = self._channel('facebook_leads', api_secret='s', verify_token='v',
                           access_token='PAGE-TOKEN', enabled=True)
        pf = self._pf(source_api_key='abcde.KEY', source_api_secret='SECRET-1',
                      source_subscribed_at=fields.Datetime.now())
        self.env.flush_all()
        with file_open('aabaan_lead_hub/data/neutralize.sql') as f:
            self.env.cr.execute(f.read())
        self.env.invalidate_all()
        self.assertFalse(self.env['lead.hub.channel'].search([('enabled', '=', True)]))
        self.assertFalse(fb.access_token)
        self.assertEqual(fb.setup_state, 'todo', 'it cannot be switched back on without a new token')
        self.assertFalse(pf.source_api_key or pf.source_api_secret or pf.source_subscribed_at)
        self.assertEqual(pf.setup_state, 'ready')
        self.assertEqual((pf.api_key, bool(pf.token)), (PF_SECRET, True), 'what only checks incoming calls stays')

    # ------------------------------------------------------------------- Meta
    def test_meta_call_signed_with_the_secret_of_another_meta_channel(self):
        """An app that signs in with Instagram signs with its Instagram app
        secret, whichever channel's address the call reaches."""
        ms = self._channel('messenger', api_secret='meta-app-secret', verify_token='v', enabled=True)
        ig = self._channel('instagram_dm', api_secret='instagram-app-secret', verify_token='v', enabled=True)
        body = b'{"object":"instagram","entry":[]}'
        signed = {'X-Hub-Signature-256': 'sha256=' + hmac.new(
            b'instagram-app-secret', body, hashlib.sha256).hexdigest()}
        self.assertTrue(ms._authenticate(body, signed, {}))
        self.assertTrue(ig._authenticate(body, signed, {}))
        ig.enabled = False
        self.assertFalse(ms._authenticate(body, signed, {}), 'the secret of a channel that is off opens nothing')

    def test_lead_ad_is_read_from_meta_by_the_cron(self):
        fb = self._channel('facebook_leads', api_secret='s', verify_token='v',
                           access_token='PAGE-TOKEN', enabled=True)
        lead_id = self._ref(901)
        self.Event._ingest(fb, fb._split_events(_page(leadgen=lead_id)))
        ev = self.Event.search([('channel_id', '=', fb.id), ('external_id', '=', 'meta:%s' % lead_id)])
        self.assertEqual(ev.state, 'received', 'Meta is answered before the lead is read')
        calls = []

        def answer(url, headers=None, timeout=None, **kw):
            calls.append((url, headers))
            return _Answer(200, {'id': lead_id, 'field_data': [
                {'name': 'full_name', 'values': ['Sara Ali']},
                {'name': 'phone_number', 'values': [self.phone]}]})

        with patch(GET, answer):
            self.Event._cron_process()
        self.assertEqual(ev.state, 'processed')
        self.assertEqual(ev.lead_id.contact_name, 'Sara Ali')
        self.assertEqual(ev.lead_id.phone, self.phone)
        url, headers = calls[0]
        self.assertTrue(url.endswith('/v26.0/%s' % lead_id))
        self.assertNotIn('PAGE-TOKEN', url, 'a token in the address ends up in logs and error notes')
        self.assertEqual(headers['Authorization'], 'Bearer PAGE-TOKEN')

    def test_failed_lead_is_kept_and_never_shows_the_token(self):
        fb = self._channel('facebook_leads', api_secret='s', verify_token='v',
                           access_token='PAGE-TOKEN', enabled=True)
        lead_id = self._ref(902)
        self.Event._ingest(fb, fb._split_events(_page(leadgen=lead_id)))
        ev = self.Event.search([('channel_id', '=', fb.id), ('external_id', '=', 'meta:%s' % lead_id)])

        def refused(url, **kw):
            return _Answer(400, {'error': {'message': 'Invalid OAuth access token.', 'code': 190}})

        def unreachable(url, **kw):
            raise requests.ConnectionError('GET %s?access_token=PAGE-TOKEN failed' % url)

        for answer, expected in ((refused, 'Invalid OAuth access token.'), (unreachable, 'ConnectionError')):
            with patch(GET, answer), mute_logger(EVENT_LOG):
                self.Event._cron_process()
            self.assertEqual(ev.state, 'failed')
            self.assertIn(expected, ev.error)
            self.assertNotIn('PAGE-TOKEN', ev.error)
            self.assertNotIn('PAGE-TOKEN', fb.last_error)
        self.assertEqual(ev.attempts, 2)
        self.assertFalse(ev.lead_id)
        self.assertEqual(fb.setup_state, 'error')
        with patch(GET, lambda url, **kw: _Answer(200, {'id': lead_id, 'field_data': [
                {'name': 'full_name', 'values': ['Noor']},
                {'name': 'email', 'values': ['%s@example.com' % self.tag]}]})):
            ev.action_retry()
        self.assertEqual(ev.state, 'processed')
        self.assertFalse(fb.last_error, 'a success clears the problem')
        self.assertEqual(fb.setup_state, 'live')

    def test_one_meta_address_serves_every_meta_channel(self):
        """A Meta app has one Page address: a call that reaches Messenger can
        carry a Lead Ads event, and the other way round."""
        ms = self._channel('messenger', api_secret='s', verify_token='v', enabled=True)
        fb = self._channel('facebook_leads', enabled=False)
        ad, ad2, mid, sender = self._ref(77), self._ref(78), self._ref('m'), self._ref('psid')
        self.assertEqual(self.Event._ingest(ms, ms._split_events(_page(leadgen=ad, message=mid, sender=sender))), 2)
        lead_ev = self.Event.search([('external_id', '=', 'meta:%s' % ad)])
        self.assertEqual((lead_ev.channel_id, lead_ev.state, lead_ev.data), (ms, 'ignored', '{}'))
        self.assertIn('switched off', lead_ev.error)
        msg_ev = self.Event.search([('external_id', '=', 'msg:%s' % mid)])
        self.assertEqual((msg_ev.channel_id, msg_ev.state), (ms, 'processed'))
        self.assertEqual(msg_ev.lead_id.hub_thread_key, sender)
        # once Lead Ads is on, its events are filed under it, whoever owns the address
        fb.write({'api_secret': 's', 'verify_token': 'v', 'access_token': 't', 'enabled': True})
        self.Event._ingest(ms, ms._split_events(_page(leadgen=ad2)))
        ev = self.Event.search([('external_id', '=', 'meta:%s' % ad2)])
        self.assertEqual((ev.channel_id, ev.state), (fb, 'received'))

    # --------------------------------------------------------------- companies
    def test_other_company_cannot_see_channels_or_events(self):
        self.Event._ingest(self.bayut, [(self._ref(10), 'lead', self._parsed(self._ref(10)))])
        other = self._other_company(self.company)
        auditor = self._user('hub_auditor_test', 'aabaan_lead_hub.group_hub_auditor', other)
        self.assertEqual(self.Event.with_user(auditor).with_company(other).search_count(
            [('channel_id', '=', self.bayut.id)]), 0)
        self.assertEqual(self.env['lead.hub.channel'].with_user(auditor).with_company(other).search_count(
            [('id', '=', self.bayut.id)]), 0)


@tagged('post_install', '-at_install')
class TestLeadHubAddress(HubCase, HttpCase):
    """The address itself, called the way a source calls it."""

    def setUp(self):
        super().setUp()
        self._fresh()

    def _post(self, channel, payload, headers=None, query=''):
        return self.url_open(
            '/lead-hub/%s%s' % (channel.token, query), data=json.dumps(payload),
            headers=dict({'Content-Type': 'application/json'}, **(headers or {})))

    def test_portal_call(self):
        self.assertEqual(self.url_open('/lead-hub/' + 'f' * 32).status_code, 404)
        bayut = self._channel('bayut', api_key='key-1', enabled=False)
        lead = {'id': self.tag, 'name': 'Ravi', 'phone': '00' + self.phone[1:], 'message': 'Call me'}
        self.assertEqual(self._post(bayut, lead, headers={'X-Lead-Hub-Key': 'key-1'}).status_code, 403,
                         'a channel that is off refuses everything')
        bayut.enabled = True
        self.assertEqual(self._post(bayut, lead).status_code, 403, 'a key is set, so it must be sent')
        answer = self._post(bayut, lead, headers={'X-Lead-Hub-Key': 'key-1'})
        self.assertEqual((answer.status_code, answer.json()), (200, {'received': 1}))
        created = self.env['crm.lead'].search([('hub_external_ref', '=', 'bayut:%s' % self.tag)])
        self.assertEqual((created.contact_name, created.phone), ('Ravi', self.phone))
        again = self._post(bayut, lead, query='?key=key-1')
        self.assertEqual((again.status_code, again.json()), (200, {'received': 0}), 'stored once')
        self.assertEqual(self.url_open('/lead-hub/%s' % bayut.token, data='{not json',
                                       headers={'Content-Type': 'application/json'}).status_code, 400)
        ping = self._post(bayut, {}, headers={'X-Lead-Hub-Key': 'key-1'})
        self.assertEqual((ping.status_code, ping.json()), (200, {'received': 0}), 'an empty call is a ping')

    def test_property_finder_call(self):
        pf = self._pf(field_mapping=PF_MAPPING)
        body = json.dumps(self._pf_event('created', self.tag))
        headers = {'Content-Type': 'application/json'}
        base = '/lead-hub/%s' % pf.token
        self.assertEqual(self.url_open(base, data=body, headers=headers).status_code, 403, 'unsigned')
        signature = hmac.new(PF_SECRET.encode(), body.encode(), hashlib.sha256).hexdigest()
        signed = self.url_open(base, data=body, headers=dict(headers, **{'X-Signature': signature}))
        self.assertEqual((signed.status_code, signed.json()), (200, {'received': 1}))
        lead = self.env['crm.lead'].search([('hub_external_ref', '=', 'property_finder:%s' % self.tag)])
        self.assertEqual((lead.contact_name, lead.phone), ('Mona', self.phone))

    def test_google_call_is_answered_with_an_empty_object(self):
        """Google asks for 200 and {}. A refused call is never sent again."""
        ch = self._channel('google_ads', api_key='g-key', enabled=True)
        lead = {'lead_id': self.tag, 'Google_key': 'g-key', 'user_column_data': [
            {'column_id': 'FULL_NAME', 'string_value': 'Sara'},
            {'column_id': 'PHONE_NUMBER', 'string_value': self.phone}]}
        self.assertEqual(self._post(ch, dict(lead, Google_key='nope')).status_code, 403)
        answer = self._post(ch, lead)
        self.assertEqual((answer.status_code, answer.json()), (200, {}))
        created = self.env['crm.lead'].search([('hub_external_ref', '=', 'gads:%s' % self.tag)])
        self.assertEqual((created.contact_name, created.phone), ('Sara', self.phone))

    def test_meta_handshake_and_signature(self):
        wa = self._channel('whatsapp', api_secret='app-secret', verify_token='vt-1', enabled=True)
        base = '/lead-hub/%s' % wa.token
        ok = self.url_open(base + '?hub.mode=subscribe&hub.verify_token=vt-1&hub.challenge=1158201444')
        self.assertEqual((ok.status_code, ok.text), (200, '1158201444'))
        self.assertEqual(self.url_open(
            base + '?hub.mode=subscribe&hub.verify_token=nope&hub.challenge=1').status_code, 403)
        body = json.dumps({'object': 'whatsapp_business_account', 'entry': [{'changes': [{
            'field': 'messages', 'value': {
                'contacts': [{'wa_id': self.phone[1:], 'profile': {'name': 'Omar'}}],
                'messages': [{'from': self.phone[1:], 'id': self.tag, 'type': 'text',
                              'text': {'body': 'Hello'}}]}}]}]})
        headers = {'Content-Type': 'application/json'}
        self.assertEqual(self.url_open(base, data=body, headers=headers).status_code, 403, 'unsigned')
        signature = 'sha256=' + hmac.new(b'app-secret', body.encode(), hashlib.sha256).hexdigest()
        signed = self.url_open(base, data=body, headers=dict(headers, **{'X-Hub-Signature-256': signature}))
        self.assertEqual((signed.status_code, signed.json()), (200, {'received': 1}))
        lead = self.env['crm.lead'].search([('hub_external_ref', '=', 'wa:%s' % self.tag)])
        self.assertEqual((lead.contact_name, lead.phone), ('Omar', self.phone))
