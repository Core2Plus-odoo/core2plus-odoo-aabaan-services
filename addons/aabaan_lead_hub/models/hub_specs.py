# -*- coding: utf-8 -*-
"""What each lead source needs before it can be connected.

Plain data, no Odoo imports. The channel form renders it as the
"What this source needs" page, with a live tick against every item the hub
can check itself.

``evidence`` says where the facts come from:

* ``official``  the source's own documentation, read on 5 Dec 2026
* ``vendor``    no public documentation from the source; the description
                comes from CRM vendors' setup guides and has to be confirmed
                in writing by the source before anything is built on it

Keep this file in step with the sources: when one of them changes how leads
are delivered, this is the only place that has to change for the screens to
say so.
"""

META_LINK = ('Meta: webhooks for lead ads',
             'https://developers.facebook.com/docs/graph-api/webhooks/getting-started/webhooks-for-leadgen')

_META_ONE_APP = (
    'One Meta app can serve all four Meta channels. A Meta app has one address '
    'per object, so Lead Ads and Messenger share the Page address: give Meta the '
    'address of either channel and the hub files every event under the right one. '
    'Each Meta channel that is switched on needs the same app secret.')

_META_VERIFY = (
    'Switch the channel on before saving the address in Meta: Meta checks the '
    'address the moment it is saved.')

_PORTAL_CHECK = (
    'If a shared key is set, every call must carry it: in an X-Lead-Hub-Key '
    'header, in an Authorization: Bearer header, or as key=… at the end of the '
    'address. Without a shared key the address itself is the only secret, so keep '
    'it private and use "New address" if it leaks.')

_PORTAL_UNIT = (
    'A lead links to its unit when the listing reference sent by the portal '
    'equals the unit\'s Listing Ref. in Inventory.')

SPECS = {
    'bayut': {
        'evidence': 'vendor',
        'summary': (
            'Bayut publishes no developer documentation. Lead access for a CRM is '
            'arranged through the Bayut account manager. CRM vendors describe an API '
            'key, usually valid for Dubizzle as well, with which leads are collected '
            'every few minutes; some also describe WhatsApp leads being pushed to an '
            'address.'),
        'needs': [
            'Written confirmation from the Bayut account manager of how leads can '
            'reach a CRM: pushed to an address, collected with an API key, or by email.',
            'The lead API key for the agency account and the API documentation that '
            'goes with it.',
            'Which lead types are included (email, call, WhatsApp) and which field '
            'names the listing.',
        ],
        'give': [
            'This channel\'s address, if Bayut agrees to push leads to it.',
            'The shared key, if Bayut can send one with each call.',
        ],
        'checks': _PORTAL_CHECK,
        'notes': [
            'Collecting leads with Bayut\'s API key is not built yet: it needs '
            'Bayut\'s written API documentation first.',
            'Until Bayut confirms, forward Bayut lead emails to the real-estate '
            'team\'s CRM email address (standard Odoo).',
            _PORTAL_UNIT,
        ],
        'account_help': 'Bayut agency ID: the number at the end of the agency page address.',
        'hint': 'Ask Bayut how leads are sent, then switch on',
        'links': [],
    },
    'dubizzle': {
        'evidence': 'vendor',
        'summary': (
            'Dubizzle belongs to the same group as Bayut and publishes no developer '
            'documentation either. CRM vendors describe one API key covering both '
            'portals, issued by the account manager.'),
        'needs': [
            'The same request as for Bayut: one message to the account manager '
            'usually covers both portals.',
            'Confirmation that the key or the push includes Dubizzle leads, and how '
            'a Dubizzle lead is told apart from a Bayut one.',
        ],
        'give': [
            'This channel\'s address, if Dubizzle agrees to push leads to it.',
            'The shared key, if Dubizzle can send one with each call.',
        ],
        'checks': _PORTAL_CHECK,
        'notes': [
            'Collecting leads with an API key is not built yet: it needs the '
            'portal\'s written API documentation first.',
            'Until the portal confirms, forward Dubizzle lead emails to the '
            'real-estate team\'s CRM email address (standard Odoo).',
            _PORTAL_UNIT,
        ],
        'account_help': 'Dubizzle agency or account ID.',
        'hint': 'Ask Dubizzle how leads are sent, then switch on',
        'links': [],
    },
    'property_finder': {
        'evidence': 'official',
        'summary': (
            'Property Finder offers the Enterprise API 2.0 free of charge. A Decision '
            'Maker on the PF Expert account creates the API key, and a webhook tells '
            'the CRM when a lead arrives.'),
        'needs': [
            'An API key and secret created by the account\'s Decision Maker in PF '
            'Expert: Developer Resources → API Credentials → New API Key, with the '
            'Leads scope switched on. At most 3 live keys, each expiring within 365 days.',
            'The API documentation from Developer Resources, for the lead event and '
            'the lead fields.',
            'A webhook subscription for new leads pointing at this channel\'s address. '
            'Property Finder integration support: integration.support@propertyfinder.ae.',
        ],
        'give': [
            'This channel\'s address, as the webhook target.',
        ],
        'checks': (
            'Property Finder documents no signature on its webhook calls. '
            + _PORTAL_CHECK),
        'notes': [
            'Property Finder\'s sandbox cannot test leads yet, so the first test is a '
            'real enquiry.',
            'If the webhook carries only the lead number, reading the lead with the '
            'API key is a further build step. The API documentation settles this.',
            'Property Finder allows 60 API requests a minute.',
            _PORTAL_UNIT,
        ],
        'account_help': 'Property Finder client or account ID.',
        'hint': 'Create the PF API key and webhook, then switch on',
        'links': [
            ('Property Finder: Enterprise API 2.0',
             'https://support.propertyfinder.ae/hc/en-us/articles/28266806720914'),
        ],
    },
    'google_ads': {
        'evidence': 'official',
        'summary': (
            'Google Ads sends every lead-form submission to a webhook as it happens. '
            'Nothing has to be approved by Google.'),
        'needs': [
            'A Google Ads account with a lead form asset.',
        ],
        'give': [
            'In the lead form\'s webhook settings: this channel\'s address as the '
            'Webhook URL and the shared key as the Key.',
            'Switch the channel on, then use "Send test data" in Google Ads: the test '
            'shows in Events as Ignored.',
        ],
        'checks': (
            'Google puts the key inside every call and the hub compares it with the '
            'shared key. Google adds no signature.'),
        'notes': [
            'Google can send the same lead twice. The hub keeps one.',
            'Google does not resend a call that was refused, so a wrong key loses '
            'leads until it is corrected. Leads stay downloadable from Google Ads as '
            'a CSV file for 30 days.',
        ],
        'account_help': 'Google Ads customer ID, for reference.',
        'hint': 'Ready to switch on',
        'links': [
            ('Google Ads: lead form webhook',
             'https://developers.google.com/google-ads/webhook/docs/implementation'),
        ],
    },
    'facebook_leads': {
        'evidence': 'official',
        'summary': (
            'Meta tells the hub that a lead exists; the hub then reads the answers '
            'from Meta with a Page token. Instagram lead ads use the same Page forms, '
            'so Facebook and Instagram leads both arrive here.'),
        'needs': [
            'A Meta app in the business\'s developer account, set Live, with the '
            'Webhooks product subscribed to the Page object\'s "leadgen" field.',
            'Permissions on that app: leads_retrieval, pages_manage_metadata, '
            'pages_show_list, pages_read_engagement and ads_management '
            '(pages_manage_ads as well to read ad-level details).',
            'The app installed on the Facebook Page (subscribed_apps with '
            'subscribed_fields=leadgen), by someone who can advertise for the Page.',
            'A long-lived Page access token from that person, so the hub can read each lead.',
            'In Meta Business Suite, Leads Access Manager must not block the app or that person.',
        ],
        'give': [
            'In the Meta app, Webhooks → Page: this channel\'s address as the Callback '
            'URL and the verify token entered here.',
            _META_VERIFY,
        ],
        'checks': (
            'Meta signs every call with the app secret (X-Hub-Signature-256). A call '
            'that is unsigned or signed with another secret is refused.'),
        'notes': [
            _META_ONE_APP,
            'Standard Access covers only people who have a role on the Meta app. If '
            'leads from the public do not arrive, the permissions need Advanced '
            'Access through App Review, with Business Verification.',
            'Leads are read with the Graph API version in the system parameter '
            'aabaan_lead_hub.graph_version. Raise it when Meta retires that version.',
            'Meta sends nothing if the Page has disabled apps in its settings. Lead '
            'notices can be a few minutes late.',
        ],
        'account_help': 'Facebook Page ID.',
        'hint': 'Ready to switch on',
        'links': [
            META_LINK,
            ('Meta: retrieving leads',
             'https://developers.facebook.com/documentation/ads-commerce/marketing-api/guides/lead-ads/retrieving'),
        ],
    },
    'messenger': {
        'evidence': 'official',
        'summary': (
            'A message to the Facebook Page opens a lead. Later messages from the same '
            'person are added to that lead.'),
        'needs': [
            'The Meta app set Live, with the Page object\'s "messages" field subscribed.',
            'The app connected to the Page: Meta Business Suite → All tools → Business '
            'Apps, or subscribed_apps with subscribed_fields=messages.',
            'Advanced Access for messaging through App Review. With Standard Access '
            'Meta only delivers messages from people who have a role on the app.',
        ],
        'give': [
            'In the Meta app, Messenger → Settings: this channel\'s address as the '
            'Callback URL and the verify token entered here.',
            _META_VERIFY,
        ],
        'checks': (
            'Meta signs every call with the app secret (X-Hub-Signature-256). A call '
            'that is unsigned or signed with another secret is refused.'),
        'notes': [
            _META_ONE_APP,
            'Messenger gives a Page-scoped ID, not a name or phone number: the lead '
            'is called "Enquiry" until the agent fills it in.',
            'Meta expects an answer within 5 seconds and unsubscribes the Page after '
            'an hour of failures. The hub stores the message first and answers at once.',
            'The hub does not reply to the customer.',
        ],
        'account_help': 'Facebook Page ID.',
        'hint': 'Ready to switch on',
        'links': [
            ('Meta: Messenger webhooks',
             'https://developers.facebook.com/documentation/business-messaging/messenger-platform/webhooks'),
        ],
    },
    'instagram_dm': {
        'evidence': 'official',
        'summary': (
            'A direct message to the Instagram professional account opens a lead. '
            'Later messages from the same person are added to that lead.'),
        'needs': [
            'An Instagram professional account.',
            'In the Instagram app: Settings → Messages and story replies → Message '
            'controls → Connected tools → allow access to messages.',
            'The Meta app set Live, with the Instagram object\'s "messages" field subscribed.',
            'Permissions, depending on how the app signs in. Facebook Login: '
            'instagram_basic, instagram_manage_messages and pages_manage_metadata, with '
            'the Instagram account linked to a Facebook Page. Instagram Login: '
            'instagram_business_basic and instagram_business_manage_messages.',
        ],
        'give': [
            'In the Meta app\'s Instagram webhook settings: this channel\'s address as '
            'the Callback URL and the verify token entered here.',
            _META_VERIFY,
        ],
        'checks': (
            'Meta signs every call with the app secret (X-Hub-Signature-256). A call '
            'that is unsigned or signed with another secret is refused.'),
        'notes': [
            'Refused calls usually mean the wrong secret: an app that uses Instagram '
            'Login shows a separate Instagram app secret on its Instagram page. Check '
            'which one Meta signs with in the app\'s webhook settings.',
            'Instagram gives an Instagram-scoped ID, not a name or phone number: the '
            'lead is called "Enquiry" until the agent fills it in.',
            'The hub does not reply to the customer.',
        ],
        'account_help': 'Instagram account ID.',
        'hint': 'Ready to switch on',
        'links': [
            ('Meta: Instagram messaging',
             'https://developers.facebook.com/documentation/business-messaging/instagram-messaging/get-started'),
        ],
    },
    'whatsapp': {
        'evidence': 'official',
        'summary': (
            'A WhatsApp message to the business number opens a lead with the sender\'s '
            'number and profile name. Later messages join the same lead.'),
        'needs': [
            'A Meta business portfolio with a WhatsApp Business Account and a phone '
            'number registered on the Cloud API.',
            'The Meta app with the WhatsApp product, subscribed to the "messages" field.',
        ],
        'give': [
            'In the Meta app, WhatsApp → Configuration: this channel\'s address as the '
            'Callback URL and the verify token entered here. Then subscribe to "messages".',
            _META_VERIFY,
        ],
        'checks': (
            'Meta signs every call with the app secret (X-Hub-Signature-256). A call '
            'that is unsigned or signed with another secret is refused.'),
        'notes': [
            'A Meta app has one WhatsApp address. If Odoo\'s own WhatsApp app uses the '
            'same Meta app, the two cannot both receive: use a second Meta app, or let '
            'the Odoo WhatsApp app handle the conversations.',
            'Since 2026 a sender who uses a WhatsApp username can arrive without a '
            'phone number. The hub then recognises the person by Meta\'s user ID and '
            'the lead has no phone until the agent asks for it.',
            'Receiving needs no access token. The hub does not reply to the customer.',
        ],
        'account_help': 'WhatsApp phone number ID or Business Account ID.',
        'hint': 'Ready to switch on',
        'links': [
            ('Meta: WhatsApp webhook endpoint',
             'https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint'),
        ],
    },
}

EVIDENCE_LABEL = {
    'official': 'From the source\'s own documentation, read 5 Dec 2026.',
    'vendor': ('Not published by the source. Taken from CRM vendors\' setup guides: '
               'confirm it in writing with the account manager before relying on it.'),
}
