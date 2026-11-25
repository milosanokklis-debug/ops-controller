"""Hub stand-in for --job-file: no network. Questions go to stdin/stdout, the result to a local file."""
import json
import os
import time


class LocalHub:
    def __init__(self, state_dir, stdin, out):
        self.state_dir, self.stdin, self.out = state_dir, stdin, out
        self.questions = []
        self.unanswered = []

    def say(self, line):
        self.out.write(line + "\n")
        self.out.flush()

    def report(self, job_id, note, state=None):
        self.say("report: %s%s" % (note, " (%s)" % state if state else ""))

    def ask(self, job_id, text):
        self.say("QUESTION: %s" % text)
        self.say("answer> ")
        line = self.stdin.readline()
        if not line.strip():
            self.unanswered.append(text)
            return
        self.questions.append({"id": "local-%d" % (len(self.questions) + 1), "job_id": job_id, "text": text,
                               "answer": line.strip()})

    def renew(self, job_id):
        return {"id": job_id, "questions": list(self.questions)}

    def complete(self, job_id, result, pr_url=None, note=None):
        d = os.path.join(self.state_dir, "results")
        os.makedirs(d, mode=0o700, exist_ok=True)
        rec = {"job_id": job_id, "result": result, "pr_url": pr_url, "note": note,
               "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        with open(os.path.join(d, "%s.json" % job_id), "w") as f:
            json.dump(rec, f, indent=1)
        self.say("result: %s%s%s" % (result, " " + pr_url if pr_url else "", " (%s)" % note if note else ""))
