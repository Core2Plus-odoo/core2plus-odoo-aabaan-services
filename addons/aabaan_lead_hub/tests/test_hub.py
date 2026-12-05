# -*- coding: utf-8 -*-
from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged


def _parsed(ref, phone='+971501112222', email='ali@example.com', **kw):
    d = {'name': 'Ali Khan', 'phone': phone, 'email': email, 'message': 'Interested in 2BR',
         'external_ref': ref, 'thread_key': '', 'property_ref': '', 'extra': {}}
    d.update(kw)
    return d


@tagged('post_install', '-at_install')
class TestLeadHub(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Reuse the main company's working calendar: letting Odoo build a
        # default one per new company trips an attendance-overlap check on
        # a database with the full Enterprise stack installed.
        cal = cls.env.company.resource_calendar_id.id
        cls.company = cls.env['res.company'].create({
            'name': 'Hub Test Real Estate', 'resource_calendar_id': cal})
        cls.other = cls.env['res.company'].create({
            'name': 'Hub Test Other', 'resource_calendar_id': cal})
        cls.team = cls.env['crm.team'].create({
            'name': 'RE Test', 'company_id': cls.company.id,
            're_is_real_estate': True, 'use_opportunities': True})
        cls.channel = cls.env['lead.hub.channel'].create({
            'name': 'Bayut', 'code': 'bayut', 'company_id': cls.company.id,
            'api_key': 'key-1', 'team_id': cls.team.id})
        cls.Event = cls.env['lead.hub.event']

    def _lead_count(self):
        return self.env['crm.lead'].with_context(active_test=False).search_count(
            [('hub_channel_id', '=', self.channel.id)])

    def test_enable_needs_credentials(self):
        ch = self.env['lead.hub.channel'].create({
            'name': 'WhatsApp', 'code': 'whatsapp', 'company_id': self.company.id})
        with self.assertRaises(UserError):
            ch.enabled = True
        ch.write({'api_secret': 's', 'verify_token': 'v', 'enabled': True})
        self.assertTrue(ch.enabled)

    def test_authentication_portal(self):
        self.assertTrue(self.channel._authenticate(b'{}', {'X-Lead-Hub-Key': 'key-1'}, {}))
        self.assertTrue(self.channel._authenticate(b'{}', {'Authorization': 'Bearer key-1'}, {}))
        self.assertFalse(self.channel._authenticate(b'{}', {'X-Lead-Hub-Key': 'nope'}, {}))
        self.assertFalse(self.channel._authenticate(b'{}', {}, {}))

    def test_lead_created_in_channel_company(self):
        self.assertEqual(self.Event._register(self.channel, [('bayut:1', 'lead', _parsed('bayut:1'))]), 1)
        lead = self.env['crm.lead'].search([('hub_external_ref', '=', 'bayut:1')])
        self.assertEqual(len(lead), 1)
        self.assertEqual(lead.company_id, self.company)
        self.assertEqual(lead.team_id, self.team)
        self.assertEqual(lead.re_portal, 'bayut')

    def test_same_reference_never_twice(self):
        entry = [('bayut:2', 'lead', _parsed('bayut:2'))]
        self.Event._register(self.channel, entry)
        self.assertEqual(self.Event._register(self.channel, entry), 0)
        self.assertEqual(self._lead_count(), 1)

    def test_repeat_person_joins_open_lead(self):
        self.Event._register(self.channel, [('bayut:3', 'lead', _parsed('bayut:3'))])
        self.Event._register(self.channel, [('bayut:4', 'lead', _parsed('bayut:4'))])
        self.assertEqual(self._lead_count(), 1)
        ev = self.Event.search([('external_id', '=', 'bayut:4')])
        self.assertEqual(ev.state, 'duplicate')

    def test_google_test_lead_ignored(self):
        ch = self.env['lead.hub.channel'].create({
            'name': 'Google', 'code': 'google_ads', 'company_id': self.company.id, 'api_key': 'g'})
        ch.enabled = True
        entries = ch._split_events({'is_test': True, 'lead_id': 'T1', 'google_key': 'g'})
        self.Event._register(ch, entries)
        ev = self.Event.search([('channel_id', '=', ch.id)])
        self.assertEqual(ev.state, 'ignored')
        self.assertFalse(ev.lead_id)

    def test_failed_event_is_kept(self):
        ch = self.env['lead.hub.channel'].create({
            'name': 'FB', 'code': 'facebook_leads', 'company_id': self.company.id,
            'api_secret': 's', 'verify_token': 'v', 'access_token': 't'})
        self.env['ir.config_parameter'].sudo().set_param('aabaan_lead_hub.graph_version', '')
        self.Event._register(ch, [('meta:9', 'meta_fetch', {'leadgen_id': '9'})])
        ev = self.Event.search([('channel_id', '=', ch.id)])
        self.assertEqual(ev.state, 'failed')
        self.assertEqual(ev.attempts, 1)
        self.assertFalse(ev.lead_id)

    def test_other_company_cannot_see_events(self):
        self.Event._register(self.channel, [('bayut:5', 'lead', _parsed('bayut:5'))])
        user = self.env['res.users'].create({
            'name': 'Auditor', 'login': 'hub_auditor_test',
            'company_id': self.other.id, 'company_ids': [(6, 0, [self.other.id])],
            'group_ids': [(6, 0, [self.env.ref('aabaan_lead_hub.group_hub_auditor').id,
                                  self.env.ref('base.group_user').id])]})
        events = self.Event.with_user(user).with_company(self.other)
        self.assertEqual(events.search_count([]), 0)
