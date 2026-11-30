# -*- coding: utf-8 -*-
"""Data provider for the CRM Dashboard.

Rule one: with no filter set, every figure is exactly what the CRM
pipeline shows — the same opportunities, the same stage totals of
expected revenue, nothing dated, nothing excluded. Filters (period,
team, salesperson, service, channel) then narrow it down.

* Open   = an active opportunity in a stage that is neither won nor
           called "Lost" (this database parks lost deals in a Lost stage
           as well as archiving them).
* Won    = in a won stage.  Lost = archived as lost, or in a Lost stage.
* Period = applies to *when it happened*: created for new opportunities,
           closing date for won, closing/stage date for lost. The stage
           board always shows the pipeline as it stands now, filtered by
           the period on creation date when a period is chosen.
"""
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models

PERIODS = [
    ('all', 'All time'),
    ('this_month', 'This month'),
    ('last_month', 'Last month'),
    ('this_quarter', 'This quarter'),
    ('last_quarter', 'Last quarter'),
    ('this_year', 'This year'),
    ('last_year', 'Last year'),
    ('month', 'Pick a month'),
]


def _dt(value):
    return fields.Datetime.to_string(datetime.combine(value, time.min))


class FmCrmDashboard(models.AbstractModel):
    _name = 'fm.crm.dashboard'
    _description = 'CRM Dashboard data provider'

    # ------------------------------------------------------------------
    # filters
    # ------------------------------------------------------------------

    @api.model
    def _bounds(self, period, month):
        today = fields.Date.context_today(self)
        m0 = today.replace(day=1)
        q0 = m0.replace(month=3 * ((m0.month - 1) // 3) + 1)
        y0 = m0.replace(month=1)
        if period == 'this_month':
            return m0, m0 + relativedelta(months=1)
        if period == 'last_month':
            return m0 - relativedelta(months=1), m0
        if period == 'this_quarter':
            return q0, q0 + relativedelta(months=3)
        if period == 'last_quarter':
            return q0 - relativedelta(months=3), q0
        if period == 'this_year':
            return y0, y0 + relativedelta(years=1)
        if period == 'last_year':
            return y0 - relativedelta(years=1), y0
        if period == 'month' and month:
            try:
                y, m = (int(x) for x in str(month).split('-')[:2])
                s = date(y, m, 1)
                return s, s + relativedelta(months=1)
            except (TypeError, ValueError):
                pass
        return None, None

    def _base(self):
        """Every opportunity the filters allow, archived ones included."""
        c = self.env.context
        dom = [('type', '=', 'opportunity'), ('company_id', 'in', self.env.companies.ids + [False])]
        if c.get('cd_team'):
            dom.append(('team_id', '=', c['cd_team']))
        if c.get('cd_user'):
            dom.append(('user_id', '=', c['cd_user'] if c['cd_user'] > 0 else False))
        if c.get('cd_source'):
            dom.append(('source_id', '=', c['cd_source'] if c['cd_source'] > 0 else False))
        if c.get('cd_tag'):
            dom.append(('tag_ids', '=', c['cd_tag'] if c['cd_tag'] > 0 else False))
        if c.get('cd_medium'):
            dom.append(('medium_id', '=', c['cd_medium'] if c['cd_medium'] > 0 else False))
        return dom

    @staticmethod
    def _in(field, start, end):
        if not start:
            return []
        return [(field, '>=', _dt(start)), (field, '<', _dt(end))]

    def _open_dom(self):
        return self._base() + [('active', '=', True), ('stage_id.is_won', '=', False),
                               ('stage_id.name', 'not ilike', 'lost')]

    def _won_dom(self, start=None, end=None):
        return self._base() + [('active', '=', True), ('stage_id.is_won', '=', True)] \
            + self._in('date_closed', start, end)

    def _lost_dom(self, start=None, end=None):
        b = self._base()
        archived = b + [('active', '=', False), ('probability', '=', 0)] + self._in('date_closed', start, end)
        staged = b + [('active', '=', True), ('stage_id.name', 'ilike', 'lost')] \
            + self._in('date_last_stage_update', start, end)
        return ['|'] + ['&'] * (len(archived) - 1) + archived + ['&'] * (len(staged) - 1) + staged

    # ------------------------------------------------------------------
    # entry point
    # ------------------------------------------------------------------

    @api.model
    def get_data(self, period='all', month=False, team=False, user=False, source=False, medium=False, tag=False):
        self = self.sudo()
        period = period if period in dict(PERIODS) else 'all'
        start, end = self._bounds(period, month)
        me = self.with_context(active_test=False, cd_team=team or False, cd_user=user or False,
                               cd_source=source or False, cd_medium=medium or False, cd_tag=tag or False)
        return me._get_data(period, start, end, month)

    def _get_data(self, period, start, end, month):
        Lead = self.env['crm.lead']
        today = fields.Date.context_today(self)
        now = fields.Datetime.now()
        company = self.env.companies.sorted('id')[:1] or self.env.company

        def drill(name, dom):
            return {'model': 'crm.lead', 'name': name, 'domain': dom, 'context': {'active_test': False}}

        def tot(dom):
            n, v = Lead._read_group(dom, [], ['__count', 'expected_revenue:sum'])[0]
            return n, v or 0.0

        created_in = self._in('create_date', start, end)
        open_dom = self._open_dom() + created_in
        won_dom = self._won_dom(start, end)
        lost_dom = self._lost_dom(start, end)
        all_dom = self._base() + [('active', '=', True)] + created_in

        n_all, v_all = tot(all_dom)
        n_open, v_open = tot(open_dom)
        opens = Lead.search(open_dom)
        weighted = sum(l.expected_revenue * l.probability / 100.0 for l in opens)
        n_won, v_won = tot(won_dom)
        n_lost, v_lost = tot(lost_dom)
        won = Lead.search(won_dom)
        cycle = [l.day_close for l in won if l.day_close]
        n_new = Lead.search_count(self._base() + created_in)

        # ---- stage board: the kanban, column by column ----------------
        stages = []
        for st, n, v in Lead._read_group(all_dom, ['stage_id'], ['__count', 'expected_revenue:sum']):
            kind = 'won' if st.is_won else 'lost' if 'lost' in (st.name or '').lower() else 'open'
            stages.append({'id': st.id, 'label': st.name or 'No stage', 'seq': st.sequence, 'kind': kind,
                           'count': n, 'value': v or 0.0,
                           'share': round(100.0 * (v or 0.0) / v_all) if v_all else 0,
                           'drill': drill('Stage · %s' % (st.name or ''), all_dom + [('stage_id', '=', st.id)])})
        stages.sort(key=lambda s: (s['seq'], s['id']))

        # ---- 12-month trend (created, won, lost) ------------------------
        anchor = (end - relativedelta(months=1)) if end else today.replace(day=1)
        first = anchor - relativedelta(months=11)
        trend = []
        for i in range(12):
            s = first + relativedelta(months=i)
            e = s + relativedelta(months=1)
            wn, wv = tot(self._won_dom(s, e))
            trend.append({'label': s.strftime('%b %y'),
                          'created': Lead.search_count(self._base() + self._in('create_date', s, e)),
                          'won': wn, 'won_value': wv,
                          'lost': Lead.search_count(self._lost_dom(s, e))})

        # ---- breakdowns ---------------------------------------------------
        def breakdown(field, label_none):
            rows = defaultdict(lambda: {'open': 0, 'open_v': 0.0, 'won': 0, 'won_v': 0.0, 'lost': 0, 'lost_v': 0.0})
            keys = {}
            for dom, k in ((open_dom, 'open'), (won_dom, 'won'), (lost_dom, 'lost')):
                for rec, n, v in Lead._read_group(dom, [field], ['__count', 'expected_revenue:sum']):
                    key = rec.id or 0
                    keys[key] = rec.display_name or label_none
                    rows[key][k] += n
                    rows[key][k + '_v'] += v or 0.0
            out = []
            for key, r in rows.items():
                decided = r['won'] + r['lost']
                out.append(dict(r, id=key, name=keys[key],
                                total=r['open'] + r['won'] + r['lost'],
                                total_v=r['open_v'] + r['won_v'] + r['lost_v'],
                                win_rate=round(100.0 * r['won'] / decided) if decided else None,
                                avg_won=r['won_v'] / r['won'] if r['won'] else 0.0,
                                drill=drill('%s' % keys[key], self._base() + [(field, '=', key or False)]
                                            + created_in)))
            out.sort(key=lambda r: (-r['total_v'], -r['total']))
            return out

        by_user = breakdown('user_id', 'Unassigned')
        # weighted and overdue activities per salesperson
        w_user = defaultdict(float)
        for l in opens:
            w_user[l.user_id.id or 0] += l.expected_revenue * l.probability / 100.0
        Act = self.env['mail.activity'].with_context(active_test=True)
        acts = Act.search([('res_model', '=', 'crm.lead'), ('res_id', 'in', opens.ids)])
        late_user = defaultdict(int)
        for a in acts:
            if a.date_deadline < today:
                late_user[a.user_id.id or 0] += 1
        for r in by_user:
            r['weighted'] = w_user.get(r['id'], 0.0)
            r['late_acts'] = late_user.get(r['id'], 0)
            r['initials'] = ''.join(w[0] for w in (r['name'] or '?').split()[:2]).upper()

        # ---- forecast: open deals by expected closing month ---------------
        fc = defaultdict(lambda: [0, 0.0, 0.0])
        for l in opens:
            if not l.date_deadline:
                key = 'none'
            elif l.date_deadline < today.replace(day=1):
                key = 'overdue'
            else:
                key = l.date_deadline.strftime('%Y-%m')
            fc[key][0] += 1
            fc[key][1] += l.expected_revenue
            fc[key][2] += l.expected_revenue * l.probability / 100.0
        forecast = []
        if fc.get('overdue'):
            forecast.append({'label': 'Overdue', 'key': 'overdue'})
        for i in range(6):
            m = today.replace(day=1) + relativedelta(months=i)
            forecast.append({'label': m.strftime('%b %Y'), 'key': m.strftime('%Y-%m')})
        later = [k for k in fc if k not in ('none', 'overdue') and k > (today.replace(day=1)
                                                                       + relativedelta(months=5)).strftime('%Y-%m')]
        for f in forecast:
            n, v, w = fc.get(f['key'], [0, 0.0, 0.0])
            f.update(count=n, value=v, weighted=w)
        if later:
            forecast.append({'label': 'Later', 'key': 'later', 'count': sum(fc[k][0] for k in later),
                             'value': sum(fc[k][1] for k in later), 'weighted': sum(fc[k][2] for k in later)})
        n, v, w = fc.get('none', [0, 0.0, 0.0])
        forecast.append({'label': 'No closing date', 'key': 'none', 'count': n, 'value': v, 'weighted': w})

        # ---- pipeline health ----------------------------------------------
        stale_cut = now - timedelta(days=30)
        health = [
            ('late', '⏰', 'Past expected closing date', 'Update the date or close the deal',
             opens.filtered(lambda l: l.date_deadline and l.date_deadline < today)),
            ('stale', '🕸️', 'No stage move in 30+ days', 'Call the customer or mark it lost',
             opens.filtered(lambda l: (l.date_last_stage_update or l.create_date) < stale_cut)),
            ('noval', '0️⃣', 'Open deals with no expected revenue', 'Add the deal value so the pipeline is real',
             opens.filtered(lambda l: not l.expected_revenue)),
            ('noact', '📭', 'Open deals with no next activity', 'Plan a call or a visit',
             opens.filtered(lambda l: not l.with_context(active_test=True).activity_ids)),
            ('nouser', '👤', 'Deals with no salesperson', 'Assign an owner',
             opens.filtered(lambda l: not l.user_id)),
            ('nocust', '🏷️', 'Deals with no customer linked', 'Link the contact',
             opens.filtered(lambda l: not l.partner_id)),
        ]
        health = [{'key': k, 'icon': i, 'label': lab, 'hint': h, 'count': len(r),
                   'pct': round(100.0 * len(r) / n_open) if n_open else 0,
                   'value': sum(r.mapped('expected_revenue')),
                   'drill': drill(lab, [('id', 'in', r.ids)])} for k, i, lab, h, r in health]

        # ---- ageing of open deals (days since created) --------------------
        ages = []
        for key, label, lo, hi in (('a30', '0–30 days', 0, 30), ('a60', '31–60 days', 31, 60),
                                   ('a90', '61–90 days', 61, 90), ('a99', '90+ days', 91, 100000)):
            r = opens.filtered(lambda l: lo <= (now - l.create_date).days <= hi)
            ages.append({'key': key, 'label': label, 'count': len(r), 'value': sum(r.mapped('expected_revenue')),
                         'drill': drill('Open · ' + label, [('id', 'in', r.ids)])})

        # ---- lost reasons -------------------------------------------------
        reasons = []
        for rsn, n, v in Lead._read_group(lost_dom, ['lost_reason_id'], ['__count', 'expected_revenue:sum']):
            reasons.append({'label': rsn.name or 'No reason given', 'count': n, 'value': v or 0.0,
                            'drill': drill('Lost · %s' % (rsn.name or 'no reason'),
                                           lost_dom + [('lost_reason_id', '=', rsn.id or False)])})
        reasons.sort(key=lambda r: -r['count'])

        # ---- activities on open deals ---------------------------------------
        a_late = acts.filtered(lambda a: a.date_deadline < today)
        a_today = acts.filtered(lambda a: a.date_deadline == today)
        a_week = acts.filtered(lambda a: today < a.date_deadline <= today + timedelta(days=7))

        def adrill(name, recs):
            return {'model': 'mail.activity', 'name': name, 'domain': [('id', 'in', recs.ids)]}

        # ---- top lists ------------------------------------------------------
        def line(l):
            return {'id': l.id, 'name': l.name, 'customer': l.partner_id.name or l.partner_name or '',
                    'user': l.user_id.name or '', 'stage': l.stage_id.name or '',
                    'probability': round(l.probability), 'value': l.expected_revenue,
                    'close': fields.Date.to_string(l.date_deadline) if l.date_deadline else '',
                    'closed': fields.Datetime.to_string(l.date_closed)[:10] if l.date_closed else '',
                    'late': bool(l.date_deadline and l.date_deadline < today),
                    'source': l.source_id.name or '',
                    'drill': {'model': 'crm.lead', 'name': l.name, 'domain': [('id', '=', l.id)],
                              'context': {'active_test': False}}}
        biggest = [line(l) for l in opens.sorted(lambda l: -l.expected_revenue)[:8]]
        recent_won = [line(l) for l in won.sorted(lambda l: l.date_closed or l.create_date, reverse=True)[:8]]
        recent_lost = [line(l) for l in Lead.search(lost_dom, order='date_last_stage_update desc, id desc', limit=8)]

        # ---- filter options -------------------------------------------------
        base_all = [('type', '=', 'opportunity'), ('company_id', 'in', self.env.companies.ids + [False])]
        users = [{'id': u.id or -1, 'name': u.name or 'Unassigned', 'count': n}
                 for u, n in Lead._read_group(base_all, ['user_id'], ['__count'])]
        sources = [{'id': s.id or -1, 'name': s.name or 'Not set', 'count': n}
                   for s, n in Lead._read_group(base_all, ['source_id'], ['__count'])]
        mediums = [{'id': s.id or -1, 'name': s.name or 'Not set', 'count': n}
                   for s, n in Lead._read_group(base_all, ['medium_id'], ['__count'])]
        tags = [{'id': t.id or -1, 'name': t.name or 'No tag', 'count': n}
                for t, n in Lead._read_group(base_all, ['tag_ids'], ['__count'])]
        teams = [{'id': t.id, 'name': t.name, 'count': n}
                 for t, n in Lead._read_group(base_all + [('team_id', '!=', False)], ['team_id'], ['__count'])]

        decided = n_won + n_lost
        label = dict(PERIODS)[period] if period != 'month' else (start.strftime('%B %Y') if start else 'All time')
        return {
            'company': company.name, 'company_id': company.id,
            'tagline': (company.fm_cc_tagline or '') if 'fm_cc_tagline' in company._fields else '',
            'generated': fields.Datetime.context_timestamp(self, now).strftime('%d %b %Y, %H:%M'),
            'period': period, 'period_label': label, 'month': month or today.strftime('%Y-%m'),
            'filtered': bool(start or any(self.env.context.get(k) for k in
                                          ('cd_team', 'cd_user', 'cd_source', 'cd_medium', 'cd_tag'))),
            'periods': [{'key': k, 'label': v} for k, v in PERIODS],
            'team_options': teams, 'user_options': sorted(users, key=lambda u: -u['count']),
            'source_options': sorted(sources, key=lambda u: -u['count']),
            'medium_options': sorted(mediums, key=lambda u: -u['count']),
            'tag_options': sorted(tags, key=lambda u: -u['count']),
            'kpi': {
                'all': n_all, 'all_value': v_all,
                'open': n_open, 'open_value': v_open, 'weighted': weighted,
                'won': n_won, 'won_value': v_won, 'lost': n_lost, 'lost_value': v_lost,
                'win_rate': round(100.0 * n_won / decided, 1) if decided else None,
                'value_win_rate': round(100.0 * v_won / (v_won + v_lost), 1) if (v_won + v_lost) else None,
                'avg_won': v_won / n_won if n_won else 0.0,
                'avg_open': v_open / n_open if n_open else 0.0,
                'cycle': round(sum(cycle) / len(cycle), 1) if cycle else None,
                'new': n_new,
                'drill_all': drill('All opportunities', all_dom),
                'drill_open': drill('Open opportunities', open_dom),
                'drill_won': drill('Won', won_dom), 'drill_lost': drill('Lost', lost_dom),
                'drill_new': drill('New opportunities', self._base() + created_in),
            },
            'stages': stages, 'stage_max': max([s['value'] for s in stages] + [1]),
            'stage_count_max': max([s['count'] for s in stages] + [1]),
            'trend': trend,
            'by_user': by_user,
            'by_source': breakdown('source_id', 'Not set'),
            'by_team': breakdown('team_id', 'No team'),
            'by_tag': breakdown('tag_ids', 'No tag'),
            'by_medium': breakdown('medium_id', 'Not set'),
            'forecast': forecast, 'forecast_max': max([f['value'] for f in forecast] + [1]),
            'health': health, 'ages': ages, 'age_max': max([a['count'] for a in ages] + [1]),
            'reasons': reasons, 'reason_max': max([r['count'] for r in reasons] + [1]),
            'activities': {'late': len(a_late), 'today': len(a_today), 'week': len(a_week),
                           'total': len(acts),
                           'drill_late': adrill('Overdue CRM activities', a_late),
                           'drill_today': adrill('CRM activities due today', a_today),
                           'drill_week': adrill('CRM activities next 7 days', a_week)},
            'biggest': biggest, 'recent_won': recent_won, 'recent_lost': recent_lost,
        }
