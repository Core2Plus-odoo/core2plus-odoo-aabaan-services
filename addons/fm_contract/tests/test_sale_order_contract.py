# -*- coding: utf-8 -*-
"""A contract is a sale order.

These tests hold the two design rules the layer rests on:

* an ordinary quotation must be unaffected by the FM fields, and
* confirming the order is what makes the contract live.

Both are easy to break later without noticing, because neither shows up
until someone tries to save a quotation that has nothing to do with
facility management.
"""
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSaleOrderContract(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({"name": "FM Contract Order Test"})
        cls.product = cls.env["product.product"].create({
            "name": "Quarterly Pest Control Visit",
            "type": "service",
            "list_price": 500.0,
        })

    def _order_vals(self, **extra):
        vals = {
            "partner_id": self.partner.id,
            "order_line": [(0, 0, {
                "product_id": self.product.id,
                "product_uom_qty": 1,
                "price_unit": 500.0,
            })],
        }
        vals.update(extra)
        return vals

    # ------------------------------------------------------------------
    # An ordinary quotation is untouched
    # ------------------------------------------------------------------
    def test_a_plain_quotation_still_saves(self):
        """Nothing on this layer is required at column level, because most
        orders in this database are not contracts and never will be."""
        order = self.env["sale.order"].create(self._order_vals())
        self.assertFalse(order.is_fm_contract)
        self.assertFalse(order.fm_contract_number)
        self.assertFalse(order.fm_lifecycle)

    def test_a_plain_quotation_burns_no_contract_number(self):
        """Contract numbers are handed out when an order becomes a
        contract. A quotation that takes one leaves a gap in the customer's
        contract numbering that nothing explains."""
        order = self.env["sale.order"].create(self._order_vals())
        self.assertFalse(order.fm_contract_number)

    def test_confirming_a_plain_quotation_leaves_the_lifecycle_empty(self):
        order = self.env["sale.order"].create(self._order_vals())
        order.action_confirm()
        self.assertFalse(order.fm_lifecycle)

    # ------------------------------------------------------------------
    # A contract
    # ------------------------------------------------------------------
    def test_flagging_an_order_assigns_a_contract_number(self):
        order = self.env["sale.order"].create(self._order_vals(is_fm_contract=True))
        self.assertTrue(order.fm_contract_number)

    def test_flagging_an_existing_order_assigns_a_contract_number(self):
        """The flag can be ticked after the fact, on an order that was
        raised as an ordinary quotation and then became a contract."""
        order = self.env["sale.order"].create(self._order_vals())
        self.assertFalse(order.fm_contract_number)
        order.is_fm_contract = True
        self.assertTrue(order.fm_contract_number)

    def test_contract_numbers_are_not_reissued(self):
        """Writing the flag again must not hand out a second number."""
        order = self.env["sale.order"].create(self._order_vals(is_fm_contract=True))
        first = order.fm_contract_number
        order.write({"is_fm_contract": True})
        self.assertEqual(order.fm_contract_number, first)

    def test_confirming_the_order_activates_the_contract(self):
        """One action, one meaning: the customer agreed, so the order is
        confirmed and the contract starts. There is no window where the
        order is confirmed and the contract is not."""
        order = self.env["sale.order"].create(self._order_vals(is_fm_contract=True))
        self.assertFalse(order.fm_lifecycle)
        order.action_confirm()
        self.assertEqual(order.fm_lifecycle, "active")

    def test_confirming_does_not_reset_a_moved_contract(self):
        """A contract already moved on (terminated, in renewal) is not
        dragged back to Active by a later confirm."""
        order = self.env["sale.order"].create(self._order_vals(is_fm_contract=True))
        order.action_confirm()
        order.action_fm_terminate()
        order.action_confirm()
        self.assertEqual(order.fm_lifecycle, "terminated")

    def test_lifecycle_buttons_refuse_non_contracts(self):
        """An ordinary quotation has no contract stage to move, and saying
        so beats silently stamping one on it."""
        order = self.env["sale.order"].create(self._order_vals())
        with self.assertRaises(UserError):
            order.action_fm_terminate()

    # ------------------------------------------------------------------
    # Term and commercials
    # ------------------------------------------------------------------
    def test_tcv_is_the_order_total_including_vat(self):
        order = self.env["sale.order"].create(self._order_vals(
            is_fm_contract=True,
            fm_start_date="2026-01-01",
            fm_end_date="2027-12-31",
        ))
        self.assertEqual(order.fm_tcv, order.amount_total)

    def test_tcv_follows_the_order_lines(self):
        order = self.env["sale.order"].create(self._order_vals(is_fm_contract=True))
        product = self.env["product.product"].create({"name": "TCV line", "type": "service"})
        order.write({"order_line": [(0, 0, {
            "product_id": product.id, "product_uom_qty": 2, "price_unit": 500.0})]})
        self.assertEqual(order.fm_tcv, order.amount_total)
        self.assertTrue(order.fm_tcv >= 1000.0)
        order.order_line[-1:].price_unit = 750.0
        self.assertEqual(order.fm_tcv, order.amount_total)

    # ------------------------------------------------------------------
    # SLA rules and penalties hang off the order
    # ------------------------------------------------------------------
    def test_sla_rules_attach_to_the_order(self):
        order = self.env["sale.order"].create(self._order_vals(is_fm_contract=True))
        rule = self.env["fm.sla.rule"].create({
            "order_id": order.id,
            "name": "P1 response",
            "severity": "p1_critical",
            "response_target_minutes": 60,
            "resolution_target_minutes": 240,
        })
        self.assertIn(rule, order.fm_sla_rule_ids)
        self.assertEqual(rule.currency_id, order.currency_id)

    def test_penalty_clauses_attach_to_the_order(self):
        order = self.env["sale.order"].create(self._order_vals(is_fm_contract=True))
        penalty = self.env["fm.contract.penalty"].create({
            "order_id": order.id,
            "name": "SLA breach credit",
            "amount": 250.0,
        })
        self.assertIn(penalty, order.fm_penalty_clause_ids)
        self.assertEqual(penalty.currency_id, order.currency_id)

    # ------------------------------------------------------------------
    # Printed agreement wording
    # ------------------------------------------------------------------
    def test_a_new_contract_starts_with_editable_wording(self):
        """There is always visible, editable text in the form from the
        moment the order exists, not only after a template is picked."""
        order = self.env["sale.order"].create(self._order_vals(is_fm_contract=True))
        self.assertTrue(order.quotation_intro_text)
        self.assertTrue(order.scope_method_text)
        self.assertTrue(order.service_text)
        self.assertTrue(order.schedule_text)
        self.assertTrue(order.exclusions_text)

    def test_switching_template_never_leaves_the_previous_wording(self):
        """The rule that was once a bug: every wording field is reset to the
        new template's value or the generic default, never left holding the
        previous template's text."""
        template_a = self.env["fm.contract.agreement.template"].create({
            "name": "Template A",
            "service_line": "pest",
            "schedule_text": "Wording that belongs to template A only.",
        })
        template_b = self.env["fm.contract.agreement.template"].create({
            "name": "Template B",
            "service_line": "termite",
        })
        order = self.env["sale.order"].new(self._order_vals(is_fm_contract=True))
        order.agreement_template_id = template_a
        order._onchange_agreement_template_id()
        self.assertEqual(order.schedule_text, "Wording that belongs to template A only.")
        order.agreement_template_id = template_b
        order._onchange_agreement_template_id()
        self.assertNotIn("template A", order.schedule_text)

    # ------------------------------------------------------------------
    # An AMC written in Sales must reach the FM app
    # ------------------------------------------------------------------
    def test_a_contract_service_product_makes_the_order_a_contract(self):
        """The business writes its AMCs in Sales. If the tick is left to
        whoever raised the quotation, an agreed contract is invisible to
        Operations — no schedule, no renewal, nothing in FM."""
        amc = self.env["product.product"].create({
            "name": "AMC — Pest Control",
            "type": "service",
            "list_price": 6000.0,
            "fm_is_contract_service": True,
        })
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id,
            "order_line": [(0, 0, {"product_id": amc.id, "product_uom_qty": 1})],
        })
        self.assertFalse(order.is_fm_contract)
        order.action_confirm()
        self.assertTrue(order.is_fm_contract)
        self.assertTrue(order.fm_contract_number)
        self.assertEqual(order.fm_lifecycle, "active")

    def test_a_recognised_contract_gets_a_usable_term(self):
        """A contract with no term generates no visits, so one is derived
        and said out loud instead of left blank."""
        amc = self.env["product.product"].create({
            "name": "AMC — HVAC",
            "type": "service",
            "fm_is_contract_service": True,
        })
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id,
            "order_line": [(0, 0, {"product_id": amc.id, "product_uom_qty": 1})],
        })
        order.action_confirm()
        self.assertTrue(order.fm_start_date)
        self.assertTrue(order.fm_end_date)
        self.assertGreater(order.fm_end_date, order.fm_start_date)

    def test_fm_fields_alone_make_the_order_a_contract(self):
        """Someone who filled in the FM term and service line plainly meant
        this to be a contract, whatever the products say."""
        order = self.env["sale.order"].create(self._order_vals(
            fm_start_date="2026-01-01", fm_end_date="2026-12-31",
        ))
        order.action_confirm()
        self.assertTrue(order.is_fm_contract)

    def test_an_ordinary_sale_is_not_recognised(self):
        """The whole point of signals is that an order showing none of them
        stays an ordinary sale."""
        order = self.env["sale.order"].create(self._order_vals())
        order.action_confirm()
        self.assertFalse(order.is_fm_contract)
        self.assertFalse(order.fm_contract_number)

    # ------------------------------------------------------------------
    # Duration follows a hand-typed Contract End
    # ------------------------------------------------------------------
    def test_duration_from_dates(self):
        from datetime import date
        from odoo.addons.fm_contract.models.sale_order import duration_from_dates
        d = duration_from_dates
        self.assertEqual(d(date(2027, 1, 1), date(2029, 12, 31)), (3, "year"))
        self.assertEqual(d(date(2026, 10, 14), date(2027, 10, 13)), (1, "year"))
        self.assertEqual(d(date(2026, 7, 1), date(2028, 1, 1)), (18, "month"))
        self.assertEqual(d(date(2026, 1, 1), date(2026, 3, 31)), (3, "month"))
        self.assertEqual(d(date(2026, 1, 1), date(2026, 3, 1)), (2, "month"))
        self.assertEqual(d(date(2026, 11, 1), date(2027, 12, 31)), (14, "month"))
        self.assertEqual(d(date(2026, 4, 15), date(2027, 4, 15)), (1, "year"))
        self.assertEqual(d(date(2026, 8, 1), date(2028, 7, 13)), (23, "month"))
        self.assertEqual(d(date(2026, 1, 1), date(2026, 1, 14)), (2, "week"))
        self.assertEqual(d(date(2026, 1, 1), date(2026, 1, 10)), (10, "day"))
        self.assertIsNone(d(date(2027, 1, 1), date(2026, 1, 1)))
        self.assertIsNone(d(False, date(2026, 1, 1)))

    def _contract_form(self):
        from odoo.tests import Form
        form = Form(self.env["sale.order"])
        form.partner_id = self.partner
        form.is_fm_contract = True
        return form

    def test_typing_the_end_date_sets_the_duration(self):
        from datetime import date
        # the onchanges are what is tested, so the form is not saved
        form = self._contract_form()
        form.fm_start_date = date(2026, 7, 1)
        form.fm_end_date = date(2028, 1, 1)
        self.assertEqual((form.fm_duration, form.fm_duration_unit), (18, "month"))
        # the end date the user typed is kept
        self.assertEqual(form.fm_end_date, date(2028, 1, 1))
        self.assertEqual(form.fm_days_to_renewal,
                         (date(2028, 1, 1) - date.today()).days)
        form.fm_end_date = date(2029, 12, 31)
        self.assertEqual((form.fm_duration, form.fm_duration_unit), (42, "month"))

    def test_moving_the_start_moves_the_end(self):
        from datetime import date
        form = self._contract_form()
        form.fm_start_date = date(2026, 7, 1)
        form.fm_end_date = date(2028, 1, 1)
        form.fm_start_date = date(2026, 8, 1)
        self.assertEqual(form.fm_end_date, date(2028, 1, 31))
        self.assertEqual((form.fm_duration, form.fm_duration_unit), (18, "month"))

    def test_a_typed_end_survives_saving(self):
        from datetime import date
        order = self.env["sale.order"].create(self._order_vals(
            is_fm_contract=True, fm_start_date="2026-07-01",
            fm_duration=18, fm_duration_unit="month", fm_end_date="2028-01-01"))
        self.assertEqual(order.fm_end_date, date(2028, 1, 1))
        order.fm_duration = 2
        order.fm_duration_unit = "year"
        self.assertEqual(order.fm_end_date, date(2028, 6, 30))

    def test_duration_reads_in_years_and_months(self):
        from odoo.addons.fm_contract.models.sale_order import format_duration
        self.assertEqual(format_duration(18, "month"), "1 Year 6 Months")
        self.assertEqual(format_duration(13, "month"), "1 Year 1 Month")
        self.assertEqual(format_duration(24, "month"), "2 Years")
        self.assertEqual(format_duration(3, "year"), "3 Years")
        self.assertEqual(format_duration(1, "year"), "1 Year")
        self.assertEqual(format_duration(6, "month"), "6 Months")
        self.assertEqual(format_duration(2, "week"), "2 Weeks")
        self.assertEqual(format_duration(1, "day"), "1 Day")
        self.assertEqual(format_duration(0, "month"), "")
        order = self.env["sale.order"].create(self._order_vals(
            is_fm_contract=True, fm_start_date="2026-07-01", fm_end_date="2028-01-01",
            fm_duration=18, fm_duration_unit="month"))
        self.assertEqual(order.fm_duration_display, "1 Year 6 Months")
