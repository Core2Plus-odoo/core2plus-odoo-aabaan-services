# -*- coding: utf-8 -*-
"""One address per channel: /lead-hub/<token>

GET  answers the Meta webhook handshake (hub.challenge).
POST checks the call, stores every event, then creates the leads.
A call that is stored is answered 200 even when its lead later fails:
the event stays in the log and is retried, so the sender need not resend.
"""
import hmac
import json
import logging

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)


def _reply(body, status=200, content_type='text/plain'):
    return request.make_response(body, status=status, headers=[('Content-Type', content_type)])


class LeadHub(http.Controller):

    @http.route('/lead-hub/<string:token>', type='http', auth='public', methods=['GET', 'POST'], csrf=False)
    def hook(self, token, **kw):
        channel = request.env['lead.hub.channel'].sudo().search([('token', '=', token)], limit=1)
        if not channel:
            return request.not_found()
        if not channel.enabled:
            return _reply('disabled', 403)
        if request.httprequest.method == 'GET':
            sent = kw.get('hub.verify_token') or ''
            if (kw.get('hub.mode') == 'subscribe' and channel.verify_token
                    and hmac.compare_digest(sent.encode(), channel.verify_token.encode())):
                return _reply(kw.get('hub.challenge') or '')
            return _reply('forbidden', 403)
        body = request.httprequest.get_data()
        try:
            payload = json.loads(body or b'{}')
        except ValueError:
            return _reply('invalid json', 400)
        if not channel._authenticate(body, request.httprequest.headers, payload):
            return _reply('forbidden', 403)
        stored = request.env['lead.hub.event'].sudo()._register(channel, channel._split_events(payload))
        return _reply(json.dumps({'received': stored}), content_type='application/json')
