/** @odoo-module **/
import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

import { FmCommandCentre } from "@fm_command_centre/dashboard";

/** Sales Team Dashboard — "One Team, One Target". Same look and helpers as
 *  the CEO Dashboard; its own data provider (fm.cc.sales.dashboard). */
export class FmSalesDashboard extends Component {
    static template = "fm_command_centre.SalesDashboard";
    static props = { "*": true };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({
            data: null, error: null, loading: false,
            month: false, includeDraft: true, team: false, user: false, branch: false,
            section: "overview",
        });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.loading = true;
        this.state.error = null;
        try {
            const data = await this.orm.call("fm.cc.sales.dashboard", "get_data", [
                this.state.month, this.state.includeDraft,
                this.state.team || false, this.state.user || false, this.state.branch || false,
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
        const [y, m] = this.state.month.split("-").map(Number);
        const d = new Date(y, m - 1 + step, 1);
        this.state.month = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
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
}

for (const name of ["k", "aed", "num", "amt", "pct", "signed", "width", "niceStep", "open", "maxOf", "delta"]) {
    FmSalesDashboard.prototype[name] = FmCommandCentre.prototype[name];
}

registry.category("actions").add("fm_sales_dashboard", FmSalesDashboard);
