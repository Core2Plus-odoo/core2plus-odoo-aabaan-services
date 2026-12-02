# -*- coding: utf-8 -*-
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestFmStageArchive(TransactionCase):

    def test_fm_stage_cannot_be_archived(self):
        stage = self.env.ref("fm_fsm.fsm_stage_assigned")
        task = self.env["project.task"].create({
            "name": "Job", "project_id": self.env.ref("fm_fsm.fsm_project_fm").id,
            "stage_id": stage.id,
        })
        with self.assertRaises(UserError):
            stage.action_archive()
        self.assertTrue(stage.active)
        self.assertTrue(task.active)

    def test_other_stage_can_still_be_archived(self):
        stage = self.env["project.task.type"].create({"name": "Mine"})
        stage.action_archive()
        self.assertFalse(stage.active)
