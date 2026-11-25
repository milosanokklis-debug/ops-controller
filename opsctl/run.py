"""One job run: the headless controller, its parts, and when the run is alive (stub: built in step 4)."""


class Run:
    def __init__(self, job, kit_root, runs_dir, launcher, hub, env=None, sh=None, killpg=None, pid_alive=None,
                 grace=120, new_sid=None):
        self.job = job
        self.outcome = None
        self.waiting_answer = False
        self.controller_name = None

    def start(self, now): raise NotImplementedError
    def tick(self, now): raise NotImplementedError
    def alive(self, now): raise NotImplementedError
    def feed_answers(self, questions): raise NotImplementedError
    def stop(self, reason): raise NotImplementedError
    def state(self): raise NotImplementedError
