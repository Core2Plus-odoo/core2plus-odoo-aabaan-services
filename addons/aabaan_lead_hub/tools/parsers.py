"""Pure payload parsers (no Odoo imports) so they can be unit tested alone.

Every parser returns a plain dict with the keys:
name, phone, email, message, external_ref, thread_key, property_ref, extra,
areas, bedrooms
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
         'external_ref': '', 'thread_key': '', 'property_ref': '', 'extra': {},
         'areas': '', 'bedrooms': 0}
    d.update(kw)
    d['phone'] = normalize_phone(d['phone'])
    return d


def verify_hex_signature(body, secret, header):
    """HMAC-SHA256 of the raw body, sent as a hexadecimal string.

    Property Finder sends it in X-Signature when a secret was given at
    subscription. A "sha256=" prefix is accepted too. body is bytes.
    """
    if not secret or not header:
        return False
    sent = str(header).strip().lower()
    if sent.startswith('sha256='):
        sent = sent.split('=', 1)[1]
    expected = hmac.new(str(secret).encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sent)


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
# Google's own names for what it sends with a lead (webhook implementation
# page, updated 5 May 2026). gcl_id is the click ID.
_GOOGLE_EXTRA = ('gcl_id', 'campaign_id', 'form_id', 'adgroup_id', 'creative_id',
                 'asset_group_id', 'lead_stage', 'lead_submit_time', 'lead_source')


def parse_google_ads(payload):
    cols = {}
    message_bits = []
    areas, bedrooms = '', 0
    for col in payload.get('user_column_data') or []:
        cid = col.get('column_id') or ''
        val = col.get('string_value') or ''
        if cid in _GOOGLE_COLS:
            cols[_GOOGLE_COLS[cid]] = val
            continue
        if not val:
            continue
        # column_name is deprecated and not always sent: fall back on the ID.
        label = col.get('column_name') or cid.replace('_', ' ').capitalize()
        message_bits.append('%s: %s' % (label, val))
        if cid == 'PROPERTY_COMMUNITY':
            areas = val
        elif cid == 'NUMBER_OF_BEDROOMS':
            digits = re.match(r'\s*(\d+)', val)
            bedrooms = int(digits.group(1)) if digits else 0
    name = cols.get('name') or ' '.join(
        p for p in (cols.get('first'), cols.get('last')) if p)
    return _blank(
        name=name, phone=cols.get('phone', ''), email=cols.get('email', ''),
        message='\n'.join(message_bits), areas=areas, bedrooms=bedrooms,
        external_ref='gads:%s' % payload.get('lead_id', '') if payload.get('lead_id') else '',
        extra={k: payload.get(k) for k in _GOOGLE_EXTRA if payload.get(k)},
    )


def check_google_key(payload, expected):
    """Google documents google_key, and its own test samples send Google_key."""
    sent = payload.get('google_key') or payload.get('Google_key') or ''
    return bool(expected) and hmac.compare_digest(str(sent), str(expected))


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
        # platform, is_organic and the names come back only when they were asked for.
        extra={k: graph_lead.get(k) for k in (
            'form_id', 'ad_id', 'adset_id', 'campaign_id', 'platform', 'is_organic',
            'ad_name', 'adset_name', 'campaign_name') if graph_lead.get(k)},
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

    Since April 2026 every message carries Meta's business-scoped user ID
    (``messages[].from_user_id``, ``contacts[].user_id``). A sender who uses
    a WhatsApp username can arrive with that ID alone: ``from`` / ``wa_id``
    are left out unless the business exchanged a message with the number in
    the last 30 days. So the conversation is keyed on the user ID whenever
    there is one, and the phone number is kept when it comes.
    """
    for entry in payload.get('entry') or []:
        for change in entry.get('changes') or []:
            v = change.get('value') or {}
            names, usernames = {}, {}
            for c in v.get('contacts') or []:
                profile = c.get('profile') or {}
                for key in (c.get('wa_id'), c.get('user_id')):
                    if key:
                        names[key] = profile.get('name', '')
                        usernames[key] = profile.get('username') or c.get('username') or ''
            for msg in v.get('messages') or []:
                if msg.get('type') == 'system':
                    continue  # number or id changes, not an enquiry
                wa = msg.get('from')
                uid = msg.get('from_user_id')
                who = uid or wa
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
    """Value at a dotted path: "sender.name", or "contacts.0.value" for a list."""
    cur = row
    for part in str(path).split('.'):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return ''
    return '' if cur is None or isinstance(cur, (dict, list)) else cur


def _first(row, paths):
    """A mapping entry is one path or several: the first that holds a value wins.

    Several, because a portal does not shape every kind of lead alike: a call
    lead and an email lead can keep the phone number in different places.
    """
    for path in paths if isinstance(paths, (list, tuple)) else [paths]:
        value = _dig(row, path) if path else ''
        if value != '':
            return value
    return ''


def map_portal_row(row, mapping, prefix):
    m = dict(DEFAULT_PORTAL_MAPPING)
    m.update({k: v for k, v in (mapping or {}).items() if v})
    ref = _first(row, m['external_ref'])
    return _blank(
        name=str(_first(row, m['name']) or ''), phone=_first(row, m['phone']),
        email=str(_first(row, m['email']) or ''), message=str(_first(row, m['message']) or ''),
        property_ref=str(_first(row, m['property_ref']) or ''),
        external_ref='%s:%s' % (prefix, ref) if ref else '',
    )


def field_names(row, limit=80):
    """The dotted names of everything a row holds, without the values.

    Used to show which names a portal uses, so the mapping can be set without
    anybody's personal details being copied into a log.
    """
    out = []

    def walk(node, prefix, depth):
        if len(out) >= limit or depth > 5:
            return
        if isinstance(node, dict):
            for key in sorted(node, key=str):
                walk(node[key], '%s.%s' % (prefix, key) if prefix else str(key), depth + 1)
        elif isinstance(node, list):
            if node and isinstance(node[0], (dict, list)):
                walk(node[0], '%s.0' % prefix if prefix else '0', depth + 1)
            elif prefix:
                out.append(prefix)
        elif prefix:
            out.append(prefix)

    walk(row, '', 0)
    return out[:limit]


def find_rows(data, json_path):
    """(rows, key) from the answer of a "list the leads" call.

    With no key set, the first list of objects in the answer is taken and its
    key is returned, so it can be shown and saved.
    """
    if json_path or isinstance(data, list):
        return [r for r in extract_rows(data, json_path) if isinstance(r, dict)], json_path or ''
    if isinstance(data, dict):
        for key in data:
            value = data[key]
            if isinstance(value, list) and (not value or isinstance(value[0], dict)):
                return value, str(key)
    return [], ''


def iter_portal_rows(payload, json_path, envelope=False):
    """(row, event id, event type) for every lead in a portal's call.

    With ``envelope``, a row wrapped in an event is unwrapped. Property Finder
    sends {"id": "lead-created-…", "type": "lead.created", "timestamp": …,
    "entity": {…the lead…}}.
    """
    rows = extract_rows(payload, json_path)
    if not rows and json_path and isinstance(payload, dict) and _dig_node(payload, json_path) is None:
        # The key set on the channel is not in this call. Read the call itself
        # rather than answer "received" and keep nothing of it.
        rows = [payload]
    for item in rows:
        if not isinstance(item, dict) or not item:
            continue  # an empty call is a ping, not a lead
        entity = item.get('entity')
        if envelope and isinstance(entity, dict) and item.get('type'):
            yield entity, str(item.get('id') or ''), str(item['type'])
        else:
            yield item, '', ''


def _dig_node(data, json_path):
    """What sits at a dotted key, whatever its kind; None when the key is not there."""
    cur = data
    for part in str(json_path).split('.'):
        cur = cur.get(part) if isinstance(cur, dict) else None
    return cur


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
