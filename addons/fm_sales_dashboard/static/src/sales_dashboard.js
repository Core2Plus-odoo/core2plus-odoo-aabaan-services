/** @odoo-module **/
import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

import { FmCommandCentre } from "@fm_command_centre/dashboard";

/** Sales Team Dashboard — "One Team, One Target". Same look and helpers as
 *  the CEO Dashboard; its own data provider (fm.cc.sales.dashboard). */
export class FmSalesDashboard extends Component {
    static template = "fm_sales_dashboard.SalesDashboard";
    static props = { "*": true };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({
            data: null, error: null, loading: false,
            month: "all", includeDraft: true, team: false, user: false, branch: false, basis: "crm", perf: "tag", people: "tag",
            section: "overview",
        });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.loading = true;
        this.state.error = null;
        try {
            const data = await this.orm.call("fm.sales.dashboard", "get_data", [
                this.state.month, this.state.includeDraft,
                this.state.team || false, this.state.user || false, this.state.branch || false,
                this.state.basis, this.state.people,
            ]);
            this.state.data = data;
            this.state.month = data.month;
        } catch (error) {
            this.state.error = String((error && (error.data?.message || error.message)) || error);
        } finally {
            this.state.loading = false;
        }
    }

    get sectionList() {
        return [
            { key: "overview", label: "Sales Overview" },
            { key: "leaderboard", label: "Leaderboard" },
            { key: "targets", label: "Targets" },
            { key: "quotations", label: "Quotations" },
            { key: "pipeline", label: "Pipeline" },
            { key: "teams", label: "Teams" },
            { key: "customers", label: "Customers & Products" },
            { key: "collections", label: "Collections" },
            { key: "followups", label: "Follow-ups" },
        ].map((s, i) => ({ ...s, num: i + 1 }));
    }

    selectSection(key) {
        this.state.section = key;
        const root = document.querySelector(".o_cc_root");
        if (root) root.scrollTop = 0;
    }

    showSection(key) {
        return this.state.section === "all" || this.state.section === key;
    }

    shiftMonth(step) {
        const ref = this.state.month === "all" ? new Date().toISOString().slice(0, 7) : this.state.month;
        const [y, m] = ref.split("-").map(Number);
        if (this.state.month === "all") step = 0;
        const d = new Date(y, m - 1 + step, 1);
        this.state.month = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
        this.load();
    }

    allTime() {
        this.state.month = "all";
        this.load();
    }

    onMonth(ev) {
        if (ev.target.value) {
            this.state.month = ev.target.value;
            this.load();
        }
    }

    toggleDraft(ev) {
        this.state.includeDraft = ev.target.checked;
        this.load();
    }

    onFilter(key, ev) {
        const v = ev.target.value;
        this.state[key] = v ? parseInt(v) : false;
        this.load();
    }

    onPeople(ev) {
        this.state.people = ev.target.value;
        this.load();
    }

    onBasis(ev) {
        this.state.basis = ev.target.value;
        this.load();
    }

    /** words that change with the basis: won deals in CRM, or invoices */
    get L() {
        const crm = this.state.data && this.state.data.basis === "crm";
        return crm ? {
            total: "WON IN CRM", orders: "deals won", ordersIn: "deals won in", booked: "won",
            win: "win rate", invoiced: "won in CRM", chart: "Won in CRM vs target",
            note: "Sales = expected revenue of CRM opportunities moved to a won stage this month (by closing date). Win rate = won ÷ (won + lost) this month. Pipeline = open quotations + open CRM opportunities. Overdue = unpaid invoices past the due date.",
        } : {
            total: "TOTAL SALES", orders: "orders confirmed", ordersIn: "orders confirmed in", booked: "booked",
            win: "quote win rate", invoiced: "invoiced", chart: "Invoiced sales vs target",
            note: "Sales = invoices excluding VAT (lab tests and attestation left out). Win rate = quotations created this month that were confirmed, out of those decided. Pipeline = open quotations + open CRM opportunities. Overdue = unpaid past the due date.",
        };
    }

    print() {
        window.print();
    }

    rank(i) {
        return ["🥇", "🥈", "🥉"][i] || String(i + 1);
    }

    achClass(a) {
        if (a === null || a === undefined) return "o_cc_fill_muted";
        return a >= 100 ? "o_cc_fill_green" : a >= 70 ? "o_cc_fill_navy" : "o_cc_fill_orange";
    }

    /** invoiced sales by month (bars) with the target line */
    salesChart() {
        const ms = this.state.data.months;
        const W = 1000, H = 260, L = 50, R = 20, T = 24, B = 30;
        const maxV = Math.max(1, ...ms.map((m) => Math.max(m.sales, m.target || 0)));
        const step = this.niceStep(maxV / 4);
        const top = Math.ceil(maxV / step) * step;
        const slot = (W - L - R) / ms.length;
        const bw = Math.min(46, slot * 0.6);
        const y = (v) => T + (H - T - B) * (1 - v / top);
        const ticks = [];
        for (let v = 0; v <= top + 1e-6; v += step) ticks.push({ y: y(v), label: this.k(v) });
        const bars = ms.map((m, i) => {
            const cx = L + slot * i + slot / 2;
            return { cx, x: cx - bw / 2, w: bw, y: y(m.sales), h: y(0) - y(m.sales), label: m.label,
                     last: i === ms.length - 1, value: this.k(m.sales), ty: y(m.target || 0) };
        });
        const hasTarget = ms.some((m) => m.target);
        const line = hasTarget ? bars.map((b) => `${b.cx},${b.ty}`).join(" ") : "";
        return { W, H, L, right: W - R, ticks, bars, line, hasTarget };
    }

    /** quotations created vs orders confirmed per month */
    quoteChart() {
        const ms = this.state.data.months;
        const W = 1000, H = 260, L = 40, R = 10, T = 24, B = 30;
        const maxV = Math.max(1, ...ms.map((m) => Math.max(m.quotes, m.orders)));
        const step = this.niceStep(maxV / 4);
        const top = Math.max(step, Math.ceil(maxV / step) * step);
        const slot = (W - L - R) / ms.length;
        const bw = Math.min(22, slot * 0.3);
        const y = (v) => T + (H - T - B) * (1 - v / top);
        const ticks = [];
        for (let v = 0; v <= top + 1e-6; v += step) ticks.push({ y: y(v), label: Math.round(v) });
        return {
            W, H, L, right: W - R, ticks, bw, base: y(0),
            bars: ms.map((m, i) => {
                const cx = L + slot * i + slot / 2;
                return { cx, label: m.label, last: i === ms.length - 1,
                         qx: cx - bw - 2, qy: y(m.quotes), qh: y(0) - y(m.quotes), q: m.quotes,
                         ox: cx + 2, oy: y(m.orders), oh: y(0) - y(m.orders), o: m.orders };
            }),
        };
    }

    /** a drill that may carry its own context (lost leads are archived) */
    openDrill(drill) {
        if (!drill || !drill.model) return;
        this.action.doAction({
            type: "ir.actions.act_window",
            name: drill.name || "Details",
            res_model: drill.model,
            domain: drill.domain || [],
            context: drill.context || {},
            views: [[false, "list"], [false, "form"]],
            target: "current",
        });
    }

    /** the dark band at the top of each page: eyebrow, title, five chips */
    hero(key) {
        const d = this.state.data, c = d.cover, k = (v) => this.k(v);
        const L = d.month_label;
        switch (key) {
            case "leaderboard":
                return { eyebrow: "Sales leaderboard", a: "Who is", b: "leading?",
                         sub: `${d.basis === "crm" ? (d.people_mode === "tag" ? "Ranked by won deals, per salesperson tag" : "Ranked by won deals in CRM") : "Ranked by invoiced sales"} · ${L}`,
                         chips: d.leaders.map((l, i) => ({ v: l.name, l: l.label,
                             tone: i === 0 ? "teal" : i === 4 ? "orange" : "" })) };
            case "targets": {
                const t = d.targets_page;
                return { eyebrow: "Targets & achievement", a: "Are we on", b: "track?",
                         sub: `Day ${d.day_n} of ${d.days} · ${d.days_left} days left · ${t.on_pace}/${t.with_target} salespeople on pace`,
                         chips: [
                             { v: "AED " + k(t.target), l: "month target" },
                             { v: "AED " + k(t.achieved_value), l: "achieved", tone: "teal" },
                             { v: "AED " + k(t.gap), l: "gap to close", tone: "orange" },
                             { v: "AED " + k(t.projected), l: "projected month-end", s: t.projected_pct !== null ? `${t.projected_pct}% of target` : "" },
                             { v: "AED " + k(t.need_day), l: "needed per day", s: `now AED ${k(t.now_day)} / day` },
                         ] };
            }
            case "quotations": {
                const q = d.quotes_page;
                return { eyebrow: "Quotations", a: "From quote to", b: "contract",
                         sub: `Quotations created in ${L} and everything still open.`,
                         chips: [
                             { v: q.created, l: "quotations created" },
                             { v: "AED " + k(q.value), l: "quoted value" },
                             { v: this.pct(c.win_rate), l: "win rate", tone: "teal" },
                             { v: "AED " + k(q.avg), l: "average quote" },
                             { v: q.confirm_days === null ? "—" : q.confirm_days + " d", l: "avg time to confirm" },
                             { v: "AED " + k(q.open_value), l: `${q.open_count} open quotes`, tone: "orange" },
                         ] };
            }
            case "pipeline": {
                const p = d.pipe_page;
                return { eyebrow: "CRM pipeline", a: "Tomorrow's", b: "sales",
                         sub: "Open opportunities by stage, plus what was won and lost this month.",
                         chips: [
                             { v: "AED " + k(p.value), l: `${p.count} open opportunities` },
                             { v: "AED " + k(p.weighted), l: "weighted by probability", tone: "teal" },
                             { v: "AED " + k(p.won_value), l: `won · ${p.won} deals`, drill: p.drill_won },
                             { v: p.lost, l: "lost this month", tone: "orange", drill: p.drill_lost },
                             { v: p.win_pct === null ? "—" : p.win_pct + "%", l: "won vs lost" },
                             { v: p.new_leads, l: "new leads" },
                         ] };
            }
            case "teams": {
                const t = d.team_cards;
                return { eyebrow: "Sales teams", a: "Team", b: "vs team",
                         sub: `How each branch team is doing in ${L}.`,
                         chips: [
                             { v: t.count, l: "teams" },
                             { v: "AED " + k(t.total), l: "total sales", tone: "teal" },
                             { v: t.leading, l: "leading team" },
                             { v: "AED " + k(t.no_team), l: "sales with no team" },
                         ] };
            }
            case "customers": {
                const p = d.cust_page;
                return { eyebrow: "Customers & products", a: "Who buys", b: "what",
                         sub: `Invoiced customers and services sold in ${L}.`,
                         chips: [
                             { v: p.invoiced, l: "customers invoiced" },
                             { v: p.new, l: "new clients", tone: "teal", drill: c.drill_new },
                             { v: p.returning, l: "returning customers" },
                             { v: "AED " + k(p.avg), l: "average per customer" },
                             { v: p.top10_share === null ? "—" : p.top10_share + "%", l: "from top 10 customers", tone: "orange" },
                         ] };
            }
            case "collections": {
                const p = d.coll_page;
                return { eyebrow: "Collections", a: "Cash is", b: "king",
                         sub: "Unpaid customer invoices as of today.",
                         chips: [
                             { v: "AED " + k(p.total), l: "total receivables" },
                             { v: "AED " + k(p.overdue), l: `overdue · ${p.overdue_n} invoices`, tone: "orange", drill: p.drill_overdue },
                             { v: p.overdue_pct === null ? "—" : p.overdue_pct + "%", l: "of receivables overdue" },
                             { v: "AED " + k(p.collected), l: "collected this month", tone: "teal", drill: p.drill_collected },
                             { v: p.dso === null ? "—" : p.dso + " days", l: "days sales outstanding" },
                         ] };
            }
            case "followups": {
                const f = d.fu_page;
                return { eyebrow: "Follow-ups", a: "No lead", b: "left behind",
                         sub: "Planned activities on quotations, opportunities, customers and invoices.",
                         chips: [
                             { v: f.overdue, l: "overdue activities", tone: "orange", drill: f.drill_overdue },
                             { v: f.today, l: "due today", tone: "teal", drill: f.drill_today },
                             { v: f.week, l: "next 7 days", drill: f.drill_week },
                             { v: f.later, l: "planned later", drill: f.drill_later },
                             { v: f.silent, l: "sent quotes with no follow-up", tone: "orange", drill: f.drill_silent },
                         ] };
            }
        }
        return null;
    }

    /** cumulative sales this month against a straight target pace */
    progressChart() {
        const p = this.state.data.progress;
        const W = 520, H = 220, L = 46, R = 14, T = 16, B = 26;
        const maxV = Math.max(1, p.target || 0, ...p.points);
        const step = this.niceStep(maxV / 4);
        const top = Math.max(step, Math.ceil(maxV / step) * step);
        const x = (day) => L + (W - L - R) * (day - 1) / Math.max(p.days - 1, 1);
        const y = (v) => T + (H - T - B) * (1 - v / top);
        const ticks = [];
        for (let v = 0; v <= top + 1e-6; v += step) ticks.push({ y: y(v), label: this.k(v) });
        const pts = p.points.map((v, i) => `${x(i + 1)},${y(v)}`).join(" ");
        const n = p.points.length;
        const area = n ? `${x(1)},${y(0)} ${pts} ${x(n)},${y(0)}` : "";
        const days = [];
        for (let dd = 1; dd <= p.days; dd += 3) days.push({ x: x(dd), label: dd });
        return {
            W, H, L, right: W - R, ticks, days, pts, area, base: y(0),
            pace: p.target ? { x1: x(1), y1: y(0), x2: x(p.days), y2: y(p.target) } : null,
            end: n ? { x: x(n), y: y(p.points[n - 1]), label: this.k(p.points[n - 1]) } : null,
        };
    }

    /** conic-gradient donut from [{label, value}] */
    donut(rows, valueKey = "value") {
        const colors = ["#2f5c9e", "#17a5a2", "#ec6a1e", "#1c2f57", "#8e9ab5", "#d59a0e", "#1f9d6c"];
        const total = rows.reduce((s, r) => s + Math.max(r[valueKey] || 0, 0), 0);
        let acc = 0;
        const parts = [], legend = [];
        rows.forEach((r, i) => {
            const v = Math.max(r[valueKey] || 0, 0);
            const a = total ? (acc / total) * 360 : 0;
            acc += v;
            const b = total ? (acc / total) * 360 : 0;
            const col = colors[i % colors.length];
            parts.push(`${col} ${a}deg ${b}deg`);
            legend.push({ ...r, color: col, share: total ? Math.round((100 * v) / total) : 0 });
        });
        return { style: total ? `background: conic-gradient(${parts.join(",")})` : "background: #e5e8f0",
                 legend, total };
    }

    /** team sales vs team target, paired bars */
    teamChart() {
        const cards = this.state.data.team_cards.cards;
        const W = 900, H = 230, L = 60, R = 10, T = 14, B = 28;
        const maxV = Math.max(1, ...cards.map((c) => Math.max(c.sales, c.target)));
        const step = this.niceStep(maxV / 4);
        const top = Math.max(step, Math.ceil(maxV / step) * step);
        const slot = (W - L - R) / Math.max(cards.length, 1);
        const bw = Math.min(40, slot * 0.3);
        const y = (v) => T + (H - T - B) * (1 - v / top);
        const ticks = [];
        for (let v = 0; v <= top + 1e-6; v += step) ticks.push({ y: y(v), label: this.k(v) });
        return {
            W, H, L, right: W - R, ticks, bw,
            bars: cards.map((c, i) => {
                const cx = L + slot * i + slot / 2;
                return { cx, label: c.name, sx: cx - bw - 2, sy: y(c.sales), sh: y(0) - y(c.sales),
                         tx: cx + 2, ty: y(c.target), th: y(0) - y(c.target) };
            }),
        };
    }

    /** team gauge: half circle, achieved % of target */
    gauge(pct) {
        const p = Math.max(0, Math.min(100, pct || 0));
        const r = 70, cx = 90, cy = 90;
        const ang = Math.PI * (1 - p / 100);
        return { d: `M ${cx - r} ${cy} A ${r} ${r} 0 0 1 ${cx + r * Math.cos(ang)} ${cy - r * Math.sin(ang)}`,
                 bg: `M ${cx - r} ${cy} A ${r} ${r} 0 0 1 ${cx + r} ${cy}` };
    }

    paceTick(row) {
        return Math.min(100, row.pace_pct || 0);
    }

    tone(pct) {
        if (pct === null || pct === undefined) return "o_cc_fill_navy";
        return pct >= 100 ? "o_cc_fill_teal" : pct >= 70 ? "o_cc_fill_navy" : "o_cc_fill_orange";
    }

    podium() {
        const r = this.state.data.rows;
        return [r[1], r[0], r[2]].map((x, i) => x && { ...x, place: [2, 1, 3][i] }).filter(Boolean);
    }
}

for (const name of ["k", "aed", "num", "amt", "pct", "signed", "width", "niceStep", "open", "maxOf", "delta"]) {
    FmSalesDashboard.prototype[name] = FmCommandCentre.prototype[name];
}

registry.category("actions").add("fm_sales_dashboard", FmSalesDashboard);
