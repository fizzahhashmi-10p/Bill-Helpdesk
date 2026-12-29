"""Errors whose message is safe and useful to show to helpdesk staff."""


class HelpdeskError(Exception):
    """Base class for expected failures."""


class ConfigError(HelpdeskError):
    """A setting is missing or invalid."""


class BillImageError(HelpdeskError):
    """The file can't be used as a bill image."""


class ModelError(HelpdeskError):
    """The model call failed or returned something unusable."""


class TicketError(HelpdeskError):
    """A ticket couldn't be sent."""
