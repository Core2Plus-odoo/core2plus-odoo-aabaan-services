# -*- coding: utf-8 -*-
import logging

from . import models
from . import controllers

_logger = logging.getLogger(__name__)


def _post_init(env):
    """First install only: one channel per lead source, all switched off.

    Done here and not in a data file on purpose. A channel is something the
    client edits and may delete, and a noupdate record whose xmlid is gone is
    created again on the next upgrade, straight into the
    unique(code, company) constraint: a failed registry load.

    Only when the company is not a guess. There is no user at install, so
    "the current company" is OdooBot's: in a database shared with another
    business, that is the other business.
    """
    Channel = env['lead.hub.channel']
    company = Channel._install_company()
    if company:
        Channel._add_standard_channels(company)
    else:
        _logger.info(
            'aabaan_lead_hub: the real-estate sales team has no company and the database has several, '
            'so no channel was created. Add them from Lead Hub > Add standard channels, '
            'working in the real-estate company.')
    # The Graph API version used to read Lead Ads. A parameter, so it can be
    # raised when Meta retires a version without touching the code.
    ICP = env['ir.config_parameter'].sudo()
    if not ICP.get_param('aabaan_lead_hub.graph_version'):
        ICP.set_param('aabaan_lead_hub.graph_version', 'v27.0')
