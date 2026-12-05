"""Pure payload parsers (no Odoo imports) so they can be unit tested alone.

Every parser returns a plain dict with the keys:
name, phone, email, message, external_ref, thread_key, property_ref, extra
"""
import hashlib
import hmac
import re


def normalize_phone(raw):
    if not raw:
        return ''
    s = re.sub(r'[^\d+]', '', str(raw))
    if s.startswith('00'):
        s = '+' + s[2:]
    return s


def _blank(**kw):
    d = {'name': '', 'phone': '', 'email': '', 'message': '',
         'external_ref': '', 'thread_key': '', 'property_ref': '', 'extra': {}}
    d.update(kw)
    d['phone'] = normalize_phone(d['phone'])
    return d


def verify_meta_signature(body, app_secret, header):
    """X-Hub-Signature-256: sha256=<hex>. body is bytes."""
    if not app_secret or not header or not header.startswith('sha256='):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.split('=', 1)[1])


# ---------------------------------------------------------------- Google Ads
_GOOGLE_COLS = {
    'FULL_NAME': 'name', 'FIRST_NAME': 'first', 'LAST_NAME': 'last',
    'EMAIL': 'email', 'PHONE_NUMBER': 'phone',
}


def parse_google_ads(payload):
    cols = {}
    message_bits = []
    for col in payload.get('user_column_data') or []:
        cid = col.get('column_id') or ''
        val = col.get('string_value') or ''
        if cid in _GOOGLE_COLS:
            cols[_GOOGLE_COLS[cid]] = val
        elif val:
            message_bits.append('%s: %s' % (col.get('column_name') or cid, val))
    name = cols.get('name') or ' '.join(
        p for p in (cols.get('first'), cols.get('last')) if p)
    return _blank(
        name=name, phone=cols.get('phone', ''), email=cols.get('email', ''),
        message='\n'.join(message_bits),
        external_ref='gads:%s' % payload.get('lead_id', '') if payload.get('lead_id') else '',
        extra={k: payload.get(k) for k in ('gclid', 'campaign_id', 'form_id', 'adgroup_id', 'creative_id') if payload.get(k)},
    )


def check_google_key(payload, expected):
    return bool(expected) and hmac.compare_digest(str(payload.get('google_key') or ''), str(expected))


# ---------------------------------------------------------------------- Meta
def iter_meta_leadgen(payload):
    """Yield (leadgen_id, page_id, form_id, ad_id) from a leadgen webhook."""
    for entry in payload.get('entry') or []:
        for change in entry.get('changes') or []:
            if change.get('field') != 'leadgen':
                continue
            v = change.get('value') or {}
            if v.get('leadgen_id'):
                yield (str(v['leadgen_id']), str(v.get('page_id') or ''),
                       str(v.get('form_id') or ''), str(v.get('ad_id') or ''))


def parse_meta_lead(graph_lead, prefix='meta'):
    """graph_lead: Graph API lead object with field_data."""
    fields = {}
    extra_bits = []
    for f in graph_lead.get('field_data') or []:
        key = (f.get('name') or '').lower()
        val = ', '.join(f.get('values') or [])
        if not val:
            continue
        fields[key] = val
        if key not in ('full_name', 'first_name', 'last_name', 'email', 'phone_number', 'phone'):
            extra_bits.append('%s: %s' % (f.get('name'), val))
    name = fields.get('full_name') or ' '.join(
        p for p in (fields.get('first_name'), fields.get('last_name')) if p)
    return _blank(
        name=name, phone=fields.get('phone_number') or fields.get('phone', ''),
        email=fields.get('email', ''), message='\n'.join(extra_bits),
        external_ref='%s:%s' % (prefix, graph_lead.get('id')) if graph_lead.get('id') else '',
        extra={k: graph_lead.get(k) for k in ('form_id', 'ad_id', 'adset_id', 'campaign_id') if graph_lead.get(k)},
    )


def iter_meta_messages(payload):
    """Messenger / Instagram DM: yield parsed dicts for inbound text messages."""
    for entry in payload.get('entry') or []:
        for m in entry.get('messaging') or []:
            msg = m.get('message') or {}
            if msg.get('is_echo') or not (msg.get('text') or msg.get('attachments')):
                continue
            sender = (m.get('sender') or {}).get('id')
            if not sender:
                continue
            text = msg.get('text') or '[attachment]'
            yield _blank(name='', message=text,
                         external_ref='msg:%s' % msg.get('mid') if msg.get('mid') else '',
                         thread_key=str(sender))


# ------------------------------------------------------------------ WhatsApp
def iter_whatsapp_messages(payload):
    """Inbound WhatsApp messages (Cloud API).

    Since 2026 a sender who uses a WhatsApp username can arrive without a
    phone number: ``from`` / ``wa_id`` are left out and Meta's user id
    (``from_user_id`` / ``user_id``) identifies the person instead.
    """
    for entry in payload.get('entry') or []:
        for change in entry.get('changes') or []:
            v = change.get('value') or {}
            names, usernames = {}, {}
            for c in v.get('contacts') or []:
                for key in (c.get('wa_id'), c.get('user_id')):
                    if key:
                        names[key] = (c.get('profile') or {}).get('name', '')
                        usernames[key] = c.get('username') or ''
            for msg in v.get('messages') or []:
                if msg.get('type') == 'system':
                    continue  # number or id changes, not an enquiry
                wa = msg.get('from')
                uid = msg.get('from_user_id')
                who = wa or uid
                if not who:
                    continue
                text = (msg.get('text') or {}).get('body') or '[%s]' % msg.get('type', 'message')
                username = usernames.get(wa) or usernames.get(uid) or ''
                yield _blank(name=names.get(wa) or names.get(uid) or '',
                             phone='+%s' % str(wa).lstrip('+') if wa else '',
                             message=text,
                             external_ref='wa:%s' % msg.get('id') if msg.get('id') else '',
                             thread_key=str(who),
                             extra={'whatsapp_username': username} if username else {})


# ------------------------------------------------------- Meta: one app, one door
def iter_meta_events(payload, default_code):
    """Sort one Meta call into (channel code, external_id, kind, data).

    A Meta app has a single address per object, so Lead Ads and Messenger
    arrive together on the Page object, while Instagram and WhatsApp have
    their own object. ``default_code`` is the channel that received the call
    and decides only when the call does not name its object.
    """
    obj = payload.get('object')
    if obj == 'whatsapp_business_account' or (not obj and default_code == 'whatsapp'):
        for p in iter_whatsapp_messages(payload):
            yield 'whatsapp', p['external_ref'], 'lead', p
        return
    if obj == 'instagram' or (not obj and default_code == 'instagram_dm'):
        for p in iter_meta_messages(payload):
            yield 'instagram_dm', p['external_ref'], 'lead', p
        return
    for leadgen_id, page_id, form_id, ad_id in iter_meta_leadgen(payload):
        yield ('facebook_leads', 'meta:%s' % leadgen_id, 'meta_fetch',
               {'leadgen_id': leadgen_id, 'page_id': page_id, 'form_id': form_id, 'ad_id': ad_id})
    for p in iter_meta_messages(payload):
        yield 'messenger', p['external_ref'], 'lead', p


# ------------------------------------------------------------ Property portals
DEFAULT_PORTAL_MAPPING = {
    'name': 'name', 'phone': 'phone', 'email': 'email',
    'message': 'message', 'external_ref': 'id', 'property_ref': 'listing_reference',
}


def _dig(row, path):
    cur = row
    for part in str(path).split('.'):
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return ''
    return '' if cur is None else cur


def map_portal_row(row, mapping, prefix):
    m = dict(DEFAULT_PORTAL_MAPPING)
    m.update(mapping or {})
    ref = _dig(row, m['external_ref'])
    return _blank(
        name=str(_dig(row, m['name']) or ''), phone=_dig(row, m['phone']),
        email=str(_dig(row, m['email']) or ''), message=str(_dig(row, m['message']) or ''),
        property_ref=str(_dig(row, m['property_ref']) or ''),
        external_ref='%s:%s' % (prefix, ref) if ref else '',
    )


def extract_rows(data, json_path):
    """Return the list of lead rows from an API/webhook JSON body."""
    if isinstance(data, list):
        return data
    cur = data
    for part in (json_path or '').split('.') if json_path else []:
        cur = cur.get(part) if isinstance(cur, dict) else None
    if isinstance(cur, list):
        return cur
    if isinstance(data, dict) and not json_path:
        return [data]
    return [cur] if isinstance(cur, dict) else []
