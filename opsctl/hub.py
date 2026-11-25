"""Hub client over the ops-hub CLI (stub: built in step 6)."""


class HubError(Exception):
    pass


class Unreachable(HubError):
    pass


class LeaseLost(HubError):
    pass


class CliHub:
    def __init__(self, cli="ops-hub", env=None, outbox=None):
        pass
