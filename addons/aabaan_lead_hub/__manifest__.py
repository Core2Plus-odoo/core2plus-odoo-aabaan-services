# -*- coding: utf-8 -*-
{
    'name': 'Aabaan Lead Hub',
    'version': '19.0.1.2.1',
    'category': 'Sales/CRM',
    'summary': 'One inbound door for portal, ad and messaging leads, with an event log',
    'description': """
Aabaan Lead Hub
===============

Extends **Aabaan Real Estate**. Every lead source gets its own channel, with
its own secret address, that can be switched on or off:

- Property portals: Bayut, Dubizzle, Property Finder.
- Google Ads lead forms and Facebook / Instagram Lead Ads.
- WhatsApp, Messenger and Instagram Direct messages.

Each channel is a card with its logo, its status and a page that says what
the source needs before it can be connected: what to ask the source for, what
to give it, and what is still missing here.

Each incoming call is stored as an event before anything else happens, so a
failed lead can be retried and nothing is lost. A lead is never created twice
for the same source reference. Everything belongs to one company.

Every call is checked: Meta and Property Finder by their signature, Google by
its key. Property Finder is the one source the hub registers its own address
with: test the API key from the channel, then subscribe.

A copy of the database (staging, a development build) is switched off and
loses the keys that call a source, so it cannot act as the live one.

Nothing is sent back to the customer automatically.
""",
    'author': 'C2P Consultants FZC LLC',
    'website': 'https://c2p.ae',
    'license': 'OPL-1',
    'depends': ['aabaan_real_estate'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/ir_cron.xml',
        'views/hub_channel_views.xml',
        'views/hub_event_views.xml',
        'views/crm_lead_views.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web.assets_backend': ['aabaan_lead_hub/static/src/lead_hub.scss'],
    },
    'post_init_hook': '_post_init',
    'installable': True,
    'application': False,
}
