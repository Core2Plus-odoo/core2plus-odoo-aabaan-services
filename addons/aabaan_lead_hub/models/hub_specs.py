# -*- coding: utf-8 -*-
"""What each lead source needs before it can be connected.

Plain data, no Odoo imports. The channel form renders it as the
"What this source needs" page, with a live tick against every item the hub
can check itself.

``evidence`` says where the facts come from:

* ``official``  the source's own documentation
* ``partial``   the source confirms the route exists and how to ask for it,
                but publishes no technical detail
* ``vendor``    nothing from the source itself; the description comes from
                CRM vendors' setup guides and has to be confirmed in writing
                by the source before anything is built on it

The facts were checked on 5 Dec 2026. Keep this file in step with the
sources: when one of them changes how leads are delivered, this is the only
place that has to change for the screens to say so.
"""

_META_ONE_APP = (
    'One Meta app can serve all four Meta channels. A Meta app has one address '
    'per object, so Lead Ads and Messenger share the Page address: give Meta the '
    'address of either channel and the hub files every event under the right one.')

_META_VERIFY = (
    'Switch the channel on before saving the address in Meta: Meta checks the '
    'address the moment it is saved.')

_META_CHECK = (
    'Meta signs every call with the app secret (X-Hub-Signature-256). A call '
    'that is unsigned or signed with an unknown secret is refused. The secret '
    'of any Meta channel that is switched on is accepted.')

_PORTAL_CHECK = (
    'If a shared key is set, every call must carry it: in an X-Lead-Hub-Key '
    'header, in an Authorization: Bearer header, as key=… at the end of the '
    'address, or as a signature made with it. Without a shared key the address '
    'itself is the only secret, so keep it private and use "New address" if it leaks.')

_PORTAL_UNIT = (
    'A lead links to its unit when the listing reference sent by the portal '
    'equals the unit\'s Listing Ref. in Inventory.')

_PORTAL_MAPPING = (
    'A lead that arrives without a name, phone or email under the names the hub '
    'looks for stays in Events as Failed, with what the portal sent. Set the field '
    'mapping from those names and retry: nothing is lost.')

SPECS = {
    'bayut': {
        'evidence': 'partial',
        'summary': (
            'Bayut offers a Leads API on request. Its help centre says a Profolio '
            'agency asks support@bayut.com for it, that it covers call logs, email '
            'leads, WhatsApp leads, phone views, SMS clicks and WhatsApp views, and '
            'that it may be read as often as needed. No address, key format or field '
            'name is published.'),
        'needs': [
            'An email to support@bayut.com, copied to the account manager, asking for '
            'the Leads API for the agency and the document that describes it.',
            'In the same email: whether the credential is a key Bayut issues or a '
            'token generated in the agency dashboard, and whether it also returns '
            'Dubizzle leads.',
            'Whether leads can be pushed to this channel\'s address as well, how to '
            'register it and how those calls are signed.',
        ],
        'give': [
            'This channel\'s address, if Bayut agrees to push leads to it.',
            'The shared key, if Bayut can send one with each call.',
        ],
        'checks': _PORTAL_CHECK,
        'notes': [
            'CRM vendors contradict each other on the details: a key from the account '
            'manager or a token made in the dashboard, leads read every 5 to 15 minutes '
            'or pushed at once. Build on Bayut\'s own document, not on theirs.',
            'Reading leads with Bayut\'s key is not built yet: it needs that document first.',
            'Until then, forward Bayut lead emails to the real-estate team\'s CRM email '
            'address (standard Odoo).',
            _PORTAL_MAPPING,
            _PORTAL_UNIT,
        ],
        'account_help': 'Bayut agency ID: the number at the end of the agency page address.',
        'hint': 'Ask support@bayut.com for the Leads API',
        'links': [
            ('Bayut help: what is the Leads API?',
             'https://support.bayut.com/hc/en-us/articles/16703746688786-What-is-the-Leads-API'),
            ('Bayut help: requesting the Leads API',
             'https://support.bayut.com/hc/en-us/articles/16705233141778-Can-I-request-the-Leads-API-as-a-Profolio-user'),
        ],
    },
    'dubizzle': {
        'evidence': 'vendor',
        'summary': (
            'Dubizzle belongs to the same group as Bayut and publishes nothing on a '
            'leads API. CRM vendors say the Bayut credential returns Dubizzle leads '
            'too, and one describes WhatsApp leads being pushed to an address that '
            'Dubizzle\'s technical team registers.'),
        'needs': [
            'Confirmation, in the request to Bayut, that the Leads API credential also '
            'returns Dubizzle leads and how a Dubizzle lead is told apart.',
            'A request to the Dubizzle account manager to have this channel\'s address '
            'registered for WhatsApp leads, and how those calls can be recognised.',
            'Whether the advertising package publishes to Dubizzle at all: some Bayut '
            'packages do not.',
        ],
        'give': [
            'This channel\'s address, for the Dubizzle technical team to register.',
            'The shared key, if Dubizzle can send one with each call.',
        ],
        'checks': _PORTAL_CHECK,
        'notes': [
            'Reading leads with an API key is not built yet: it needs the portal\'s '
            'written documentation first.',
            'Until the portal confirms, forward Dubizzle lead emails to the '
            'real-estate team\'s CRM email address (standard Odoo).',
            _PORTAL_MAPPING,
            _PORTAL_UNIT,
        ],
        'account_help': 'Dubizzle agency or account ID.',
        'hint': 'Ask Dubizzle to register this address',
        'links': [],
    },
    'property_finder': {
        'evidence': 'official',
        'summary': (
            'Property Finder\'s Enterprise API is documented and free. A lead is '
            'pushed to this channel\'s address when it is created, assigned or changed.'),
        'needs': [
            'The agency account on PF Expert 2.0: the Enterprise API works with nothing older.',
            'An API key and secret of type "API Integration", created by the account\'s '
            'Decision Maker in PF Expert: Developer Resources → API Credentials, with '
            'the leads:read scope. At most 3 live keys, each expiring within 365 days.',
            'If the key screen offers a scope for webhooks, tick it too. Property Finder\'s '
            'reference does not name one; an outside integration says subscribing needs '
            'webhooks:full_access.',
            'A test account, on request from integration.support@propertyfinder.ae.',
        ],
        'give': [
            'Nothing by hand. Enter the API key and secret on the Connection page and press '
            '"Test the key": the hub signs in, reads one lead and lists the names Property '
            'Finder uses, without changing anything there.',
            'Then set a shared key of at most 32 characters, switch the channel on and press '
            '"Subscribe at Property Finder": the hub registers this address for '
            'lead.created, lead.updated and lead.assigned.',
        ],
        'checks': (
            'Property Finder signs each call with the secret it was given at subscription, '
            'which is this channel\'s shared key (X-Signature, HMAC-SHA256). A call with a '
            'wrong or missing signature is refused. Without a shared key Property Finder '
            'does not sign, and the address itself is the only secret: keep it private and '
            'use "New address" if it leaks.'),
        'notes': [
            'Project leads never send lead.created: they arrive as lead.assigned or '
            'lead.updated. All three are subscribed and the lead number keeps them to one lead.',
            '"Test the key" lists the names Property Finder uses for the lead fields. '
            + _PORTAL_MAPPING,
            'Neither button has been tried against Property Finder itself yet: no API key '
            'was available when they were written. Try them on the test account first.',
            'After "New address" or a change of the shared key, subscribe again: Property '
            'Finder keeps calling the address and signing with the key it was given.',
            'Only the live database can be registered: a copy of it (staging) is switched '
            'off and loses its source keys.',
            'Leads are not yet read from Property Finder on a schedule as a safety net: that '
            'needs the filter names from its reference, which sits behind the PF Expert login.',
            'The older PF Expert hooks (lead.new) are being switched off. Do not use them.',
            'How long Property Finder waits for an answer, and whether it repeats a call '
            'that failed, is not published: ask integration.support@propertyfinder.ae.',
            _PORTAL_UNIT,
        ],
        'account_help': 'Property Finder client or account ID.',
        'hint': 'Ready to switch on',
        'links': [
            ('Property Finder: Enterprise API with PF Expert 2.0',
             'https://support.propertyfinder.ae/hc/en-us/articles/28266806720914'),
            ('Property Finder: Enterprise API reference',
             'https://api-docs.propertyfinder.net/enterprise-api/index.html'),
        ],
    },
    'google_ads': {
        'evidence': 'official',
        'summary': (
            'Google Ads sends every lead-form submission to a webhook as it happens. '
            'Nothing has to be approved by Google.'),
        'needs': [
            'A Google Ads account with a lead form asset, and a user who may edit it.',
        ],
        'give': [
            'In the lead form, under the option to export leads through a webhook: this '
            'channel\'s address as the Webhook URL and the shared key as the Key.',
            'Switch the channel on, then use "Send test data" in Google Ads: the test '
            'shows in Events as Ignored.',
        ],
        'checks': (
            'Google puts the key inside every call and the hub compares it with the '
            'shared key. Google adds no signature.'),
        'notes': [
            'Google can send the same lead twice. The hub keeps one.',
            'Google does not resend a call that was refused, so a wrong key loses '
            'leads until it is corrected. Leads also stay downloadable from Google Ads '
            'as a file for a limited time.',
            'When the form asks for the community or the number of bedrooms, the hub '
            'puts the answers on the lead.',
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
            'pages_show_list, pages_read_engagement, ads_management and pages_manage_ads.',
            'The app installed on the Facebook Page (subscribed_apps with '
            'subscribed_fields=leadgen), by someone who can advertise for the Page.',
            'A long-lived Page access token from that person, or a system-user token, '
            'so the hub can read each lead.',
            'In Meta Business Suite, Leads Access Manager must not block the app or that person.',
        ],
        'give': [
            'In the Meta app, Webhooks → Page: this channel\'s address as the Callback '
            'URL and the verify token entered here.',
            _META_VERIFY,
        ],
        'checks': _META_CHECK,
        'notes': [
            _META_ONE_APP,
            'An app owned by the same business as the Page, used by people who hold a '
            'role on it, should work without App Review. Meta does not say so outright '
            'for lead ads: test with the Lead Ads Testing Tool, and apply for review if '
            'real leads do not arrive.',
            'The Test button in Meta\'s Webhooks dashboard sends a made-up lead that '
            'cannot be read back, so it shows in Events as Failed. That is expected.',
            'Meta keeps a lead for 90 days and repeats an unanswered notice for 36 hours.',
            'Leads are read with the Graph API version in the system parameter '
            'aabaan_lead_hub.graph_version (v27.0 at install). Raise it when Meta '
            'retires that version.',
        ],
        'account_help': 'Facebook Page ID.',
        'hint': 'Ready to switch on',
        'links': [
            ('Meta: webhooks for lead ads',
             'https://developers.facebook.com/docs/graph-api/webhooks/getting-started/webhooks-for-leadgen'),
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
            'Permissions pages_messaging and pages_manage_metadata.',
            'The app connected to the Page: Meta Business Suite → All tools → Business '
            'Apps, or subscribed_apps with subscribed_fields=messages.',
        ],
        'give': [
            'In the Meta app, Messenger → Settings: this channel\'s address as the '
            'Callback URL and the verify token entered here.',
            _META_VERIFY,
        ],
        'checks': _META_CHECK,
        'notes': [
            _META_ONE_APP,
            'Meta\'s own pages disagree on whether App Review is needed for a business\'s '
            'own Page. Publish the app, send a message from an account that has no role '
            'on it, and apply for Advanced Access on pages_messaging if it does not arrive.',
            'Messenger gives a Page-scoped ID, not a name or phone number: the lead '
            'is called "Enquiry" until the agent fills it in.',
            'Meta expects an answer within 5 seconds. The hub stores the message first '
            'and answers at once.',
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
        'checks': _META_CHECK,
        'notes': [
            'An app that signs in with Instagram is reported to sign its calls with the '
            'Instagram app secret shown on its Instagram page, not the main app secret. '
            'Meta does not state this: if calls are refused, enter that secret here.',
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
            'profile name and, when Meta shares it, the phone number. Later messages '
            'join the same lead.'),
        'needs': [
            'A Meta business portfolio with a WhatsApp Business Account and a phone '
            'number registered on the Cloud API.',
            'A Meta app with the WhatsApp product, subscribed to the account '
            '(subscribed_apps) and to the "messages" field.',
        ],
        'give': [
            'In the Meta app, WhatsApp → Configuration: this channel\'s address as the '
            'Callback URL and the verify token entered here. Then subscribe to "messages".',
            _META_VERIFY,
        ],
        'checks': _META_CHECK,
        'notes': [
            'Give the Lead Hub its own Meta app if Odoo\'s WhatsApp app is in use: an app '
            'has one WhatsApp address, but several apps can listen to the same account. '
            'Try it on a test number first.',
            'Since April 2026 every message carries Meta\'s user ID, and a sender who '
            'uses a WhatsApp username can arrive without a phone number. The hub keeps '
            'the conversation on the user ID and stores the number whenever it comes.',
            'Meta repeats an unanswered message for up to 7 days.',
            'Receiving needs no access token. The hub does not reply to the customer.',
        ],
        'account_help': 'WhatsApp phone number ID or Business Account ID.',
        'hint': 'Ready to switch on',
        'links': [
            ('Meta: WhatsApp webhook endpoint',
             'https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint'),
            ('Meta: business-scoped user IDs',
             'https://developers.facebook.com/documentation/business-messaging/whatsapp/business-scoped-user-ids/'),
        ],
    },
}

EVIDENCE_LABEL = {
    'official': 'From the source\'s own documentation, checked 5 Dec 2026.',
    'partial': ('The source confirms this route and how to ask for it, checked 5 Dec 2026. '
                'It publishes no technical detail: that comes with its own document.'),
    'vendor': ('Not published by the source. Taken from CRM vendors\' setup guides: '
               'confirm it in writing with the account manager before relying on it.'),
}
