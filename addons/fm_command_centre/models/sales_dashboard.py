# -*- coding: utf-8 -*-
"""Data provider for the Sales Team Dashboard ("One Team, One Target").

A sibling of the CEO Dashboard in the same app and style, laid out after
the client's reference: 1 Sales Overview, 2 Leaderboard, 3 Targets,
4 Quotations, 5 Pipeline, 6 Teams, 7 Customers & Products, 8 Collections,
9 Follow-ups.

Same rules as the CEO Dashboard: every figure is read from the records,
nothing is estimated, and each figure carries the domain that opens the
records behind it.

* Sales = invoiced revenue excluding VAT, by invoice date, per invoice
  salesperson, less recharged fees (lab tests, attestation) exactly as the
  CEO Dashboard counts revenue.
* Orders = sales orders confirmed in the month (date of confirmation);
  quotations = quotations created in the month, by their current status.
* Targets = the monthly sales target (AED) per salesperson under
  Configuration > Sales Team Targets; a team's target is its members'.
"""
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models

from .fm_command_centre import RECHARGED


def _d(value):
    return fields.Date.to_string(value)


def _dt(value):
    return fields.Datetime.to_string(datetime.combine(value, time.min))


class FmCcSalesDashboard(models.AbstractModel):
    _name = 'fm.cc.sales.dashboard'
    _description = 'Sales Team Dashboard data provider'

    # ------------------------------------------------------------------
    # filters
    # ------------------------------------------------------------------

    def _cc(self):
        return self.env['fm.command.centre'].with_context(
            fm_cc_branch=self.env.context.get('fm_cc_branch') or False)

    def _who(self):
        return self.env.context.get('sd_team') or False, self.env.context.get('sd_user') or False

    def _inv_domain(self, ctx, start=None, end=None, types=('out_invoice', 'out_refund')):
        team, user = self._who()
        dom = self._cc()._inv_domain(ctx['states'], start, end, types)
        if team:
            dom.append(('team_id', '=', team))
        if user:
            dom.append(('invoice_user_id', '=', user))
        return dom

    def _so_domain(self):
        team, user = self._who()
        dom = [('company_id', 'in', self.env.companies.ids)]
        if team:
            dom.append(('team_id', '=', team))
        if user:
            dom.append(('user_id', '=', user))
        branch = self.env.context.get('fm_cc_branch')
        if branch and 'fm_cc_branch_id' in self.env['sale.order']._fields:
            dom.append(('fm_cc_branch_id', '=', branch))
        return dom

    def _lead_domain(self):
        team, user = self._who()
        dom = [('type', '=', 'opportunity'), ('active', '=', True),
               ('company_id', 'in', self.env.companies.ids + [False])]
        if team:
            dom.append(('team_id', '=', team))
        if user:
            dom.append(('user_id', '=', user))
        if 're_is_real_estate' in self.env['crm.team']._fields:
            dom.append(('team_id.re_is_real_estate', '=', False))
        return dom

    @api.model
    def _pct(self, part, whole, digits=1):
        return round(100.0 * part / whole, digits) if whole else None

    @api.model
    def _delta(self, cur, prev):
        return round(100.0 * (cur - prev) / abs(prev), 1) if prev else None

    # ------------------------------------------------------------------
    # sales by salesperson (invoiced, less recharged fees)
    # ------------------------------------------------------------------

    def _sales_by_user(self, ctx, start, end):
        Move = self.env['account.move']
        dom = self._inv_domain(ctx, start, end)
        out = defaultdict(float)
        for user, amount in Move._read_group(dom, ['invoice_user_id'], ['amount_untaxed_signed:sum']):
            out[user.id or False] += amount or 0.0
        lines = self.env['account.move.line'].search([
            ('move_id', 'any', dom), ('display_type', '=', 'product'),
            ('fm_cc_service', 'in', RECHARGED)])
        for line in lines:
            out[line.move_id.invoice_user_id.id or False] -= -line.balance
        return out

    # ------------------------------------------------------------------
    # entry point
    # ------------------------------------------------------------------

    @api.model
    def get_data(self, month=False, include_draft=True, team=False, user=False, branch=False):
        cc = self.env['fm.command.centre']
        start, end, as_of = cc._month_bounds(month)
        prev_start = start - relativedelta(months=1)
        states = cc._states(bool(include_draft))
        team_opts = self.env['crm.team'].search(
            [('company_id', 'in', self.env.companies.ids + [False])]
            + ([('re_is_real_estate', '=', False)] if 're_is_real_estate' in self.env['crm.team']._fields else []))
        team = team if team in team_opts.ids else False
        branch_opts = [{'id': b['id'], 'name': b['name']} for b in cc._branches()]
        branch = branch if branch in [b['id'] for b in branch_opts] else False
        me = self.with_context(sd_team=team, sd_user=user or False, fm_cc_branch=branch)
        ctx = {'start': start, 'end': end, 'as_of': as_of, 'prev_start': prev_start,
               'states': states, 'include_draft': bool(include_draft)}
        return me._get_data(ctx, team_opts, branch_opts, team, user, branch)

    def _get_data(self, ctx, team_opts, branch_opts, team, user, branch):
        start, end, prev_start = ctx['start'], ctx['end'], ctx['prev_start']
        Sale = self.env['sale.order']
        Move = self.env['account.move']
        company = self.env.company

        sales = self._sales_by_user(ctx, start, end)
        prev_sales = self._sales_by_user(ctx, prev_start, start)
        targets = {t.user_id.id: t for t in self.env['fm.cc.sales.target'].search([])}
        team_member_ids = set(self.env['crm.team'].browse(team).member_ids.ids) if team else None

        so_dom = self._so_domain()
        confirmed_dom = so_dom + [('state', '=', 'sale'), ('date_order', '>=', _dt(start)),
                                  ('date_order', '<', _dt(end))]
        quotes_dom = so_dom + [('create_date', '>=', _dt(start)), ('create_date', '<', _dt(end))]
        open_dom = so_dom + [('state', 'in', ['draft', 'sent'])]

        # salespeople shown: anyone with sales, orders, quotations or a target
        user_ids = set(k for k in sales if k) | set(k for k in prev_sales if k)
        for (u,) in Sale._read_group(confirmed_dom + [('user_id', '!=', False)], ['user_id'], []):
            user_ids.add(u.id)
        for (u,) in Sale._read_group(quotes_dom + [('user_id', '!=', False)], ['user_id'], []):
            user_ids.add(u.id)
        user_ids |= set(targets) if not user else set()
        if user:
            user_ids = {user}
        if team_member_ids is not None:
            user_ids = {u for u in user_ids if u in team_member_ids or sales.get(u)}
        users = self.env['res.users'].browse(sorted(user_ids)).exists()

        def grp(dom, field, agg):
            return {k.id or False: v for k, v in Sale._read_group(dom, [field], [agg])}

        orders_n = grp(confirmed_dom, 'user_id', '__count')
        orders_v = grp(confirmed_dom, 'user_id', 'amount_untaxed:sum')
        quotes_n = grp(quotes_dom, 'user_id', '__count')
        quotes_won = grp(quotes_dom + [('state', '=', 'sale')], 'user_id', '__count')
        quotes_lost = grp(quotes_dom + [('state', '=', 'cancel')], 'user_id', '__count')
        pipe_q = grp(open_dom, 'user_id', 'amount_untaxed:sum')
        Lead = self.env['crm.lead']
        pipe_l = {k.id or False: v for k, v in Lead._read_group(
            self._lead_domain(), ['user_id'], ['expected_revenue:sum'])}

        # new clients: first ever invoice in the month, credited to its salesperson
        first = {}
        for partner, d in Move._read_group(self._inv_domain(ctx, types=('out_invoice',)),
                                           ['commercial_partner_id'], ['invoice_date:min']):
            if d:
                first[partner.id] = d
        new_ids = [p for p, d in first.items() if start <= d < end]
        prev_new = sum(1 for d in first.values() if prev_start <= d < start)
        new_by_user = defaultdict(int)
        if new_ids:
            seen = set()
            for inv in Move.search(self._inv_domain(ctx, start, end, ('out_invoice',))
                                   + [('commercial_partner_id', 'in', new_ids)], order='invoice_date, id'):
                p = inv.commercial_partner_id.id
                if p not in seen:
                    seen.add(p)
                    new_by_user[inv.invoice_user_id.id or False] += 1

        # overdue receivables per salesperson (past due date, as of today)
        today = fields.Date.context_today(self)
        due_dom = self._inv_domain(ctx, types=('out_invoice',)) + [
            ('amount_residual', '>', 0), ('invoice_date_due', '<', _d(today))]
        overdue = {k.id or False: v for k, v in Move._read_group(
            due_dom, ['invoice_user_id'], ['amount_residual:sum'])}

        teams_of = {}
        for t in self.env['crm.team'].search([]):
            for m in t.member_ids:
                teams_of.setdefault(m.id, t.name)

        rows = []
        for u in users:
            uid = u.id
            target = targets[uid].amount_target if uid in targets else 0.0
            amount = sales.get(uid, 0.0)
            won, lost = quotes_won.get(uid, 0), quotes_lost.get(uid, 0)
            rows.append({
                'id': uid, 'name': u.name,
                'initials': ''.join(w[0] for w in (u.name or '?').split()[:2]).upper(),
                'team': teams_of.get(uid, ''),
                'sales': amount, 'prev': prev_sales.get(uid, 0.0),
                'target': target, 'achieved': self._pct(amount, target, 1),
                'orders': orders_n.get(uid, 0), 'orders_value': orders_v.get(uid, 0.0),
                'avg_order': (orders_v.get(uid, 0.0) / orders_n[uid]) if orders_n.get(uid) else 0.0,
                'new_clients': new_by_user.get(uid, 0),
                'quotes': quotes_n.get(uid, 0),
                'win_rate': self._pct(won, won + lost, 0) if (won + lost) else self._pct(won, quotes_n.get(uid, 0), 0),
                'pipeline': pipe_q.get(uid, 0.0) + pipe_l.get(uid, 0.0),
                'overdue': overdue.get(uid, 0.0),
                'drill': {'model': 'account.move', 'name': 'Invoices — %s' % u.name,
                          'domain': self._inv_domain(ctx, start, end) + [('invoice_user_id', '=', uid)]},
                'drill_orders': {'model': 'sale.order', 'name': 'Orders — %s' % u.name,
                                 'domain': confirmed_dom + [('user_id', '=', uid)]},
                'drill_overdue': {'model': 'account.move', 'name': 'Overdue — %s' % u.name,
                                  'domain': due_dom + [('invoice_user_id', '=', uid)]},
            })
        rows.sort(key=lambda r: (-r['sales'], r['name']))
        unassigned = sales.get(False, 0.0)

        total = sum(sales.values()) if not (team or user) else sum(r['sales'] for r in rows)
        prev_total = sum(prev_sales.values()) if not (team or user) else sum(r['prev'] for r in rows)
        target_total = sum(r['target'] for r in rows)

        n_orders = Sale.search_count(confirmed_dom)
        v_orders = sum(v for v in orders_v.values())
        n_quotes = Sale.search_count(quotes_dom)
        v_quotes = sum(Sale.search(quotes_dom).mapped('amount_untaxed'))
        n_open = Sale.search_count(open_dom)
        v_open = sum(pipe_q.values())
        q_won = sum(quotes_won.values())
        q_lost = sum(quotes_lost.values())

        return {
            'company': company.name, 'company_id': company.id,
            'tagline': company.fm_cc_tagline or '',
            'month': start.strftime('%Y-%m'), 'month_label': start.strftime('%B %Y'),
            'prev_month_label': prev_start.strftime('%B'),
            'generated': fields.Datetime.context_timestamp(self, fields.Datetime.now()).strftime('%d %b %Y, %H:%M'),
            'include_draft': ctx['include_draft'],
            'team': team, 'user': user or False, 'branch': branch,
            'team_options': [{'id': t.id, 'name': t.name} for t in team_opts],
            'user_options': [{'id': u.id, 'name': u.name} for u in self.env['res.users'].search(
                [('share', '=', False), ('company_ids', 'in', self.env.companies.ids)])],
            'branch_options': branch_opts,
            'people': len(rows), 'team_count': len(team_opts),
            'cover': {
                'total': total, 'target': target_total,
                'achieved': self._pct(total, target_total, 1),
                'gap': max(target_total - total, 0.0),
                'gap_share': self._pct(max(target_total - total, 0.0), target_total, 1),
                'delta': self._delta(total, prev_total),
                'orders': n_orders, 'orders_value': v_orders,
                'new_clients': len(new_ids), 'new_delta': self._delta(len(new_ids), prev_new),
                'win_rate': self._pct(q_won, q_won + q_lost, 1) if (q_won + q_lost) else self._pct(q_won, n_quotes, 1),
                'quotes': n_quotes, 'quotes_value': v_quotes,
                'open_quotes': n_open, 'open_value': v_open,
                'avg_order': v_orders / n_orders if n_orders else 0.0,
                'unassigned': unassigned if not (team or user) else 0.0,
                'drill_sales': {'model': 'account.move', 'name': 'Invoiced sales',
                                'domain': self._inv_domain(ctx, start, end)},
                'drill_orders': {'model': 'sale.order', 'name': 'Orders confirmed', 'domain': confirmed_dom},
                'drill_quotes': {'model': 'sale.order', 'name': 'Quotations created', 'domain': quotes_dom},
                'drill_open': {'model': 'sale.order', 'name': 'Open quotations', 'domain': open_dom},
                'drill_new': {'model': 'res.partner', 'name': 'New clients', 'domain': [('id', 'in', new_ids)]},
            },
            'months': self._months(ctx, target_total),
            'rows': rows,
            'max_bar': max([max(r['sales'], r['target']) for r in rows] + [1]),
            'funnel': self._funnel(quotes_dom),
            'pipeline': self._pipeline(),
            'teams': self._teams(ctx, sales, targets, confirmed_dom, team_opts),
            'customers': self._customers(ctx),
            'products': self._products(ctx),
            'collections': self._collections(ctx),
            'followups': self._followups(ctx, open_dom, due_dom),
        }

    # ------------------------------------------------------------------
    # sections
    # ------------------------------------------------------------------

    def _months(self, ctx, target_total):
        Sale = self.env['sale.order']
        first = ctx['start'] - relativedelta(months=11)
        out = []
        for i in range(12):
            s = first + relativedelta(months=i)
            e = s + relativedelta(months=1)
            so = self._so_domain()
            out.append({
                'key': s.strftime('%Y-%m'), 'label': s.strftime('%b'),
                'sales': sum(self._sales_by_user(ctx, s, e).values()),
                'target': target_total,
                'quotes': Sale.search_count(so + [('create_date', '>=', _dt(s)), ('create_date', '<', _dt(e))]),
                'orders': Sale.search_count(so + [('state', '=', 'sale'), ('date_order', '>=', _dt(s)),
                                                  ('date_order', '<', _dt(e))]),
            })
        return out

    def _funnel(self, quotes_dom):
        Sale = self.env['sale.order']
        labels = [('draft', 'Draft'), ('sent', 'Sent to client'), ('sale', 'Confirmed'), ('cancel', 'Cancelled')]
        got = {s: (n, v) for s, n, v in Sale._read_group(quotes_dom, ['state'], ['__count', 'amount_untaxed:sum'])}
        rows = [{'key': k, 'label': l, 'count': got.get(k, (0, 0))[0], 'value': got.get(k, (0, 0.0))[1] or 0.0,
                 'drill': {'model': 'sale.order', 'name': 'Quotations · %s' % l,
                           'domain': quotes_dom + [('state', '=', k)]}} for k, l in labels]
        return {'rows': rows, 'max': max([r['count'] for r in rows] + [1])}

    def _pipeline(self):
        Lead = self.env['crm.lead']
        dom = self._lead_domain()
        rows = []
        for stage, n, v in Lead._read_group(dom, ['stage_id'], ['__count', 'expected_revenue:sum']):
            rows.append({'id': stage.id, 'label': stage.name or 'No stage', 'seq': stage.sequence,
                         'count': n, 'value': v or 0.0,
                         'drill': {'model': 'crm.lead', 'name': 'Pipeline · %s' % (stage.name or ''),
                                   'domain': dom + [('stage_id', '=', stage.id)]}})
        rows.sort(key=lambda r: (r['seq'], r['label']))
        return {'rows': rows, 'total': sum(r['value'] for r in rows), 'count': sum(r['count'] for r in rows),
                'max': max([r['count'] for r in rows] + [1]),
                'drill': {'model': 'crm.lead', 'name': 'Open opportunities', 'domain': dom}}

    def _teams(self, ctx, sales, targets, confirmed_dom, team_opts):
        Sale = self.env['sale.order']
        rows = []
        for t in team_opts:
            members = t.member_ids
            s = sum(sales.get(m.id, 0.0) for m in members)
            tgt = sum(targets[m.id].amount_target for m in members if m.id in targets)
            rows.append({'id': t.id, 'name': t.name, 'members': len(members),
                         'leader': t.user_id.name or '',
                         'sales': s, 'target': tgt, 'achieved': self._pct(s, tgt, 1),
                         'orders': Sale.search_count(confirmed_dom + [('team_id', '=', t.id)]),
                         'drill': {'model': 'sale.order', 'name': 'Orders · %s' % t.name,
                                   'domain': confirmed_dom + [('team_id', '=', t.id)]}})
        rows.sort(key=lambda r: -r['sales'])
        return {'rows': rows, 'max': max([max(r['sales'], r['target']) for r in rows] + [1])}

    def _customers(self, ctx):
        Move = self.env['account.move']
        dom = self._inv_domain(ctx, ctx['start'], ctx['end'], ('out_invoice',))
        rows = Move._read_group(dom, ['commercial_partner_id'], ['amount_untaxed_signed:sum', '__count'])
        rows.sort(key=lambda r: -(r[1] or 0.0))
        total = sum(r[1] or 0.0 for r in rows)
        return {'rows': [{'id': p.id, 'name': p.name, 'value': v or 0.0, 'count': n,
                          'share': self._pct(v or 0.0, total, 1),
                          'drill': {'model': 'account.move', 'name': p.name,
                                    'domain': dom + [('commercial_partner_id', '=', p.id)]}}
                         for p, v, n in rows[:10]],
                'count': len(rows)}

    def _products(self, ctx):
        Line = self.env['account.move.line']
        dom = [('move_id', 'any', self._inv_domain(ctx, ctx['start'], ctx['end'])),
               ('display_type', '=', 'product'), ('fm_cc_service', 'not in', list(RECHARGED))]
        rows = Line._read_group(dom, ['product_id'], ['balance:sum', 'quantity:sum'])
        rows = [(p, -(b or 0.0), q or 0.0) for p, b, q in rows]
        rows.sort(key=lambda r: -r[1])
        total = sum(r[1] for r in rows)
        return {'rows': [{'id': p.id, 'name': p.display_name or 'No product', 'value': v, 'qty': q,
                          'share': self._pct(v, total, 1),
                          'drill': {'model': 'account.move.line', 'name': p.display_name or 'Lines',
                                    'domain': dom + [('product_id', '=', p.id)]}}
                         for p, v, q in rows[:10]],
                'max': max([r[1] for r in rows[:10]] + [1])}

    def _collections(self, ctx):
        Move = self.env['account.move']
        today = fields.Date.context_today(self)
        base = self._inv_domain(ctx, types=('out_invoice',)) + [('amount_residual', '>', 0)]

        def cut(days):
            return _d(today - timedelta(days=days))
        buckets = [
            ('notdue', 'Not due', [('invoice_date_due', '>=', _d(today))]),
            ('d30', '1–30 days', [('invoice_date_due', '<', _d(today)), ('invoice_date_due', '>=', cut(30))]),
            ('d60', '31–60 days', [('invoice_date_due', '<', cut(30)), ('invoice_date_due', '>=', cut(60))]),
            ('d90', '61–90 days', [('invoice_date_due', '<', cut(60)), ('invoice_date_due', '>=', cut(90))]),
            ('d90p', '90+ days', [('invoice_date_due', '<', cut(90))]),
        ]
        rows = []
        for key, label, extra in buckets:
            dom = base + extra
            amount, n = Move._read_group(dom, [], ['amount_residual:sum', '__count'])[0]
            rows.append({'key': key, 'label': label, 'amount': amount or 0.0, 'count': n,
                         'drill': {'model': 'account.move', 'name': 'Unpaid · %s' % label, 'domain': dom}})
        return {'rows': rows, 'total': sum(r['amount'] for r in rows)}

    def _followups(self, ctx, open_dom, due_dom):
        Sale = self.env['sale.order']
        Move = self.env['account.move']
        today = fields.Date.context_today(self)
        stale_dom = open_dom + [('state', '=', 'sent'), ('date_order', '<', _dt(today - timedelta(days=7)))]
        expiring_dom = open_dom + [('validity_date', '>=', _d(today)),
                                   ('validity_date', '<=', _d(today + timedelta(days=7)))]
        draft_dom = open_dom + [('state', '=', 'draft'), ('create_date', '<', _dt(today - timedelta(days=3)))]
        late_dom = due_dom + [('invoice_date_due', '<', _d(today - timedelta(days=60)))]
        Act = self.env['mail.activity']
        team, user = self._who()
        act_dom = [('res_model', 'in', ['crm.lead', 'sale.order']), ('date_deadline', '<', _d(today))]
        if user:
            act_dom.append(('user_id', '=', user))

        def item(key, icon, label, hint, model, dom, count, value=None):
            return {'key': key, 'icon': icon, 'label': label, 'hint': hint, 'count': count, 'value': value,
                    'drill': {'model': model, 'name': label, 'domain': dom}}
        items = [
            item('stale', '📨', 'Quotations sent over 7 days ago, no decision', 'Call the client and close it',
                 'sale.order', stale_dom, Sale.search_count(stale_dom),
                 sum(Sale.search(stale_dom).mapped('amount_untaxed'))),
            item('expiring', '⏳', 'Quotations expiring in the next 7 days', 'Renew or confirm before they lapse',
                 'sale.order', expiring_dom, Sale.search_count(expiring_dom),
                 sum(Sale.search(expiring_dom).mapped('amount_untaxed'))),
            item('draft', '📝', 'Draft quotations not sent for 3+ days', 'Send them or cancel them',
                 'sale.order', draft_dom, Sale.search_count(draft_dom),
                 sum(Sale.search(draft_dom).mapped('amount_untaxed'))),
            item('late', '💰', 'Invoices more than 60 days past due', 'Chase payment',
                 'account.move', late_dom, Move.search_count(late_dom),
                 Move._read_group(late_dom, [], ['amount_residual:sum'])[0][0] or 0.0),
            item('activities', '⏰', 'Overdue follow-up activities', 'Planned calls and meetings now late',
                 'mail.activity', act_dom, Act.search_count(act_dom)),
        ]
        return {'items': items, 'total': sum(i['count'] for i in items)}
