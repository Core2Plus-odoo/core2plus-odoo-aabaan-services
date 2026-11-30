# -*- coding: utf-8 -*-
{
    'name': 'FM Sales Team Dashboard',
    'version': '19.0.1.4.0',
    'category': 'Sales',
    'summary': 'Sales Team Dashboard: salespeople against target, quotations, '
               'pipeline, teams, customers, collections and follow-ups',
    'description': """
Sales Team Dashboard — "One Team, One Target"
=============================================

Nine pages after the client's reference, under Sales → Sales Team
Dashboard, for sales managers:

1. Sales Overview — bookings, quotations, month progress, sales by team,
   top performers.
2. Leaderboard — who is leading, podium and full ranking.
3. Targets & Achievement — pace, projection, salesperson and team targets.
4. Quotation Funnel — status, age, by salesperson, biggest open quotes.
5. CRM Pipeline — by stage, lost reasons, biggest opportunities.
6. Teams — every sales team side by side.
7. Customers & Products — top customers, services and categories.
8. Collections — receivables by age, salesperson and customer.
9. Follow-ups — planned activities on quotes, deals and customers.

A **CRM Dashboard** (CRM app and CEO Dashboard) shows the CRM pipeline
exactly as it stands, stage by stage with the board's own totals, then
lets it be filtered by period, team, salesperson, service and channel:
KPIs, created/won/lost trend, forecast by expected closing, salespeople,
services, teams, channels, pipeline health, ageing, lost reasons,
activities and the biggest, latest won and latest lost deals.

Sales are read from CRM by default: the expected revenue of opportunities
moved to a won stage in the month, credited to the opportunity's
salesperson. A toolbar switch reads invoices instead (revenue excluding
VAT, less recharged fees, by the CEO Dashboard's own rules). Collections
and receivables are always invoices. Targets are set under
CEO Dashboard → Configuration → Sales Team Targets.
""",
    'author': 'C2P Consultants FZC LLC',
    'license': 'OPL-1',
    'depends': ['fm_command_centre', 'sale_management', 'crm', 'account'],
    'data': [
        'views/menu.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'fm_sales_dashboard/static/src/**/*',
        ],
    },
    'installable': True,
    'application': False,
}
