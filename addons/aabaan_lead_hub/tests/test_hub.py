# -*- coding: utf-8 -*-
import hashlib
import hmac
import json
import random
import uuid
from unittest.mock import patch

import requests

from odoo.exceptions import AccessError, UserError
from odoo.tests.common import HttpCase, TransactionCase, tagged
from odoo.tools import mute_logger

from ..models.hub_channel import CODES

GET = 'odoo.addons.aabaan_lead_hub.models.hub_event.requests.get'
EVENT_LOG = 'odoo.addons.aabaan_lead_hub.models.hub_event'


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
        self.assertEqual(ev.state, 'ignored')
        self.assertFalse(ev.lead_id)

    def test_whatsapp_sender_without_phone_still_gets_one_lead(self):
        wa = self._channel('whatsapp', api_secret='s', verify_token='v', enabled=True)

        def call(msg_id, text):
            return {'object': 'whatsapp_business_account', 'entry': [{'changes': [{
                'field': 'messages', 'value': {
                    'contacts': [{'user_id': who, 'username': 'omar.k', 'profile': {'name': 'Omar'}}],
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

    # ------------------------------------------------------------------- Meta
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
        Company = self.env['res.company']
        # Reuse a company when there is one: building a company on the full
        # Enterprise stack trips an attendance-overlap check in its calendar.
        other = Company.search([('id', '!=', self.company.id)], limit=1) or Company.create({
            'name': 'Hub Test Other', 'resource_calendar_id': self.env.company.resource_calendar_id.id})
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
