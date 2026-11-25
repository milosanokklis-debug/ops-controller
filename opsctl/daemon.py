"""The queue loop (stub: built in step 8)."""


class Daemon:
    def __init__(self, hub, make_run, state_dir, disk_free=None, poll=30, beat=60):
        self.run = None

    def tick(self, now):
        raise NotImplementedError
