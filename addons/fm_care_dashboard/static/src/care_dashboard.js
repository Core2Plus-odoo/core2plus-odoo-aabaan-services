/** @odoo-module **/
import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

import { FmCommandCentre } from "@fm_command_centre/dashboard";

/** Customer Care Dashboard — "Customer Care at a glance". Same look and
 *  helpers as the CEO Dashboard; reads Helpdesk via fm.cc.care.dashboard. */
export class FmCareDashboard extends Component {
    static template = "fm_care_dashboard.CareDashboard";
    static props = { "*": true };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ data: null, error: null, loading: false, month: false, team: false, branch: false });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.loading = true;
        this.state.error = null;
        try {
            const data = await this.orm.call("fm.care.dashboard", "get_data", [
                this.state.month, this.state.team || false, this.state.branch || false,
            ]);
            this.state.data = data;
            this.state.month = data.month;
        } catch (error) {
            this.state.error = String((error && (error.data?.message || error.message)) || error);
        } finally {
            this.state.loading = false;
        }
    }

    shiftMonth(step) {
        const [y, m] = this.state.month.split("-").map(Number);
        const d = new Date(y, m - 1 + step, 1);
        this.state.month = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
        this.load();
    }

    onFilter(key, ev) {
        this.state[key] = parseInt(ev.target.value) || false;
        this.load();
    }

    print() {
        window.print();
    }

    /** green / amber / red pill under each headline card */
    pill(kind, text) {
        return { cls: `o_cc_pill_${kind}`, text };
    }

    get cardPills() {
        const c = this.state.data.cards;
        const p = [];
        // 1 requests: fewer is better
        if (c.asked_delta === null) p.push(this.pill("muted", `No ${this.state.data.prev_month_label} figure to compare`));
        else if (c.asked_delta <= 10) p.push(this.pill("good", `Normal: ${Math.abs(c.asked_delta)}% ${c.asked_delta <= 0 ? "fewer" : "more"} than ${this.state.data.prev_month_label}`));
        else p.push(this.pill("watch", `Watch: ${c.asked_delta}% more than ${this.state.data.prev_month_label}`));
        // 2 fixed
        if (c.fixed_pct === null) p.push(this.pill("muted", "Nothing asked yet"));
        else p.push(c.fixed_pct >= 85 ? this.pill("good", "Good") : c.fixed_pct >= 70 ? this.pill("watch", "Watch") : this.pill("bad", "Behind"));
        // 3 waiting
        if (c.waiting_change > 0) p.push(this.pill("watch", `Watch: ${c.waiting_change} more than at the start of the month`));
        else p.push(this.pill("good", c.waiting_change < 0 ? `${-c.waiting_change} fewer than at the start of the month` : "Same as the start of the month"));
        // 4 happy
        if (c.happy_pct === null) p.push(this.pill("muted", "No ratings yet"));
        else p.push(c.happy_pct >= 85 ? this.pill("good", "Very good") : c.happy_pct >= 70 ? this.pill("watch", "Watch") : this.pill("bad", "Needs help"));
        // 5 first-time fix
        if (c.first_fix === null) p.push(this.pill("muted", `Goal is ${c.goal_first_fix}%`));
        else p.push(c.first_fix >= c.goal_first_fix ? this.pill("good", `On goal (${c.goal_first_fix}%)`) : this.pill("watch", `Watch: goal is ${c.goal_first_fix}%`));
        return p;
    }

    cardTone(i) {
        const t = this.cardPills[i].cls;
        return t.includes("watch") ? "o_cc_card_watch" : t.includes("bad") ? "o_cc_card_bad" : t.includes("muted") ? "o_cc_card_muted" : "o_cc_card_good";
    }

    /** requests vs fixed, last 12 months */
    chart() {
        const ms = this.state.data.months;
        const W = 560, H = 240, L = 8, R = 8, T = 22, B = 26;
        const top = Math.max(4, ...ms.map((m) => Math.max(m.asked, m.fixed))) * 1.1;
        const slot = (W - L - R) / ms.length;
        const bw = Math.min(16, slot * 0.36);
        const y = (v) => T + (H - T - B) * (1 - v / top);
        const grid = [0.25, 0.5, 0.75].map((f) => y(top * f));
        return {
            W, H, base: y(0), grid, bw,
            bars: ms.map((m, i) => {
                const cx = L + slot * i + slot / 2;
                return {
                    cx, label: m.label, last: i === ms.length - 1,
                    ax: cx - bw - 1, ay: y(m.asked), ah: y(0) - y(m.asked), a: m.asked,
                    fx: cx + 1, fy: y(m.fixed), fh: y(0) - y(m.fixed), f: m.fixed,
                };
            }),
        };
    }

    hours(h) {
        if (h === null || h === undefined) return "—";
        return h < 1 ? `${Math.round(h * 60)} min` : `${h} hrs`;
    }

    minutes(m) {
        if (m === null || m === undefined) return "—";
        return m >= 120 ? `${(m / 60).toFixed(1)} hrs` : `${m} min`;
    }

    srcClass(i) {
        return ["o_cc_src_0", "o_cc_src_1", "o_cc_src_2", "o_cc_src_3", "o_cc_src_4"][i] || "o_cc_src_4";
    }
}

for (const name of ["k", "aed", "num", "pct", "width", "open", "delta"]) {
    FmCareDashboard.prototype[name] = FmCommandCentre.prototype[name];
}

registry.category("actions").add("fm_care_dashboard", FmCareDashboard);
