# -*- coding: utf-8 -*-
{
    'name': 'FM Customer Care Dashboard',
    'version': '19.0.1.0.2',
    'category': 'Services/Helpdesk',
    'summary': 'Customer Care at a glance: requests, fixes, waiting, ratings '
               'and what to do today, from Helpdesk',
    'description': """
Customer Care Dashboard — "Customer Care at a glance"
=====================================================

One page after the client's reference, under Helpdesk → Customer Care
Dashboard, for helpdesk users:

- five questions: how many asked for help, how many we fixed, how many
  are still waiting, are customers happy, did we fix it the first time;
- requests against fixes over 12 months and where requests come from;
- the list to do today: late tickets, AMC customers at risk, unhappy
  customers, unassigned tickets, tickets waiting over two weeks;
- speed (first reply, full fix, on time against the SLA), branches, top
  agents and what customers ask about.

A request is a Helpdesk ticket; a ticket's branch follows its order,
visit, the customer's contract or address, by the CEO Dashboard's rules.
""",
    'author': 'C2P Consultants FZC LLC',
    'license': 'OPL-1',
    'depends': ['fm_command_centre', 'helpdesk', 'sale_management'],
    'data': [
        'views/menu.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'fm_care_dashboard/static/src/**/*',
        ],
    },
    'installable': True,
    'application': False,
}
