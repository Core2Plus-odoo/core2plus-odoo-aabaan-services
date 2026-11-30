# -*- coding: utf-8 -*-
"""Data provider for the Customer Care Dashboard ("Customer Care at a glance").

A sibling of the CEO and Sales Team dashboards, laid out after the client's
reference. It reads the native **Helpdesk** app: a customer request is a
``helpdesk.ticket``; "fixed" is a ticket closed in a folded stage that is not
a cancellation; happiness is the Helpdesk rating the customer gave.

Read as superuser after the access check on the menu (Helpdesk users), so
an agent sees the whole team's figures and the AMC renewals behind them.

Branch of a ticket (tickets have no branch field): the branch of its sales
order, else of its Field Service visit, else of the customer's contract or
invoices (the CEO Dashboard's own rule), else the emirate in the customer's
address, else the emirate in the helpdesk company's name.
"""
from collections import defaultdict
from datetime import datetime, time, timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models

from odoo.addons.fm_command_centre.models.classification import _branch_by_emirate, guess_emirate

GOAL_ON_TIME = 90.0
GOAL_FIRST_FIX = 97.0
REPEAT_DAYS = 30


def _dt(value):
    return fields.Datetime.to_string(datetime.combine(value, time.min))


class FmCareDashboard(models.AbstractModel):
    _name = 'fm.care.dashboard'
    _description = 'Customer Care Dashboard data provider'

    @api.model
    def _pct(self, part, whole, digits=0):
        return round(100.0 * part / whole, digits) if whole else None

    @api.model
    def _delta(self, cur, prev):
        return round(100.0 * (cur - prev) / abs(prev), 1) if prev else None

    # ------------------------------------------------------------------
    # entry point
    # ------------------------------------------------------------------

    @api.model
    def get_data(self, month=False, team=False, branch=False):
        self = self.sudo()
        cc = self.env['fm.command.centre']
        start, end, as_of = cc._month_bounds(month)
        company = next((c for c in self.env.companies if c.logo), self.env.company)
        branch_opts = [{'id': b['id'], 'name': b['name']} for b in cc._branches()]
        branch = branch if branch in [b['id'] for b in branch_opts] else False
        base = {
            'company': company.name, 'company_id': company.id,
            'tagline': company.fm_cc_tagline or '',
            'month': start.strftime('%Y-%m'), 'month_label': start.strftime('%B %Y'),
            'month_short': start.strftime('%b %Y'),
            'prev_month_label': (start - relativedelta(months=1)).strftime('%B'),
            'generated': fields.Datetime.context_timestamp(
                self, fields.Datetime.now()).strftime('%d %b %Y, %H:%M'),
            'time': fields.Datetime.context_timestamp(self, fields.Datetime.now()).strftime('%H:%M'),
            'branch': branch, 'branch_options': branch_opts,
            'branch_label': next((b['name'] for b in branch_opts if b['id'] == branch), 'all branches'),
            'team': False, 'team_options': [],
        }
        if 'helpdesk.ticket' not in self.env:
            return dict(base, available=False)
        teams = self.env['helpdesk.team'].search([('company_id', 'in', self.env.companies.ids)])
        team = team if team in teams.ids else False
        base.update(team=team, team_options=[
            {'id': t.id, 'name': '%s · %s' % (t.name, (t.company_id.name or '').split(' — ')[-1])}
            for t in teams])
        return dict(base, available=True,
                    **self._get_data(start, end, teams.browse(team) if team else teams, branch))

    # ------------------------------------------------------------------
    # tickets and their branch
    # ------------------------------------------------------------------

    def _ticket_branches(self, tickets):
        by_emirate = _branch_by_emirate(self.env)
        out = {}
        pending = self.env['helpdesk.ticket']
        for t in tickets:
            b = False
            if 'sale_order_id' in t._fields and 'fm_cc_branch_id' in self.env['sale.order']._fields:
                b = t.sale_order_id.fm_cc_branch_id.id
            if not b and 'fsm_task_ids' in t._fields:
                b = t.fsm_task_ids[:1].fm_cc_branch_id.id
            out[t.id] = b
            if not b:
                pending |= t
        if pending:
            partners = pending.partner_id.commercial_partner_id
            by_partner = self.env['account.move']._fm_cc_partner_branches(partners, by_emirate) \
                if partners else {}
            for t in pending:
                p = t.partner_id
                b = by_partner.get(p.commercial_partner_id.id)
                if not b:
                    b = by_emirate.get(guess_emirate(p.city, p.state_id.name, p.street2))
                if not b:
                    b = by_emirate.get(guess_emirate(t.company_id.name))
                out[t.id] = b or False
        return out

    def _get_data(self, start, end, teams, branch):
        Ticket = self.env['helpdesk.ticket'].with_context(active_test=False)
        now = fields.Datetime.now()
        today = fields.Date.context_today(self)
        year_start = start - relativedelta(months=11)
        tickets = Ticket.search([
            ('team_id', 'in', teams.ids), ('active', '=', True),
            '|', ('create_date', '>=', _dt(year_start)), ('stage_id.fold', '=', False)])
        tb = self._ticket_branches(tickets)
        if branch:
            tickets = tickets.filtered(lambda t: tb.get(t.id) == branch)

        def cancelled(t):
            return t.stage_id.fold and 'cancel' in (t.stage_id.name or '').lower()

        def fixed(t):
            return bool(t.stage_id.fold and not cancelled(t) and t.close_date)

        def is_open(t):
            return not t.stage_id.fold

        def open_at(t, moment):
            """Waiting for us at ``moment``: created before it, not closed by it."""
            if cancelled(t):
                return False
            closed = t.close_date if t.stage_id.fold else False
            return t.create_date < moment and (not closed or closed >= moment)

        s_dt, e_dt = datetime.combine(start, time.min), datetime.combine(end, time.min)
        moment = min(e_dt, now)
        prev_s = datetime.combine(start - relativedelta(months=1), time.min)

        asked = tickets.filtered(lambda t: s_dt <= t.create_date < e_dt)
        asked_prev = tickets.filtered(lambda t: prev_s <= t.create_date < s_dt)
        done = tickets.filtered(lambda t: fixed(t) and s_dt <= t.close_date < e_dt)
        waiting = tickets.filtered(lambda t: open_at(t, moment))
        waiting_start = tickets.filtered(lambda t: open_at(t, s_dt))
        open_now = tickets.filtered(is_open)

        def drill(name, recs):
            return {'model': 'helpdesk.ticket', 'name': name, 'domain': [('id', 'in', recs.ids)]}

        # ---- happiness (Helpdesk ratings given in the month) ---------
        ratings = self.env['rating.rating'].search([
            ('res_model', '=', 'helpdesk.ticket'), ('consumed', '=', True),
            ('res_id', 'in', tickets.ids),
            ('write_date', '>=', _dt(start)), ('write_date', '<', _dt(end))])
        happy = ratings.filtered(lambda r: r.rating >= 4)
        okay = ratings.filtered(lambda r: 2 < r.rating < 4)
        sad = ratings.filtered(lambda r: 0 < r.rating <= 2)
        happy_pct = self._pct(len(happy), len(happy) + len(okay) + len(sad))

        # ---- first-time fix: the customer did not come back within 30 days
        by_partner = defaultdict(list)
        for t in tickets:
            if t.partner_id:
                by_partner[t.partner_id.commercial_partner_id.id].append(t.create_date)
        repeats = self.env['helpdesk.ticket']
        for t in done:
            if not t.partner_id:
                continue
            limit = t.close_date + timedelta(days=REPEAT_DAYS)
            if any(t.close_date < c <= limit for c in by_partner[t.partner_id.commercial_partner_id.id]):
                repeats |= t
        repeat_customers = len(set(repeats.partner_id.commercial_partner_id.ids))
        first_fix = self._pct(len(done) - len(repeats), len(done))

        # ---- speed -----------------------------------------------------
        replied = asked.filtered(lambda t: t.first_response_hours)
        reply_h = sum(replied.mapped('first_response_hours')) / len(replied) if replied else None
        closed_h = done.filtered(lambda t: t.close_hours)
        fix_h = sum(closed_h.mapped('close_hours')) / len(closed_h) if closed_h else None
        with_sla = done.filtered(lambda t: t.sla_status_ids)
        on_time = with_sla.filtered(lambda t: not t.sla_reached_late)
        on_time_pct = self._pct(len(on_time), len(with_sla))

        # ---- today -----------------------------------------------------
        t0 = datetime.combine(today, time.min)
        new_today = tickets.filtered(lambda t: t.create_date >= t0)
        fixed_today = tickets.filtered(lambda t: fixed(t) and t.close_date >= t0)
        reply_today = new_today.filtered(lambda t: t.first_response_hours)
        reply_today_min = round(60 * sum(reply_today.mapped('first_response_hours')) / len(reply_today)) \
            if reply_today else None

        # ---- do this today ---------------------------------------------
        late = open_now.filtered(lambda t: t.sla_deadline and t.sla_deadline < now)
        unassigned = open_now.filtered(lambda t: not t.user_id)
        old = open_now.filtered(lambda t: t.create_date < now - timedelta(days=14))
        unhappy_tickets = self.env['helpdesk.ticket'].browse(sad.mapped('res_id')).exists()
        amc_risk, amc_value = self.env['helpdesk.ticket'], 0.0
        Sale = self.env['sale.order']
        if 'fm_end_date' in Sale._fields and 'is_fm_contract' in Sale._fields:
            renewing = Sale.search([
                ('is_fm_contract', '=', True), ('state', '=', 'sale'),
                ('fm_end_date', '>=', today), ('fm_end_date', '<=', today + timedelta(days=60)),
                ('partner_id.commercial_partner_id', 'in', open_now.partner_id.commercial_partner_id.ids)])
            risky = set(renewing.partner_id.commercial_partner_id.ids)
            amc_risk = open_now.filtered(lambda t: t.partner_id.commercial_partner_id.id in risky)
            amc_value = sum(renewing.mapped('amount_untaxed'))

        def todo(key, label, hint, recs, red, value=None):
            return {'key': key, 'label': label, 'hint': hint, 'count': len(recs), 'red': red,
                    'value': value, 'drill': drill(label, recs)}
        todos = [
            todo('late', 'Tickets are late', 'Promised response time has passed', late, True),
            todo('amc', 'AMC customers at risk',
                 'Waiting on us + contract renews in 60 days', amc_risk, True, amc_value),
            todo('unhappy', 'Unhappy customers to call back', 'Gave a 😞 rating this month',
                 unhappy_tickets, True),
            todo('unassigned', 'Tickets with nobody assigned', 'Give each one to an agent', unassigned, False),
            todo('old', 'Waiting over 2 weeks', 'Call the customer and close it', old, False),
        ]
        action_total = sum(i['count'] for i in todos)

        # ---- 12 months -------------------------------------------------
        months = []
        for i in range(12):
            ms = year_start + relativedelta(months=i)
            a, b = datetime.combine(ms, time.min), datetime.combine(ms + relativedelta(months=1), time.min)
            months.append({
                'label': ms.strftime('%b'),
                'asked': len(tickets.filtered(lambda t: a <= t.create_date < b)),
                'fixed': len(tickets.filtered(lambda t: fixed(t) and a <= t.close_date < b)),
            })

        # ---- where requests come from ----------------------------------
        src = defaultdict(lambda: self.env['helpdesk.ticket'])
        for t in asked:
            name = (t.medium_id.name or t.source_id.name or 'Not recorded')
            src[name] |= t
        sources = [{'label': k, 'count': len(v), 'share': self._pct(len(v), len(asked)),
                    'drill': drill('Requests · %s' % k, v)}
                   for k, v in sorted(src.items(), key=lambda kv: -len(kv[1]))]

        # ---- branches --------------------------------------------------
        names = {b['id']: b['name'] for b in self.env['fm.command.centre']._branches()}
        brows = []
        branch_ids = [b for b in names if not branch or b == branch]
        if any(not tb.get(t.id) for t in asked | done | open_now):
            branch_ids.append(False)
        for bid in branch_ids:
            mine = tickets.filtered(lambda t: tb.get(t.id) == bid)
            b_done = mine & done
            b_late = mine & late
            b_hours = b_done.filtered(lambda t: t.close_hours)
            avg = sum(b_hours.mapped('close_hours')) / len(b_hours) if b_hours else None
            if not (b_done or (mine & open_now) or (mine & asked)) and bid is False:
                continue
            ratio = len(b_late) / max(len(b_done), 1)
            status = ('ok', 'On track') if not b_late or ratio <= 0.05 else \
                (('watch', 'Watch') if ratio <= 0.1 else ('bad', 'Needs help'))
            brows.append({'id': bid or 0, 'name': names.get(bid, 'No branch'),
                          'fixed': len(b_done), 'late': len(b_late), 'open': len(mine & open_now),
                          'hours': avg, 'status': status[0], 'status_label': status[1],
                          'drill': drill('Tickets · %s' % names.get(bid, 'No branch'), mine & (asked | open_now))})
        timed = [r for r in brows if r['hours'] is not None]
        slowest = max(timed, key=lambda r: r['hours']) if len(timed) > 1 else None
        fastest = min(timed, key=lambda r: r['hours']) if len(timed) > 1 else None

        # ---- agents ----------------------------------------------------
        per_user = defaultdict(lambda: {'fixed': 0, 'stars': []})
        for t in done:
            if t.user_id:
                per_user[t.user_id.id]['fixed'] += 1
        for r in ratings:
            t = self.env['helpdesk.ticket'].browse(r.res_id)
            if t.exists() and t.user_id:
                per_user[t.user_id.id]['stars'].append(r.rating)
        open_by_user = defaultdict(int)
        for t in open_now:
            if t.user_id:
                open_by_user[t.user_id.id] += 1
        agents = []
        for uid, v in sorted(per_user.items(), key=lambda kv: -kv[1]['fixed']):
            if not v['fixed']:
                continue
            u = self.env['res.users'].browse(uid)
            agents.append({'id': uid, 'name': u.name, 'fixed': v['fixed'],
                           'stars': round(sum(v['stars']) / len(v['stars']), 1) if v['stars'] else None,
                           'drill': drill('Fixed by %s' % u.name, done.filtered(lambda t: t.user_id.id == uid))})
        overloaded = None
        if open_by_user:
            avg_open = sum(open_by_user.values()) / len(open_by_user)
            uid, n = max(open_by_user.items(), key=lambda kv: kv[1])
            if len(open_by_user) > 1 and n >= 2 * avg_open and n >= 4:
                overloaded = {'name': self.env['res.users'].browse(uid).name, 'open': n,
                              'avg': round(avg_open)}

        # ---- what customers ask about ----------------------------------
        topics = defaultdict(lambda: self.env['helpdesk.ticket'])
        for t in asked:
            for tag in t.tag_ids:
                topics[tag.name] |= t
            if not t.tag_ids:
                topics['No topic set'] |= t
        topic_rows = [{'label': k, 'count': len(v), 'drill': drill('Requests · %s' % k, v)}
                      for k, v in sorted(topics.items(), key=lambda kv: -len(kv[1]))][:6]

        # ---- verdict ---------------------------------------------------
        red = sum(i['count'] for i in todos if i['red'])
        if not asked and not open_now:
            mood, title = 'quiet', 'No customer requests logged yet'
            line = 'Log complaints and service requests as Helpdesk tickets to see them here.'
        elif red == 0 and action_total <= 3:
            mood, title = 'good', 'All good, %d thing%s to look at today' % (action_total, '' if action_total == 1 else 's')
            line = 'Customers are looked after and nothing is late.'
        elif red <= 10:
            mood, title = 'watch', 'Mostly good, %d things need action today' % action_total
            reds = [i['label'].lower() for i in todos if i['red'] and i['count']]
            line = ('Start with the red items: %s.' % ', '.join(reds)) if reds \
                else 'Nothing is late; tidy up the rest today.'
        else:
            mood, title = 'bad', '%d things need action today' % action_total
            line = 'Late and unhappy customers are piling up. Clear the red items first.'

        prev_waiting = len(waiting_start)
        return {
            'header': {'new_today': len(new_today), 'fixed_today': len(fixed_today),
                       'reply_today_min': reply_today_min,
                       'drill_new': drill('New today', new_today),
                       'drill_fixed': drill('Fixed today', fixed_today)},
            'verdict': {'mood': mood, 'title': title, 'line': line},
            'cards': {
                'asked': len(asked), 'asked_delta': self._delta(len(asked), len(asked_prev)),
                'fixed': len(done), 'fixed_of_10': round(10.0 * len(done) / len(asked)) if asked else None,
                'fixed_pct': self._pct(len(done), len(asked)),
                'waiting': len(waiting), 'waiting_change': len(waiting) - prev_waiting,
                'happy_pct': happy_pct, 'happy': len(happy), 'okay': len(okay), 'sad': len(sad),
                'first_fix': first_fix, 'repeat_customers': repeat_customers,
                'goal_first_fix': GOAL_FIRST_FIX,
                'drill_asked': drill('Requests this month', asked),
                'drill_fixed': drill('Fixed this month', done),
                'drill_waiting': drill('Waiting for us', waiting),
                'drill_ratings': {'model': 'rating.rating', 'name': 'Customer ratings',
                                  'domain': [('id', 'in', ratings.ids)]},
                'drill_repeats': drill('Came back within 30 days', repeats),
            },
            'months': months,
            'sources': sources,
            'todos': todos, 'action_total': action_total,
            'speed': {'reply_min': round(reply_h * 60) if reply_h is not None else None,
                      'fix_hours': round(fix_h, 1) if fix_h is not None else None,
                      'on_time_pct': on_time_pct, 'goal': GOAL_ON_TIME,
                      'has_sla': bool(with_sla),
                      'slowest': slowest and {'name': slowest['name'], 'hours': round(slowest['hours'], 1)},
                      'fastest': fastest and {'name': fastest['name'], 'hours': round(fastest['hours'], 1)}},
            'branches': brows,
            'agents': agents[:5], 'overloaded': overloaded,
            'topics': topic_rows, 'topic_max': max([r['count'] for r in topic_rows] + [1]),
        }
