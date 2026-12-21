# -*- coding: utf-8 -*-
"""Bring each order's Duration in line with its Contract Start and End.

Durations are now read in months and years (19.0.4.16.3 used days when
the end was not on a month boundary, e.g. "550 Day"). As before, the end
date used to be editable without the Duration following it, so
some orders say "1 Year" for a three-year term, and some carry a month
count under the Year unit ("12 Year"). The dates are what the contract,
its visits and the dashboards run on, so they stay as they are; only the
Duration shown next to them is corrected. Written in SQL so the end-date
compute does not run.
"""
import logging

from odoo.addons.fm_contract.models.sale_order import duration_from_dates

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute("""
        SELECT id, fm_start_date, fm_end_date, fm_duration, fm_duration_unit
          FROM sale_order
         WHERE fm_start_date IS NOT NULL AND fm_end_date IS NOT NULL
    """)
    fixed = []
    for order_id, start, end, count, unit in cr.fetchall():
        duration = duration_from_dates(start, end)
        if duration and duration != (count, unit):
            cr.execute(
                "UPDATE sale_order SET fm_duration = %s, fm_duration_unit = %s WHERE id = %s",
                (duration[0], duration[1], order_id))
            fixed.append(order_id)
    _logger.info("fm_contract: Duration matched to the contract dates on %s order(s): %s",
                 len(fixed), fixed)
