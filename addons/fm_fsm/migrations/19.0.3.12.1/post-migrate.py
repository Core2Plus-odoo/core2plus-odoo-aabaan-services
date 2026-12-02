# -*- coding: utf-8 -*-
"""Bring back the FM job stages that were archived, and their jobs.

Archiving a stage archives every task in it (project.task.type.write).
The Assigned stage was archived on 1 Dec 2026, which archived 6,789
contract jobs in one go: contracts showed Visits 0 with no Create Job
button, although their chatter said the jobs were created.

Only the tasks archived in the same write as their stage are restored
(write_date equal to the stage's), so a job somebody archived on its own,
before or after, stays archived. From this version the stages cannot be
archived again (ProjectTaskType.write).
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {"active_test": False})
    stage_ids = env["ir.model.data"].search([
        ("module", "=", "fm_fsm"), ("model", "=", "project.task.type"),
    ]).mapped("res_id")
    for stage in env["project.task.type"].browse(stage_ids).exists().filtered(lambda s: not s.active):
        cr.execute("""
            UPDATE project_task SET active = true
             WHERE stage_id = %s AND active IS NOT TRUE AND write_date = %s
        """, (stage.id, stage.write_date))
        restored = cr.rowcount
        cr.execute("UPDATE project_task_type SET active = true WHERE id = %s", (stage.id,))
        _logger.info("fm_fsm: stage %s (%s) unarchived, %s job(s) restored",
                     stage.id, stage.name, restored)
    env.invalidate_all()
