/** @odoo-module **/
import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

import { FmCommandCentre } from "@fm_command_centre/dashboard";

/** CRM Dashboard: the CRM pipeline as it stands, then filtered. */
export class FmCrmDashboard extends Component {
    static template = "fm_sales_dashboard.CrmDashboard";
    static props = { "*": true };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({
            data: null, error: null, loading: false,
            period: "all", month: false, team: false, user: false, source: false, medium: false, tag: false,
        });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.loading = true;
        this.state.error = null;
        try {
            const s = this.state;
            const data = await this.orm.call("fm.crm.dashboard", "get_data", [
                s.period, s.month, s.team || false, s.user || false, s.source || false, s.medium || false, s.tag || false,
            ]);
            this.state.data = data;
            if (!this.state.month) this.state.month = data.month;
        } catch (error) {
            this.state.error = String((error && (error.data?.message || error.message)) || error);
        } finally {
            this.state.loading = false;
        }
    }

    onPeriod(ev) {
        this.state.period = ev.target.value;
        this.load();
    }

    onMonth(ev) {
        if (ev.target.value) {
            this.state.month = ev.target.value;
            this.state.period = "month";
            this.load();
        }
    }

    onFilter(key, ev) {
        const v = ev.target.value;
        this.state[key] = v ? parseInt(v) : false;
        this.load();
    }

    reset() {
        Object.assign(this.state, { period: "all", team: false, user: false, source: false, medium: false, tag: false });
        this.load();
    }

    print() {
        window.print();
    }

    openDrill(drill) {
        if (!drill || !drill.model) return;
        this.action.doAction({
            type: "ir.actions.act_window",
            name: drill.name || "Details",
            res_model: drill.model,
            domain: drill.domain || [],
            context: drill.context || {},
            views: [[false, "list"], [false, "kanban"], [false, "form"]],
            target: "current",
        });
    }

    rank(i) {
        return ["🥇", "🥈", "🥉"][i] || String(i + 1);
    }

    /** opportunities created, won and lost per month (paired/tripled bars) */
    trendChart() {
        const ms = this.state.data.trend;
        const W = 640, H = 240, L = 34, R = 8, T = 18, B = 26;
        const maxV = Math.max(4, ...ms.map((m) => Math.max(m.created, m.won, m.lost)));
        const step = this.niceStep(maxV / 4);
        const top = Math.max(step, Math.ceil(maxV / step) * step);
        const slot = (W - L - R) / ms.length;
        const bw = Math.min(12, slot * 0.26);
        const y = (v) => T + (H - T - B) * (1 - v / top);
        const ticks = [];
        for (let v = 0; v <= top + 1e-6; v += step) ticks.push({ y: y(v), label: Math.round(v) });
        return {
            W, H, L, right: W - R, ticks, bw,
            bars: ms.map((m, i) => {
                const cx = L + slot * i + slot / 2;
                return {
                    cx, label: m.label, last: i === ms.length - 1,
                    c: { x: cx - 1.5 * bw - 1, y: y(m.created), h: y(0) - y(m.created), v: m.created },
                    w: { x: cx - 0.5 * bw, y: y(m.won), h: y(0) - y(m.won), v: m.won },
                    l: { x: cx + 0.5 * bw + 1, y: y(m.lost), h: y(0) - y(m.lost), v: m.lost },
                };
            }),
        };
    }

    stageClass(kind) {
        return kind === "won" ? "o_crm_won" : kind === "lost" ? "o_crm_lost" : "o_crm_open";
    }
}

for (const name of ["k", "aed", "num", "pct", "width", "niceStep", "open", "delta"]) {
    FmCrmDashboard.prototype[name] = FmCommandCentre.prototype[name];
}

registry.category("actions").add("fm_crm_dashboard", FmCrmDashboard);
