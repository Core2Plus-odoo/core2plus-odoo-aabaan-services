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

from odoo.addons.fm_command_centre.models.fm_command_centre import RECHARGED


def _d(value):
    return fields.Date.to_string(value)


def _dt(value):
    return fields.Datetime.to_string(datetime.combine(value, time.min))


class FmSalesDashboard(models.AbstractModel):
    _name = 'fm.sales.dashboard'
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

    def _lead_domain(self, open_only=True):
        team, user = self._who()
        dom = [('type', '=', 'opportunity'), ('active', '=', True),
               ('company_id', 'in', self.env.companies.ids + [False])]
        if team:
            dom.append(('team_id', '=', team))
        if user:
            dom.append(('user_id', '=', user))
        if 're_is_real_estate' in self.env['crm.team']._fields:
            dom.append(('team_id.re_is_real_estate', '=', False))
        if open_only:
            # open = not won, and not parked in a stage called "Lost" (this
            # database keeps lost deals in a Lost stage instead of archiving)
            dom += [('stage_id.is_won', '=', False), ('stage_id.name', 'not ilike', 'lost')]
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

    def _crm(self):
        """Sales are read from CRM won deals (the client's ask) unless the
        toolbar switches the basis to invoices."""
        return self.env.context.get('sd_basis', 'crm') == 'crm'

    def _won_domain(self, start, end):
        """Opportunities won between start and end, by their closing date."""
        return [d for d in self._lead_domain(open_only=False)] + [
            ('stage_id.is_won', '=', True),
            ('date_closed', '>=', _dt(start)), ('date_closed', '<', _dt(end))]

    def _lost_domain(self, start, end):
        base = [d for d in self._lead_domain(open_only=False) if d != ('active', '=', True)]
        return base + ['|', '&', '&', ('active', '=', False), ('probability', '=', 0),
                       '&', ('date_closed', '>=', _dt(start)), ('date_closed', '<', _dt(end)),
                       '&', '&', ('active', '=', True), ('stage_id.name', 'ilike', 'lost'),
                       '&', ('date_last_stage_update', '>=', _dt(start)),
                       ('date_last_stage_update', '<', _dt(end))]

    def _sales_by_user(self, ctx, start, end):
        if self._crm():
            out = defaultdict(float)
            for user, amount in self.env['crm.lead']._read_group(
                    self._won_domain(start, end), ['user_id'], ['expected_revenue:sum']):
                out[user.id or False] += amount or 0.0
            return out
        return self._invoiced_by_user(ctx, start, end)

    def _invoiced_by_user(self, ctx, start, end):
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
    def get_data(self, month=False, include_draft=True, team=False, user=False, branch=False, basis='crm',
                 people='tag'):
        self = self.sudo()  # sales managers read invoices, payments and activities they may not own
        cc = self.env['fm.command.centre']
        all_time = month == 'all'
        if all_time:
            # everything up to today, exactly as CRM shows it
            today = fields.Date.context_today(self)
            start, end, as_of = date(2000, 1, 1), today.replace(day=1) + relativedelta(months=1), today
        else:
            start, end, as_of = cc._month_bounds(month)
        prev_start = start - relativedelta(months=1)
        states = cc._states(bool(include_draft))
        team_opts = self.env['crm.team'].search(
            [('company_id', 'in', self.env.companies.ids + [False])]
            + ([('re_is_real_estate', '=', False)] if 're_is_real_estate' in self.env['crm.team']._fields else []))
        team = team if team in team_opts.ids else False
        branch_opts = [{'id': b['id'], 'name': b['name']} for b in cc._branches()]
        branch = branch if branch in [b['id'] for b in branch_opts] else False
        basis = basis if basis in ('crm', 'invoice') else 'crm'
        people = 'tag' if (basis == 'crm' and people != 'user') else 'user'
        me = self.with_context(sd_team=team, sd_user=user or False, fm_cc_branch=branch, sd_basis=basis,
                               sd_people=people)
        ctx = {'start': start, 'end': end, 'as_of': as_of, 'prev_start': prev_start, 'all_time': all_time,
               'states': states, 'include_draft': bool(include_draft)}
        return me._get_data(ctx, team_opts, branch_opts, team, user, branch)

    def _get_data(self, ctx, team_opts, branch_opts, team, user, branch):
        start, end, prev_start = ctx['start'], ctx['end'], ctx['prev_start']
        Sale = self.env['sale.order']
        Move = self.env['account.move']
        # the letterhead: the main (oldest) selected company — a new company
        # such as Aabaan Real Estate carries Odoo's "Your logo" placeholder
        company = self.env.companies.sorted('id')[:1] or self.env.company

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
        if self._crm():
            self._crm_rows(ctx, rows)
        if ctx.get('all_time'):
            # targets are monthly: they mean nothing against all-time sales
            for r in rows:
                r['target'], r['achieved'] = 0.0, None
        ctx['user_rows'] = sorted(rows, key=lambda r: (-r['sales'], r['name']))
        if self._crm() and self.env.context.get('sd_people') == 'tag':
            # the team names the salesperson in a CRM tag on each deal
            rows = self._tag_people(ctx)
        rows.sort(key=lambda r: (r['id'] == 0, -r['sales'], r['name']))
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

        if self._crm():
            Lead = self.env['crm.lead']
            won_dom = self._won_domain(start, end)
            won_n, won_v = Lead._read_group(won_dom, [], ['__count', 'expected_revenue:sum'])[0]
            lost_n = Lead.with_context(active_test=False).search_count(self._lost_domain(start, end))
            n_orders, v_orders = won_n, won_v or 0.0
            q_won, q_lost = won_n, lost_n
            new_ids, prev_new = self._crm_new_clients(start, end, prev_start)
        out = {
            'company': company.name, 'company_id': company.id,
            'basis': 'crm' if self._crm() else 'invoice',
            'people_mode': self.env.context.get('sd_people', 'user'),
            'tagline': company.fm_cc_tagline or '',
            'all_time': ctx.get('all_time', False),
            'month': 'all' if ctx.get('all_time') else start.strftime('%Y-%m'),
            'month_label': 'All time' if ctx.get('all_time') else start.strftime('%B %Y'),
            'prev_month_label': '' if ctx.get('all_time') else prev_start.strftime('%B'),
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
                'drill_sales': {'model': 'crm.lead', 'name': 'Won deals', 'domain': self._won_domain(start, end)}
                if self._crm() else {'model': 'account.move', 'name': 'Invoiced sales',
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
        if self._crm():
            c = out['cover']
            c['drill_orders'] = {'model': 'crm.lead', 'name': 'Won deals', 'domain': self._won_domain(start, end)}
            if not (q_won + q_lost):
                c['win_rate'] = None
        out['tag_rows'] = self._tag_rows(ctx)
        out.update(self._pages(ctx, out, rows, sales, prev_sales, targets, team_opts, users,
                               confirmed_dom, quotes_dom, open_dom, due_dom, first, new_ids))
        return out

    # ------------------------------------------------------------------
    # sections
    # ------------------------------------------------------------------

    def _months(self, ctx, target_total):
        Sale = self.env['sale.order']
        # All time has no month of its own: the 12 months run up to this one
        anchor = ctx['as_of'].replace(day=1) if ctx.get('all_time') else ctx['start']
        first = anchor - relativedelta(months=11)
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
        if self._crm():
            dom = self._won_domain(ctx['start'], ctx['end'])
            rows = self.env['crm.lead']._read_group(dom, ['partner_id'], ['expected_revenue:sum', '__count'])
            rows.sort(key=lambda r: -(r[1] or 0.0))
            total = sum(r[1] or 0.0 for r in rows)
            return {'rows': [{'id': p.id, 'name': p.name or 'No customer', 'value': v or 0.0, 'count': n,
                              'share': self._pct(v or 0.0, total, 1),
                              'drill': {'model': 'crm.lead', 'name': p.name or 'Won deals',
                                        'domain': dom + [('partner_id', '=', p.id)]}}
                             for p, v, n in rows[:10]],
                    'count': len(rows)}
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

    # ------------------------------------------------------------------
    # page by page, after the client's nine-page reference
    # ------------------------------------------------------------------

    def _pages(self, ctx, out, rows, sales, prev_sales, targets, team_opts, users,
               confirmed_dom, quotes_dom, open_dom, due_dom, first, new_ids):
        start, end, as_of = ctx['start'], ctx['end'], ctx['as_of']
        today = fields.Date.context_today(self)
        if ctx.get('all_time'):
            # no month to pace against: the progress chart covers the current month
            start = as_of.replace(day=1)
            end = start + relativedelta(months=1)
        days = (end - start).days
        day_n = min(max((as_of - start).days + 1, 1), days)
        cover = out['cover']
        for r in rows:
            r['growth'] = self._delta(r['sales'], r['prev'])
            r['pace'] = r['target'] * day_n / days if r['target'] else 0.0
            r['pace_pct'] = 100.0 * day_n / days
            r['projected'] = r['sales'] / day_n * days if day_n else r['sales']
            left = days - day_n
            r['need_day'] = max(r['target'] - r['sales'], 0.0) / left if (left and r['target']) else 0.0
            r['on_pace'] = bool(r['target']) and r['sales'] >= r['pace']
        return {
            'day_n': day_n, 'days': days, 'days_left': days - day_n,
            'progress': self._progress(dict(ctx, start=start, end=end), cover['target'], day_n, days),
            'leaders': self._leaders(rows),
            'targets_page': self._targets_page(ctx, rows, out, day_n, days),
            'quotes_page': self._quotes_page(ctx, confirmed_dom, quotes_dom, open_dom, users),
            'pipe_page': self._pipe_page(ctx),
            'team_cards': self._team_cards(ctx, ctx.get('user_rows', rows), team_opts, sales, prev_sales, targets),
            'cust_page': self._cust_page(ctx, out, new_ids),
            'coll_page': self._coll_page(ctx, ctx.get('user_rows', rows), due_dom),
            'fu_page': self._fu_page(ctx, open_dom, users),
        }

    def _progress(self, ctx, target, day_n, days):
        """Cumulative invoiced sales day by day, against a straight target pace."""
        Move = self.env['account.move']
        start, end = ctx['start'], ctx['end']
        by_day = defaultdict(float)
        if self._crm():
            for lead in self.env['crm.lead'].search(self._won_domain(start, end)):
                by_day[fields.Datetime.context_timestamp(self, lead.date_closed).date()] += lead.expected_revenue
        else:
            dom = self._inv_domain(ctx, start, end)
            for d, amount in Move._read_group(dom, ['invoice_date:day'], ['amount_untaxed_signed:sum']):
                by_day[fields.Date.to_date(d)] += amount or 0.0
            for line in self.env['account.move.line'].search([
                    ('move_id', 'any', dom), ('display_type', '=', 'product'),
                    ('fm_cc_service', 'in', RECHARGED)]):
                by_day[line.move_id.invoice_date] -= -line.balance
        pts, run = [], 0.0
        for i in range(day_n):
            run += by_day.get(start + timedelta(days=i), 0.0)
            pts.append(run)
        return {'points': pts, 'days': days, 'target': target,
                'pace_today': target * day_n / days if target else 0.0}

    def _leaders(self, rows):
        def best(key, label, fmt):
            cand = [r for r in rows if r.get(key) not in (None, 0) and r.get('id') != 0]
            if not cand:
                return {'label': label, 'name': '—', 'value': ''}
            r = max(cand, key=lambda x: x[key])
            return {'label': label, 'name': r['name'], 'value': fmt(r[key]), 'id': r['id']}
        return [
            best('sales', 'top seller', lambda v: 'AED %.1fK' % (v / 1000.0)),
            best('orders', 'most orders', lambda v: '%d orders' % v),
            best('new_clients', 'most new clients', lambda v: '%d new' % v),
            best('win_rate', 'best win rate', lambda v: '%d%%' % v),
            best('growth', 'fastest growth', lambda v: '%+.1f%%' % v),
        ]

    def _targets_page(self, ctx, rows, out, day_n, days):
        cover = out['cover']
        target, total = cover['target'], cover['total']
        pace = target * day_n / days if target else 0.0
        left = days - day_n
        months = []
        for m in out['months']:
            months.append({'label': m['label'], 'pct': self._pct(m['sales'], target, 0) if target else None})
        teams = [{'name': t['name'], 'sales': t['sales'], 'target': t['target'], 'achieved': t['achieved']}
                 for t in out['teams']['rows']]
        return {
            'target': target, 'achieved_value': total, 'gap': max(target - total, 0.0),
            'projected': total / day_n * days if day_n else total,
            'projected_pct': self._pct(total / day_n * days, target, 0) if (day_n and target) else None,
            'need_day': max(target - total, 0.0) / left if (left and target) else 0.0,
            'now_day': total / day_n if day_n else 0.0,
            'pace': pace, 'behind': max(pace - total, 0.0), 'ahead': max(total - pace, 0.0),
            'pct': self._pct(total, target, 0),
            'on_pace': sum(1 for r in rows if r['on_pace']),
            'with_target': sum(1 for r in rows if r['target']),
            'months': months, 'teams': teams,
            'team_max': max([max(t['sales'], t['target']) for t in teams] + [1]),
        }

    def _quotes_page(self, ctx, confirmed_dom, quotes_dom, open_dom, users):
        Sale = self.env['sale.order']
        today = fields.Date.context_today(self)
        quotes = Sale.search(quotes_dom)
        confirmed = Sale.search(confirmed_dom)
        opened = Sale.search(open_dom)
        conf_days = [(o.date_order - o.create_date).total_seconds() / 86400.0
                     for o in confirmed if o.date_order and o.create_date and o.date_order >= o.create_date]
        expiring = opened.filtered(lambda o: o.validity_date and today <= o.validity_date <= today + timedelta(days=7))
        expired = opened.filtered(lambda o: o.validity_date and o.validity_date < today)
        silent = opened.filtered(lambda o: not o.activity_ids)

        def drill(name, recs):
            return {'model': 'sale.order', 'name': name, 'domain': [('id', 'in', recs.ids)]}
        ages = [('a7', '0–7 days', 0, 7), ('a14', '8–14 days', 8, 14),
                ('a30', '15–30 days', 15, 30), ('a99', '30+ days', 31, 100000)]
        age_rows = []
        for key, label, lo, hi in ages:
            recs = opened.filtered(lambda o: lo <= (today - o.create_date.date()).days <= hi)
            age_rows.append({'key': key, 'label': label, 'count': len(recs),
                             'value': sum(recs.mapped('amount_untaxed')), 'drill': drill('Open quotes · ' + label, recs)})
        by_user = []
        for u in users:
            mine = quotes.filtered(lambda o: o.user_id == u)
            if not mine and not opened.filtered(lambda o: o.user_id == u):
                continue
            won = len(mine.filtered(lambda o: o.state == 'sale'))
            lost = len(mine.filtered(lambda o: o.state == 'cancel'))
            by_user.append({
                'id': u.id, 'name': u.name,
                'initials': ''.join(w[0] for w in (u.name or '?').split()[:2]).upper(),
                'created': len(mine), 'draft': len(mine.filtered(lambda o: o.state == 'draft')),
                'sent': len(mine.filtered(lambda o: o.state == 'sent')), 'won': won, 'lost': lost,
                'win_rate': self._pct(won, won + lost, 0),
                'quoted': sum(mine.mapped('amount_untaxed')),
                'open': sum(opened.filtered(lambda o: o.user_id == u).mapped('amount_untaxed')),
                'drill': drill('Quotations — %s' % u.name, mine)})
        by_user.sort(key=lambda r: -r['created'])
        biggest = [{'id': o.id, 'name': o.name, 'customer': o.partner_id.name or '', 'user': o.user_id.name or '',
                    'state': o.state, 'state_label': dict(o._fields['state']._description_selection(self.env)).get(o.state),
                    'age': (today - o.create_date.date()).days,
                    'valid': o.validity_date and fields.Date.to_string(o.validity_date) or '',
                    'expired': bool(o.validity_date and o.validity_date < today),
                    'value': o.amount_untaxed,
                    'drill': {'model': 'sale.order', 'name': o.name, 'domain': [('id', '=', o.id)]}}
                   for o in opened.sorted(lambda o: -o.amount_untaxed)[:6]]
        n = len(quotes)
        return {
            'created': n, 'value': sum(quotes.mapped('amount_untaxed')),
            'avg': sum(quotes.mapped('amount_untaxed')) / n if n else 0.0,
            'confirm_days': round(sum(conf_days) / len(conf_days), 1) if conf_days else None,
            'open_value': sum(opened.mapped('amount_untaxed')), 'open_count': len(opened),
            'alerts': [
                {'count': len(expiring), 'label': 'quotes expire in the next 7 days', 'tone': 'navy',
                 'drill': drill('Expiring in 7 days', expiring)},
                {'count': len(expired), 'label': 'open quotes already past validity', 'tone': 'orange',
                 'drill': drill('Past validity', expired)},
                {'count': len(silent), 'label': 'open quotes with no follow-up activity', 'tone': 'navy',
                 'drill': drill('No follow-up planned', silent)},
            ],
            'ages': age_rows, 'age_max': max([r['value'] for r in age_rows] + [1]),
            'by_user': by_user, 'biggest': biggest,
        }

    def _pipe_page(self, ctx):
        Lead = self.env['crm.lead'].with_context(active_test=False)
        start, end = ctx['start'], ctx['end']
        today = fields.Date.context_today(self)
        dom = self._lead_domain()
        opened = Lead.search(dom)
        base = [d for d in self._lead_domain(open_only=False) if d != ('active', '=', True)]
        in_month = [('date_closed', '>=', _dt(start)), ('date_closed', '<', _dt(end))]
        moved = [('date_last_stage_update', '>=', _dt(start)), ('date_last_stage_update', '<', _dt(end))]
        won = Lead.search(base + [('active', '=', True), ('stage_id.is_won', '=', True),
                                  '|', in_month[0], moved[0]]).filtered(
            lambda l: (l.date_closed or l.date_last_stage_update)
            and start <= (l.date_closed or l.date_last_stage_update).date() < end)
        lost = Lead.search(base + in_month + [('active', '=', False), ('probability', '=', 0)]) | Lead.search(
            base + moved + [('active', '=', True), ('stage_id.name', 'ilike', 'lost')])
        new_leads = Lead.search_count([d for d in base if d[0] != 'type'] + [
            ('create_date', '>=', _dt(start)), ('create_date', '<', _dt(end))])
        late = opened.filtered(lambda l: l.date_deadline and l.date_deadline < today)

        def drill(name, recs):
            return {'model': 'crm.lead', 'name': name, 'domain': [('id', 'in', recs.ids)],
                    'context': {'active_test': False}}
        stages = []
        for st in opened.stage_id.sorted(lambda s: (s.sequence, s.id)):
            mine = opened.filtered(lambda l: l.stage_id == st)
            stages.append({'id': st.id, 'label': st.name, 'count': len(mine),
                           'value': sum(mine.mapped('expected_revenue')),
                           'weighted': sum(l.expected_revenue * l.probability / 100.0 for l in mine),
                           'drill': drill('Pipeline · %s' % st.name, mine)})
        reasons = defaultdict(lambda: self.env['crm.lead'])
        for l in lost:
            reasons[l.lost_reason_id.name or 'No reason given'] |= l
        by_user = defaultdict(lambda: self.env['crm.lead'])
        for l in opened:
            by_user[l.user_id] |= l
        users = sorted(by_user.items(), key=lambda kv: -sum(kv[1].mapped('expected_revenue')))
        return {
            'value': sum(opened.mapped('expected_revenue')), 'count': len(opened),
            'weighted': sum(l.expected_revenue * l.probability / 100.0 for l in opened),
            'won_value': sum(won.mapped('expected_revenue')), 'won': len(won), 'lost': len(lost),
            'win_pct': self._pct(len(won), len(won) + len(lost), 0), 'new_leads': new_leads,
            'late': len(late), 'drill_late': drill('Past expected closing', late),
            'drill_won': drill('Won this month', won), 'drill_lost': drill('Lost this month', lost),
            'stages': stages, 'stage_max': max([s['value'] for s in stages] + [1]),
            'reasons': [{'label': k, 'count': len(v), 'value': sum(v.mapped('expected_revenue')),
                         'drill': drill('Lost · %s' % k, v)}
                        for k, v in sorted(reasons.items(), key=lambda kv: -len(kv[1]))],
            'lost_value': sum(lost.mapped('expected_revenue')),
            'reason_max': max([len(v) for v in reasons.values()] + [1]),
            'by_user': [{'name': u.name or 'Unassigned', 'value': sum(v.mapped('expected_revenue')),
                         'count': len(v), 'drill': drill('Pipeline — %s' % (u.name or 'Unassigned'), v)}
                        for u, v in users],
            'user_max': max([sum(v.mapped('expected_revenue')) for v in by_user.values()] + [1]),
            'biggest': [{'name': l.name, 'customer': l.partner_id.name or l.partner_name or '',
                         'user': l.user_id.name or '', 'stage': l.stage_id.name or '',
                         'probability': round(l.probability), 'close': l.date_deadline and
                         fields.Date.to_string(l.date_deadline) or '',
                         'late': bool(l.date_deadline and l.date_deadline < today),
                         'value': l.expected_revenue,
                         'drill': {'model': 'crm.lead', 'name': l.name, 'domain': [('id', '=', l.id)]}}
                        for l in opened.sorted(lambda l: -l.expected_revenue)[:6]],
        }

    def _team_cards(self, ctx, rows, team_opts, sales, prev_sales, targets):
        by_id = {r['id']: r for r in rows}
        in_team = set()
        cards = []
        for t in team_opts:
            members = t.member_ids
            in_team |= set(members.ids)
            mrows = [by_id[m.id] for m in members if m.id in by_id]
            s = sum(sales.get(m.id, 0.0) for m in members)
            p = sum(prev_sales.get(m.id, 0.0) for m in members)
            tgt = sum(targets[m.id].amount_target for m in members if m.id in targets)
            orders = sum(r['orders'] for r in mrows)
            ov = sum(r['orders_value'] for r in mrows)
            cards.append({
                'id': t.id, 'name': t.name, 'leader': t.user_id.name or '', 'members': len(members),
                'sales': s, 'delta': self._delta(s, p), 'target': tgt, 'achieved': self._pct(s, tgt, 1),
                'orders': orders, 'avg_order': ov / orders if orders else 0.0,
                'new_clients': sum(r['new_clients'] for r in mrows),
                'win_rate': round(sum(r['win_rate'] for r in mrows if r['win_rate'] is not None)
                                  / len([r for r in mrows if r['win_rate'] is not None]))
                if [r for r in mrows if r['win_rate'] is not None] else None,
                'pipeline': sum(r['pipeline'] for r in mrows), 'overdue': sum(r['overdue'] for r in mrows),
                'people': [{'name': r['name'], 'initials': r['initials'], 'sales': r['sales'],
                            'achieved': r['achieved']} for r in sorted(mrows, key=lambda r: -r['sales'])],
                'drill': {'model': 'crm.lead', 'name': 'Won deals · %s' % t.name,
                          'domain': self._won_domain(ctx['start'], ctx['end'])
                          + [('user_id', 'in', members.ids)]} if self._crm() else
                {'model': 'account.move', 'name': 'Invoices · %s' % t.name,
                 'domain': self._inv_domain(ctx, ctx['start'], ctx['end'])
                 + [('invoice_user_id', 'in', members.ids)]},
            })
        cards.sort(key=lambda c: -c['sales'])
        no_team = sum(v for k, v in sales.items() if k not in in_team)
        return {'cards': cards, 'count': len(cards), 'total': sum(c['sales'] for c in cards) + no_team,
                'leading': cards[0]['name'] if cards and cards[0]['sales'] else '—', 'no_team': no_team,
                'max': max([max(c['sales'], c['target']) for c in cards] + [1])}

    def _cust_page(self, ctx, out, new_ids):
        Line = self.env['account.move.line']
        rows = out['customers']['rows']
        new = set(new_ids)
        for r in rows:
            r['new'] = r['id'] in new
        n = out['customers']['count']
        total = out['cover']['total']
        top10 = sum(r['value'] for r in rows[:10])
        dom = [('move_id', 'any', self._inv_domain(ctx, ctx['start'], ctx['end'])),
               ('display_type', '=', 'product'), ('fm_cc_service', 'not in', list(RECHARGED))]
        cats = defaultdict(float)
        for prod, bal in Line._read_group(dom, ['product_id'], ['balance:sum']):
            cats[prod.categ_id.name or 'No category'] -= bal or 0.0
        for p in out['products']['rows']:
            p['category'] = (self.env['product.product'].browse(p['id']).categ_id.name or '') if p['id'] else ''
        ctotal = sum(v for v in cats.values() if v > 0)
        cat_rows = [{'label': k, 'value': v, 'share': self._pct(v, ctotal, 0)}
                    for k, v in sorted(cats.items(), key=lambda kv: -kv[1]) if v > 0][:6]
        n_new = len([p for p in new_ids])
        return {'invoiced': n, 'new': n_new, 'returning': max(n - n_new, 0),
                'avg': total / n if n else 0.0, 'top10_share': self._pct(top10, total, 0),
                'categories': cat_rows, 'cat_total': ctotal}

    def _coll_page(self, ctx, rows, due_dom):
        Move = self.env['account.move']
        today = fields.Date.context_today(self)
        start, end = ctx['start'], ctx['end']
        open_dom = self._inv_domain(ctx, types=('out_invoice',)) + [('amount_residual', '>', 0)]
        total = Move._read_group(open_dom, [], ['amount_residual:sum'])[0][0] or 0.0
        over_amt, over_n = Move._read_group(due_dom, [], ['amount_residual:sum', '__count'])[0]
        over_amt = over_amt or 0.0
        Pay = self.env['account.payment']
        pdom = [('payment_type', '=', 'inbound'), ('partner_type', '=', 'customer'),
                ('state', 'not in', ('draft', 'canceled', 'rejected')),
                ('date', '>=', _d(start)), ('date', '<', _d(end)),
                ('company_id', 'in', self.env.companies.ids)]
        collected = sum(Pay.search(pdom).mapped('amount_company_currency_signed'))
        s90 = sum(self._invoiced_by_user(ctx, today - timedelta(days=90), today + timedelta(days=1)).values())
        dso = round(total / s90 * 90) if s90 > 0 else None
        recv = {k.id or False: v for k, v in Move._read_group(open_dom, ['invoice_user_id'], ['amount_residual:sum'])}
        cnt = {k.id or False: v for k, v in Move._read_group(due_dom, ['invoice_user_id'], ['__count'])}
        by_user = [{'name': r['name'], 'initials': r['initials'], 'receivable': recv.get(r['id'], 0.0),
                    'overdue': r['overdue'], 'count': cnt.get(r['id'], 0),
                    'pct': self._pct(r['overdue'], recv.get(r['id'], 0.0), 0), 'drill': r['drill_overdue']}
                   for r in rows if recv.get(r['id'])]
        by_user.sort(key=lambda r: -r['overdue'])
        owing = []
        for p, amt, oldest in sorted(Move._read_group(due_dom, ['commercial_partner_id'],
                                                      ['amount_residual:sum', 'invoice_date_due:min']),
                                     key=lambda r: -(r[1] or 0.0))[:6]:
            owing.append({'name': p.name, 'value': amt or 0.0, 'days': (today - oldest).days if oldest else 0,
                          'drill': {'model': 'account.move', 'name': 'Overdue · %s' % p.name,
                                    'domain': due_dom + [('commercial_partner_id', '=', p.id)]}})
        oldest = [{'name': m.name, 'customer': m.partner_id.name or '', 'user': m.invoice_user_id.name or '',
                   'due': fields.Date.to_string(m.invoice_date_due), 'days': (today - m.invoice_date_due).days,
                   'value': m.amount_residual,
                   'drill': {'model': 'account.move', 'name': m.name, 'domain': [('id', '=', m.id)]}}
                  for m in Move.search(due_dom, order='invoice_date_due asc, id', limit=6)]
        return {'total': total, 'overdue': over_amt, 'overdue_n': over_n,
                'overdue_pct': self._pct(over_amt, total, 0), 'collected': collected, 'dso': dso,
                'drill_collected': {'model': 'account.payment', 'name': 'Collected this month', 'domain': pdom},
                'drill_overdue': {'model': 'account.move', 'name': 'Overdue invoices', 'domain': due_dom},
                'by_user': by_user, 'owing': owing, 'owing_max': max([o['value'] for o in owing] + [1]),
                'oldest': oldest}

    def _fu_page(self, ctx, open_dom, users):
        Act = self.env['mail.activity']
        Sale = self.env['sale.order']
        today = fields.Date.context_today(self)
        models_ = ['crm.lead', 'sale.order', 'res.partner', 'account.move']
        team, user = self._who()
        dom = [('res_model', 'in', models_)]
        if user:
            dom.append(('user_id', '=', user))
        elif team:
            dom.append(('user_id', 'in', self.env['crm.team'].browse(team).member_ids.ids))
        acts = Act.search(dom)

        def when(a):
            d = (a.date_deadline - today).days
            return 'overdue' if d < 0 else 'today' if d == 0 else 'week' if d <= 7 else 'later'
        buckets = defaultdict(lambda: self.env['mail.activity'])
        for a in acts:
            buckets[when(a)] |= a

        def drill(name, recs):
            return {'model': 'mail.activity', 'name': name, 'domain': [('id', 'in', recs.ids)]}
        silent = Sale.search(open_dom + [('state', '=', 'sent')]).filtered(lambda o: not o.activity_ids)
        per_user = defaultdict(lambda: defaultdict(int))
        for a in acts:
            per_user[a.user_id][when(a)] += 1
        u_rows = [{'name': u.name or 'Unassigned',
                   'initials': ''.join(w[0] for w in (u.name or '?').split()[:2]).upper(),
                   'overdue': c['overdue'], 'today': c['today'], 'week': c['week'], 'later': c['later'],
                   'total': sum(c.values()),
                   'drill': drill('Activities — %s' % (u.name or 'Unassigned'), acts.filtered(lambda a: a.user_id == u))}
                  for u, c in per_user.items()]
        u_rows.sort(key=lambda r: (-r['overdue'], -r['total']))
        types = defaultdict(int)
        for a in acts:
            types[a.activity_type_id.name or 'Other'] += 1
        rlabel = {'sale.order': 'Quotations / Orders', 'crm.lead': 'Opportunities',
                  'res.partner': 'Customers', 'account.move': 'Invoices'}
        rtypes = defaultdict(int)
        for a in acts:
            rtypes[rlabel.get(a.res_model, a.res_model)] += 1

        def line(a):
            return {'record': a.res_name or '', 'what': a.summary or a.activity_type_id.name or '',
                    'type': a.activity_type_id.name or '', 'user': a.user_id.name or '',
                    'due': fields.Date.to_string(a.date_deadline), 'late': (today - a.date_deadline).days,
                    'drill': {'model': a.res_model, 'name': a.res_name or '', 'domain': [('id', '=', a.res_id)]}}
        return {
            'overdue': len(buckets['overdue']), 'today': len(buckets['today']), 'week': len(buckets['week']),
            'later': len(buckets['later']), 'silent': len(silent),
            'drill_overdue': drill('Overdue activities', buckets['overdue']),
            'drill_today': drill('Due today', buckets['today']),
            'drill_week': drill('Next 7 days', buckets['week']),
            'drill_later': drill('Planned later', buckets['later']),
            'drill_silent': {'model': 'sale.order', 'name': 'Sent quotes with no follow-up',
                             'domain': [('id', 'in', silent.ids)]},
            'by_user': u_rows,
            'types': [{'label': k, 'count': v} for k, v in sorted(types.items(), key=lambda kv: -kv[1])],
            'type_max': max(list(types.values()) + [1]),
            'records': [{'label': k, 'count': v} for k, v in sorted(rtypes.items(), key=lambda kv: -kv[1])],
            'record_max': max(list(rtypes.values()) + [1]),
            'most_overdue': [line(a) for a in buckets['overdue'].sorted('date_deadline')[:6]],
            'due_today': [line(a) for a in buckets['today'][:6]],
        }

    # ------------------------------------------------------------------
    # CRM basis: what the client reads in CRM is what the dashboard shows
    # ------------------------------------------------------------------

    def _crm_rows(self, ctx, rows):
        """Orders, value, win rate and drill per salesperson from won deals."""
        Lead = self.env['crm.lead']
        start, end = ctx['start'], ctx['end']
        won_dom = self._won_domain(start, end)
        won = {u.id or False: (n, v or 0.0) for u, n, v in
               Lead._read_group(won_dom, ['user_id'], ['__count', 'expected_revenue:sum'])}
        lost = {u.id or False: n for u, n in Lead.with_context(active_test=False)._read_group(
            self._lost_domain(start, end), ['user_id'], ['__count'])}
        new_ids = set(self._crm_new_clients(start, end, ctx['prev_start'])[0])
        new_by_user, seen = defaultdict(int), set()
        for lead in Lead.search(won_dom + [('partner_id', '!=', False)], order='date_closed, id'):
            p = lead.partner_id.commercial_partner_id.id
            if p in new_ids and p not in seen:
                seen.add(p)
                new_by_user[lead.user_id.id or False] += 1
        for r in rows:
            n, v = won.get(r['id'], (0, 0.0))
            l = lost.get(r['id'], 0)
            r.update({
                'orders': n, 'orders_value': v, 'avg_order': v / n if n else 0.0,
                'new_clients': new_by_user.get(r['id'], 0),
                'win_rate': self._pct(n, n + l, 0) if (n + l) else None,
                'drill': {'model': 'crm.lead', 'name': 'Won deals — %s' % r['name'],
                          'domain': won_dom + [('user_id', '=', r['id'])]},
                'drill_orders': {'model': 'crm.lead', 'name': 'Won deals — %s' % r['name'],
                                 'domain': won_dom + [('user_id', '=', r['id'])]},
            })

    def _crm_new_clients(self, start, end, prev_start):
        """Customers whose first ever won deal closed in the month."""
        first = {}
        for partner, d in self.env['crm.lead']._read_group(
                self._lead_domain(open_only=False) + [('stage_id.is_won', '=', True),
                                                      ('partner_id', '!=', False)],
                ['partner_id'], ['date_closed:min']):
            if d:
                first[partner.commercial_partner_id.id] = min(first.get(partner.commercial_partner_id.id, d), d)
        new_ids = [p for p, d in first.items() if start <= d.date() < end]
        prev_new = sum(1 for d in first.values() if prev_start <= d.date() < start)
        return new_ids, prev_new

    def _tag_rows(self, ctx):
        """Won deals by CRM tag. The team puts the salesperson's name on each
        deal as a tag (the deals themselves are on Administrator), so this is
        the client's "top performers". A deal with two tags counts for both."""
        Lead = self.env['crm.lead']
        dom = self._won_domain(ctx['start'], ctx['end'])
        rows = defaultdict(lambda: {'count': 0, 'value': 0.0, 'ids': []})
        names = {}
        for lead in Lead.search(dom):
            tags = lead.tag_ids or [False]
            for tag in tags:
                key = tag.id if tag else 0
                names[key] = tag.name if tag else 'No tag'
                rows[key]['count'] += 1
                rows[key]['value'] += lead.expected_revenue
                rows[key]['ids'].append(lead.id)
        out = []
        for key, r in rows.items():
            name = names[key]
            out.append({'id': key, 'name': name, 'count': r['count'], 'value': r['value'],
                        'initials': ''.join(w[0] for w in name.split()[:2]).upper(),
                        'drill': {'model': 'crm.lead', 'name': 'Won · %s' % name,
                                  'domain': [('id', 'in', r['ids'])]}})
        out.sort(key=lambda r: (r['id'] == 0, -r['value'], -r['count']))
        return out

    def _tag_people(self, ctx):
        """Leaderboard rows by CRM tag, in the same shape as the salesperson
        rows. The deals sit on Administrator; the person is the tag. A deal
        with two tags counts for both; deals with no tag show as "No tag"."""
        Lead = self.env['crm.lead']
        start, end = ctx['start'], ctx['end']
        won_dom = self._won_domain(start, end)
        prev = self._won_domain(ctx['prev_start'], start) if not ctx.get('all_time') else None
        lost_dom = self._lost_domain(start, end)
        open_dom = self._lead_domain()

        def by_tag(recs, value=True):
            out = defaultdict(lambda: [0, 0.0, []])
            for l in recs:
                for t in (l.tag_ids or [False]):
                    k = t.id if t else 0
                    out[k][0] += 1
                    out[k][1] += l.expected_revenue if value else 0.0
                    out[k][2].append(l.id)
            return out
        won = by_tag(Lead.search(won_dom))
        prev_won = by_tag(Lead.search(prev)) if prev else {}
        lost = by_tag(Lead.with_context(active_test=False).search(lost_dom), value=False)
        opened = by_tag(Lead.search(open_dom))
        new_ids = set(self._crm_new_clients(start, end, ctx['prev_start'])[0])
        new_by = defaultdict(set)
        for l in Lead.search(won_dom + [('partner_id', '!=', False)]):
            p = l.partner_id.commercial_partner_id.id
            if p in new_ids:
                for t in (l.tag_ids or [False]):
                    new_by[t.id if t else 0].add(p)
        keys = set(won) | set(opened) | set(lost)
        names = {t.id: t.name for t in self.env['crm.tag'].browse([k for k in keys if k])}
        rows = []
        for k in keys:
            name = names.get(k, 'No tag')
            n, v, ids = won.get(k, [0, 0.0, []])
            l = lost.get(k, [0, 0.0, []])[0]
            drill = {'model': 'crm.lead', 'name': 'Won · %s' % name, 'domain': [('id', 'in', ids)]}
            rows.append({
                'id': k, 'name': name, 'team': 'CRM tag' if k else '',
                'initials': ''.join(w[0] for w in name.split()[:2]).upper(),
                'sales': v, 'prev': prev_won.get(k, [0, 0.0])[1] if prev_won else 0.0,
                'target': 0.0, 'achieved': None,
                'orders': n, 'orders_value': v, 'avg_order': v / n if n else 0.0,
                'new_clients': len(new_by.get(k, ())), 'quotes': 0,
                'win_rate': self._pct(n, n + l, 0) if (n + l) else None,
                'pipeline': opened.get(k, [0, 0.0])[1], 'overdue': 0.0,
                'drill': drill, 'drill_orders': drill,
                'drill_overdue': {'model': 'crm.lead', 'name': 'Open · %s' % name,
                                  'domain': [('id', 'in', opened.get(k, [0, 0.0, []])[2])]},
            })
        return rows
