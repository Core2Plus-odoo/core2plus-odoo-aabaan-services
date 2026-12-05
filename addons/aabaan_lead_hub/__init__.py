# -*- coding: utf-8 -*-
from . import models
from . import controllers


def _post_init(env):
    """First install only: one channel per lead source, all switched off.

    Done here and not in a data file on purpose. A channel is something the
    client edits and may delete, and a noupdate record whose xmlid is gone is
    created again on the next upgrade, straight into the
    unique(code, company) constraint: a failed registry load.
    """
    env['lead.hub.channel']._add_standard_channels()
    # The Graph API version used to read Lead Ads. A parameter, so it can be
    # raised when Meta retires a version without touching the code.
    ICP = env['ir.config_parameter'].sudo()
    if not ICP.get_param('aabaan_lead_hub.graph_version'):
        ICP.set_param('aabaan_lead_hub.graph_version', 'v27.0')
