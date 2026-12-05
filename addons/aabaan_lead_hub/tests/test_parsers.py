"""Parser tests. They need no database.

Run them alone with ``python3 -I tests/test_parsers.py``, or let Odoo run
them with the rest of the module's tests.
"""
import hashlib
import hmac
import importlib.util
import os
import unittest

try:
    from odoo.tests.common import BaseCase as _Base
except ImportError:  # run alone, without Odoo
    _Base = unittest.TestCase

_p = os.path.join(os.path.dirname(__file__), '..', 'tools', 'parsers.py')
_spec = importlib.util.spec_from_file_location('parsers', _p)
P = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(P)


class TestParsers(_Base):
    def test_phone(self):
        self.assertEqual(P.normalize_phone('00971 50 123 4567'), '+971501234567')
        self.assertEqual(P.normalize_phone('+971-50-123-4567'), '+971501234567')
        self.assertEqual(P.normalize_phone(None), '')

    def test_google(self):
        d = P.parse_google_ads({
            'lead_id': 'L1', 'gcl_id': 'g1', 'google_key': 'k', 'lead_source': 'LEAD_FORM',
            'asset_group_id': 44, 'lead_submit_time': '2026-12-05T09:30:00Z',
            'user_column_data': [
                {'column_id': 'FULL_NAME', 'string_value': 'Ali Khan'},
                {'column_id': 'PHONE_NUMBER', 'string_value': '+971 50 111 2222'},
                {'column_id': 'EMAIL', 'string_value': 'a@x.com'},
                {'column_id': 'BEDROOMS', 'column_name': 'Bedrooms', 'string_value': '2'}]})
        self.assertEqual((d['name'], d['phone'], d['email']), ('Ali Khan', '+971501112222', 'a@x.com'))
        self.assertEqual(d['external_ref'], 'gads:L1')
        self.assertIn('Bedrooms: 2', d['message'])
        self.assertEqual(d['extra'], {'gcl_id': 'g1', 'lead_source': 'LEAD_FORM', 'asset_group_id': 44,
                                      'lead_submit_time': '2026-12-05T09:30:00Z'})
        self.assertTrue(P.check_google_key({'google_key': 'k'}, 'k'))
        self.assertFalse(P.check_google_key({'google_key': 'x'}, 'k'))
        self.assertFalse(P.check_google_key({'google_key': ''}, ''))

    def test_google_key_is_read_under_both_spellings(self):
        """Google documents google_key; the test leads it sends carry Google_key."""
        self.assertTrue(P.check_google_key({'Google_key': 'k'}, 'k'))
        self.assertFalse(P.check_google_key({'Google_key': 'x'}, 'k'))
        self.assertFalse(P.check_google_key({}, 'k'))

    def test_google_real_estate_answers(self):
        """column_name is deprecated and not always sent, so the answer is
        labelled from its ID. Community and bedrooms are also kept apart, for the lead."""
        d = P.parse_google_ads({'lead_id': 'L2', 'user_column_data': [
            {'column_id': 'FIRST_NAME', 'string_value': 'Sara'},
            {'column_id': 'LAST_NAME', 'string_value': 'Ali'},
            {'column_id': 'PROPERTY_COMMUNITY', 'string_value': 'Dubai Marina'},
            {'column_id': 'NUMBER_OF_BEDROOMS', 'string_value': '3+'},
            {'column_id': 'PRICE_RANGE', 'string_value': ''}]})
        self.assertEqual(d['name'], 'Sara Ali')
        self.assertEqual((d['areas'], d['bedrooms']), ('Dubai Marina', 3))
        self.assertEqual(d['message'], 'Property community: Dubai Marina\nNumber of bedrooms: 3+')
        studio = P.parse_google_ads({'user_column_data': [
            {'column_id': 'NUMBER_OF_BEDROOMS', 'string_value': 'Studio'}]})
        self.assertEqual(studio['bedrooms'], 0)

    def test_meta_lead(self):
        ids = list(P.iter_meta_leadgen({'entry': [{'changes': [
            {'field': 'leadgen', 'value': {'leadgen_id': 11, 'page_id': 5, 'form_id': 7}},
            {'field': 'other', 'value': {}}]}]}))
        self.assertEqual(ids, [('11', '5', '7', '')])
        d = P.parse_meta_lead({'id': '11', 'field_data': [
            {'name': 'full_name', 'values': ['Sara']},
            {'name': 'phone_number', 'values': ['+971 55 000 1111']},
            {'name': 'budget', 'values': ['1M']}]}, prefix='facebook_leads')
        self.assertEqual(d['name'], 'Sara')
        self.assertEqual(d['phone'], '+971550001111')
        self.assertEqual(d['external_ref'], 'facebook_leads:11')
        self.assertIn('budget: 1M', d['message'])

    def test_signature(self):
        body = b'{"a":1}'
        sig = 'sha256=' + hmac.new(b's', body, hashlib.sha256).hexdigest()
        self.assertTrue(P.verify_meta_signature(body, 's', sig))
        self.assertFalse(P.verify_meta_signature(body, 's', 'sha256=00'))
        self.assertFalse(P.verify_meta_signature(body, '', sig))
        self.assertFalse(P.verify_meta_signature(body, 's', None))

    def test_hex_signature(self):
        """Property Finder: X-Signature is the bare hexadecimal HMAC-SHA256 of the body."""
        body = b'{"id":"lead-created-1","type":"lead.created"}'
        sig = hmac.new(b'secret-of-32-characters-or-fewer', body, hashlib.sha256).hexdigest()
        self.assertTrue(P.verify_hex_signature(body, 'secret-of-32-characters-or-fewer', sig))
        self.assertTrue(P.verify_hex_signature(body, 'secret-of-32-characters-or-fewer', sig.upper()))
        self.assertTrue(P.verify_hex_signature(body, 'secret-of-32-characters-or-fewer', 'sha256=' + sig))
        self.assertFalse(P.verify_hex_signature(body + b' ', 'secret-of-32-characters-or-fewer', sig))
        self.assertFalse(P.verify_hex_signature(body, 'another', sig))
        self.assertFalse(P.verify_hex_signature(body, '', sig))
        self.assertFalse(P.verify_hex_signature(body, 'secret-of-32-characters-or-fewer', None))

    def test_messaging(self):
        out = list(P.iter_meta_messages({'entry': [{'messaging': [
            {'sender': {'id': '9'}, 'message': {'mid': 'm1', 'text': 'hi'}},
            {'sender': {'id': '1'}, 'message': {'mid': 'm2', 'text': 'echo', 'is_echo': True}}]}]}))
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]['thread_key'], out[0]['message']), ('9', 'hi'))

    def test_whatsapp(self):
        out = list(P.iter_whatsapp_messages({'entry': [{'changes': [{'value': {
            'contacts': [{'wa_id': '971501234567', 'profile': {'name': 'Omar'}}],
            'messages': [{'from': '971501234567', 'id': 'w1', 'type': 'text', 'text': {'body': 'Hello'}}]}}]}]}))
        self.assertEqual(out[0]['name'], 'Omar')
        self.assertEqual(out[0]['phone'], '+971501234567')
        self.assertEqual(out[0]['thread_key'], '971501234567')

    def test_whatsapp_sender_without_a_phone_number(self):
        """A sender with a WhatsApp username can arrive with Meta's user id only.
        Dropping the message because ``from`` is missing would lose the enquiry."""
        out = list(P.iter_whatsapp_messages({'entry': [{'changes': [{'value': {
            'contacts': [{'user_id': 'US.123', 'profile': {'name': 'Omar', 'username': 'omar.k'}}],
            'messages': [
                {'from_user_id': 'US.123', 'id': 'w2', 'type': 'text', 'text': {'body': 'Villa?'}},
                {'from_user_id': 'US.123', 'id': 'w3', 'type': 'system', 'system': {}},
                {'id': 'w4', 'type': 'text', 'text': {'body': 'nobody'}}]}}]}]}))
        self.assertEqual(len(out), 1, 'system notices and senderless messages are not enquiries')
        self.assertEqual(out[0]['phone'], '')
        self.assertEqual(out[0]['name'], 'Omar')
        self.assertEqual(out[0]['thread_key'], 'US.123')
        self.assertEqual(out[0]['extra'], {'whatsapp_username': 'omar.k'})

    def test_whatsapp_conversation_is_keyed_on_the_user_id(self):
        """Meta sends its user ID with every message and the phone number only
        sometimes. Keyed on the number, the same person would open a second
        lead the day the number stops coming."""
        def call(with_number):
            contact = {'user_id': 'AE.555', 'profile': {'name': 'Huda'}}
            message = {'from_user_id': 'AE.555', 'id': 'w9', 'type': 'text', 'text': {'body': 'Hi'}}
            if with_number:
                contact['wa_id'] = message['from'] = '971501234567'
            return {'entry': [{'changes': [{'value': {'contacts': [contact], 'messages': [message]}}]}]}

        first, = P.iter_whatsapp_messages(call(True))
        later, = P.iter_whatsapp_messages(call(False))
        self.assertEqual((first['thread_key'], first['phone'], first['name']), ('AE.555', '+971501234567', 'Huda'))
        self.assertEqual((later['thread_key'], later['phone'], later['name']), ('AE.555', '', 'Huda'))

    def test_one_meta_address_is_sorted_by_object(self):
        """Lead Ads and Messenger share the Page address of a Meta app."""
        page = {'object': 'page', 'entry': [
            {'changes': [{'field': 'leadgen', 'value': {'leadgen_id': 11, 'page_id': 5}}]},
            {'messaging': [{'sender': {'id': '9'}, 'message': {'mid': 'm1', 'text': 'hi'}}]}]}
        # whichever Meta channel owns the address, the sorting is the same
        for received_by in ('messenger', 'facebook_leads', 'whatsapp'):
            out = [(code, ref, kind) for code, ref, kind, _d in P.iter_meta_events(page, received_by)]
            self.assertEqual(out, [('facebook_leads', 'meta:11', 'meta_fetch'), ('messenger', 'msg:m1', 'lead')])
        insta = {'object': 'instagram', 'entry': [
            {'messaging': [{'sender': {'id': '7'}, 'message': {'mid': 'i1', 'text': 'price?'}}]}]}
        self.assertEqual([c for c, *_ in P.iter_meta_events(insta, 'messenger')], ['instagram_dm'])
        wa = {'object': 'whatsapp_business_account', 'entry': [{'changes': [{'field': 'messages', 'value': {
            'messages': [{'from': '971501234567', 'id': 'w1', 'type': 'text', 'text': {'body': 'Hi'}}]}}]}]}
        self.assertEqual([c for c, *_ in P.iter_meta_events(wa, 'facebook_leads')], ['whatsapp'])
        # a call that does not name its object belongs to the channel that received it
        bare = {'entry': [{'messaging': [{'sender': {'id': '7'}, 'message': {'mid': 'x', 'text': 'yo'}}]}]}
        self.assertEqual([c for c, *_ in P.iter_meta_events(bare, 'instagram_dm')], ['instagram_dm'])
        self.assertEqual([c for c, *_ in P.iter_meta_events(bare, 'messenger')], ['messenger'])

    def test_portal(self):
        row = {'lead_id': 77, 'contact': {'name': 'Ravi', 'mobile': '0501234567'}, 'listing': {'ref': 'AB-12'}}
        d = P.map_portal_row(row, {'external_ref': 'lead_id', 'name': 'contact.name',
                                   'phone': 'contact.mobile', 'property_ref': 'listing.ref'}, 'bayut')
        self.assertEqual((d['name'], d['external_ref'], d['property_ref']), ('Ravi', 'bayut:77', 'AB-12'))
        self.assertEqual(P.extract_rows({'data': [1, 2]}, 'data'), [1, 2])
        self.assertEqual(P.extract_rows([1], ''), [1])
        self.assertEqual(P.extract_rows({'id': 1}, ''), [{'id': 1}])
        self.assertEqual(P.extract_rows({'data': {'x': {'items': [5]}}}, 'data.x.items'), [5])

    def test_portal_mapping_reaches_into_lists_and_tries_several_names(self):
        """A portal does not shape every kind of lead alike."""
        mapping = {'name': 'sender.name', 'phone': ['mobile', 'sender.contacts.0.value'],
                   'email': 'sender.contacts.1.value', 'property_ref': 'listing.reference', 'message': ''}
        email_lead = {'id': 5, 'message': 'Is it available?', 'listing': {'reference': 'AB-12'}, 'sender': {
            'name': 'Ravi', 'contacts': [{'type': 'phone', 'value': '0501234567'},
                                         {'type': 'email', 'value': 'r@x.com'}]}}
        d = P.map_portal_row(email_lead, mapping, 'property_finder')
        self.assertEqual((d['name'], d['phone'], d['email'], d['property_ref'], d['external_ref']),
                         ('Ravi', '0501234567', 'r@x.com', 'AB-12', 'property_finder:5'))
        self.assertEqual(d['message'], 'Is it available?', 'an empty mapping entry keeps the usual name')
        call_lead = {'id': 6, 'mobile': '+971 50 765 4321', 'sender': {'contacts': []}}
        d = P.map_portal_row(call_lead, mapping, 'property_finder')
        self.assertEqual((d['phone'], d['name'], d['email']), ('+971507654321', '', ''))
        # a name that leads to an object is not a value
        self.assertEqual(P.map_portal_row({'name': {'first': 'x'}}, {}, 'bayut')['name'], '')

    def test_field_names_never_carry_a_value(self):
        row = {'id': 77, 'sender': {'name': 'Ravi', 'contacts': [{'type': 'phone', 'value': '0501234567'}]},
               'tags': ['hot'], 'listing': None}
        names = P.field_names(row)
        self.assertEqual(names, ['id', 'listing', 'sender.contacts.0.type', 'sender.contacts.0.value',
                                 'sender.name', 'tags'])
        self.assertNotIn('Ravi', ' '.join(names))
        self.assertEqual(len(P.field_names({str(i): i for i in range(200)}, limit=10)), 10)

    def test_portal_rows_and_events(self):
        """Property Finder wraps each lead in an event."""
        event = {'id': 'lead-created-12', 'type': 'lead.created', 'timestamp': '2026-12-05T10:00:00Z',
                 'entity': {'type': 'lead', 'id': 12}}
        self.assertEqual(list(P.iter_portal_rows(event, '', envelope=True)),
                         [({'type': 'lead', 'id': 12}, 'lead-created-12', 'lead.created')])
        # a portal that sends the lead itself is left as it is, even when it has a "type"
        self.assertEqual(list(P.iter_portal_rows(event, '')), [(event, '', '')])
        plain = {'data': [{'id': 1}, 'noise', {}, {'id': 2}]}
        self.assertEqual([row for row, _i, _t in P.iter_portal_rows(plain, 'data', envelope=True)],
                         [{'id': 1}, {'id': 2}])

    def test_a_call_is_never_acknowledged_and_dropped(self):
        """A list key that is not in the call must not turn a lead into nothing:
        the hub would answer "received" and the lead would be gone."""
        lead = {'id': 4, 'name': 'Ravi'}
        self.assertEqual([row for row, _i, _t in P.iter_portal_rows(lead, 'data')], [lead])
        event = {'id': 'lead-created-4', 'type': 'lead.created', 'entity': lead}
        self.assertEqual(list(P.iter_portal_rows(event, 'data', envelope=True)),
                         [(lead, 'lead-created-4', 'lead.created')])
        # the key is there and the list is empty: nothing came, and nothing is made up
        self.assertEqual(list(P.iter_portal_rows({'data': []}, 'data')), [])
        # an empty call is a ping
        self.assertEqual(list(P.iter_portal_rows({}, '')), [])

    def test_find_rows_in_a_list_answer(self):
        self.assertEqual(P.find_rows({'pagination': {'page': 1}, 'data': [{'id': 1}]}, ''), ([{'id': 1}], 'data'))
        self.assertEqual(P.find_rows({'results': []}, ''), ([], 'results'))
        self.assertEqual(P.find_rows([{'id': 1}], ''), ([{'id': 1}], ''))
        self.assertEqual(P.find_rows({'a': {'leads': [{'id': 3}]}}, 'a.leads'), ([{'id': 3}], 'a.leads'))
        self.assertEqual(P.find_rows({'total': 0}, ''), ([], ''))

    def test_meta_lead_keeps_what_was_asked_for(self):
        d = P.parse_meta_lead({'id': '11', 'platform': 'ig', 'is_organic': False, 'ad_name': 'Marina 2BR',
                               'field_data': [{'name': 'email', 'values': ['a@x.com']}]})
        self.assertEqual(d['extra'], {'platform': 'ig', 'ad_name': 'Marina 2BR'})


if __name__ == '__main__':
    unittest.main()
