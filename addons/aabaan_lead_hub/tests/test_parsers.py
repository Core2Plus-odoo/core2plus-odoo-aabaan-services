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
            'lead_id': 'L1', 'gclid': 'g1', 'google_key': 'k',
            'user_column_data': [
                {'column_id': 'FULL_NAME', 'string_value': 'Ali Khan'},
                {'column_id': 'PHONE_NUMBER', 'string_value': '+971 50 111 2222'},
                {'column_id': 'EMAIL', 'string_value': 'a@x.com'},
                {'column_id': 'BEDROOMS', 'column_name': 'Bedrooms', 'string_value': '2'}]})
        self.assertEqual((d['name'], d['phone'], d['email']), ('Ali Khan', '+971501112222', 'a@x.com'))
        self.assertEqual(d['external_ref'], 'gads:L1')
        self.assertIn('Bedrooms: 2', d['message'])
        self.assertEqual(d['extra']['gclid'], 'g1')
        self.assertTrue(P.check_google_key({'google_key': 'k'}, 'k'))
        self.assertFalse(P.check_google_key({'google_key': 'x'}, 'k'))
        self.assertFalse(P.check_google_key({'google_key': ''}, ''))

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
            'contacts': [{'user_id': 'US.123', 'username': 'omar.k', 'profile': {'name': 'Omar'}}],
            'messages': [
                {'from_user_id': 'US.123', 'id': 'w2', 'type': 'text', 'text': {'body': 'Villa?'}},
                {'from_user_id': 'US.123', 'id': 'w3', 'type': 'system', 'system': {}},
                {'id': 'w4', 'type': 'text', 'text': {'body': 'nobody'}}]}}]}]}))
        self.assertEqual(len(out), 1, 'system notices and senderless messages are not enquiries')
        self.assertEqual(out[0]['phone'], '')
        self.assertEqual(out[0]['name'], 'Omar')
        self.assertEqual(out[0]['thread_key'], 'US.123')
        self.assertEqual(out[0]['extra'], {'whatsapp_username': 'omar.k'})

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


if __name__ == '__main__':
    unittest.main()
