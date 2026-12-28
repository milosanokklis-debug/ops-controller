#!/usr/bin/env python3
"""The full trial of fast fixes: the real commands and the listener's real merge code, on real GitHub, against a hub that
runs here (wrangler dev, local D1, one seeded AI-managed project). It never talks to the live hub.

Usage: trial_fast_fix.py --repo <owner>/fast-fix-trial-2 --hub <ops-hub checkout, npm ci done> [--hub-only]
Run A: a fast fix is merged and made permanent. Run B: one is merged and undone. A red PR stays open. The
rules GitHub applies to main are read; a direct push is not tried. The repo needs a `verify` check on pull requests, red when
a .txt file holds the word "broken", and a ruleset on main that requires a PR and that check. About 6 minutes. --hub-only: start and seed the hub, read the project, stop.
"""
import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from opsctl import config, jobcli  # noqa: E402 (needs the path above)
from opsctl.hub import CliHub, HubError  # noqa: E402
from opsctl.listen.fast_fix import FLAG  # noqa: E402
from opsctl.listener import Listener  # noqa: E402

ROUND = 8       # seconds between two passes of the listener's merge code
STEP = 700      # what the listener's clock moves in a pass, so that every PR is due again
PATIENCE = 420  # seconds one stage may take
JOBS = ("trial-a", "trial-b", "trial-red")


def run(argv, cwd=None, env=None, ok=True):
    p = subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
    if ok and p.returncode != 0:
        raise SystemExit("%s: exit %d\n%s%s" % (" ".join(argv), p.returncode, p.stdout, p.stderr))
    return p


def check(name, ok, detail=""):
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, ": " + detail if detail else ""), flush=True)
    if not ok:
        raise SystemExit(1)


class LocalHub:
    """ops-hub's worker on this machine with its own D1 file, this trial's device, project and jobs."""

    def __init__(self, checkout, tmp, repo):
        self.checkout, self.tmp = checkout, tmp
        self.data = os.path.join(tmp, "d1")
        home = os.path.join(tmp, "hub-config")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.url = "http://127.0.0.1:%d" % self.port
        self.cli = os.path.join(tmp, "ops-hub")  # the installed client with this trial's key and the local url only
        with open(self.cli, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\nexport XDG_CONFIG_HOME='%s' OPS_HUB_KEY_STORE=file OPS_HUB_URL='%s' OPS_HUB_DEVICE_ID=trial\n"
                    "exec '%s' \"$@\"\n" % (home, self.url, shutil.which(config.hub_cli({"PATH": os.environ["PATH"]}))))
        os.chmod(self.cli, 0o700)
        key = run([self.cli, "keygen"]).stdout.split("public key: ")[1].split()[0]
        self._wrangler("d1", "migrations", "apply", "ops-hub")
        sql = os.path.join(tmp, "seed.sql")
        now = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
        with open(sql, "w", encoding="utf-8") as f:
            f.write("INSERT INTO devices (id, name, lane, public_key, created_at) VALUES ('trial', 'trial', 'personal', '%s', '%s');\n"
                    % (key, now))
            f.write("INSERT INTO projects (id, lane, title, proposal, drive, state, mode, repos, idempotency_key, created_by, created_at, "
                    "updated_at) VALUES ('trial', 'personal', 'Fast fix trial', 'p', 'auto', 'active', 'managed', '%s', 'trial', "
                    "'person:trial', '%s', '%s');\n" % (json.dumps([repo]), now, now))
            for j in JOBS:
                f.write("INSERT INTO jobs (id, lane, repo, path, title, prompt, idempotency_key, state, created_at, updated_at, flow, "
                        "project_id, project_role) VALUES ('%s', 'personal', '%s', '.', '%s', 'p', '%s', 'building', '%s', '%s', 'v3', "
                        "'trial', 'change');\n" % (j, repo, j, j, now, now))
        self._wrangler("d1", "execute", "ops-hub", "--file", sql)

    def _wrangler(self, *args):
        run(["npx", "wrangler", *args, "--local", "--persist-to", self.data], cwd=self.checkout, env=dict(os.environ, CI="1"))

    def __enter__(self):
        self.log = open(os.path.join(self.tmp, "hub.log"), "w", encoding="utf-8")
        self.p = subprocess.Popen(["npx", "wrangler", "dev", "--local", "--port", str(self.port), "--persist-to", self.data],
                                  cwd=self.checkout, env=dict(os.environ, CI="1"), stdin=subprocess.DEVNULL, stdout=self.log,
                                  stderr=subprocess.STDOUT, start_new_session=True)
        for _ in range(60):
            if run([self.cli, "health"], ok=False).returncode == 0:
                return self
            time.sleep(1)
        self.__exit__()
        with open(self.log.name, encoding="utf-8") as f:
            raise SystemExit("the local hub did not start:\n" + f.read()[-3000:])

    def __exit__(self, *_):
        os.killpg(self.p.pid, signal.SIGTERM)
        self.p.wait(timeout=30)
        self.log.close()


class Trial:
    def __init__(self, repo, hub, tmp):
        self.repo, self.tmp, self.stamp = repo, tmp, time.strftime("%m%d-%H%M%S")
        self.env = dict(os.environ, OPS_HUB_CLI=hub.cli, OPSCTL_ROLE="devops", OPSCTL_STATE_DIR=os.path.join(tmp, "state"))
        self.hub = CliHub(cli=hub.cli, env=dict(os.environ))
        self.clock = time.time()
        self.listener = Listener(self.hub, None, os.path.join(tmp, "listener"), "personal", self.env, None,
                                 gh=lambda repo, argv: jobcli._gh(argv), log=lambda m: print("  listener: " + m, flush=True))

    def passes(self):
        """One poll of the listener, only the parts a fast fix needs: the project read and the merge pass."""
        self.clock += STEP
        self.listener._scribe_projects(self.clock)
        self.listener._fast_fix_pass(self.clock)

    def records(self):
        return {f["job_id"]: f for f in self.hub.get_project("trial")["fast_fixes"]}

    def until(self, name, done):
        end = time.time() + PATIENCE
        while True:
            self.passes()
            records = self.records()
            if done(records):
                return records
            if time.time() >= end:
                check(name, False, "not within %d s" % PATIENCE)
            time.sleep(ROUND)

    def clone(self, topic, files):
        """A fresh clone on devops/<topic> with one commit that writes files."""
        d = os.path.join(self.tmp, topic)
        run(["git", "clone", "-q", "https://github.com/%s.git" % self.repo, d])
        run(["git", "switch", "-q", "-c", "devops/%s-%s" % (topic, self.stamp)], cwd=d)
        for name, text in files.items():
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(text)
        run(["git", "add", "-A"], cwd=d)
        run(["git", "commit", "-q", "-m", "trial: %s" % topic], cwd=d)
        return d

    def command(self, job, *args):
        p = run([os.path.join(HERE, "bin", "opsctl"), "job", "fast-fix", *args], env=dict(self.env, OPSCTL_JOB_ID=job))
        print("$ opsctl job fast-fix %s\n  %s" % (" ".join(args[:1]), p.stdout.strip().replace("\n", "\n  ")), flush=True)

    def on_main(self, name):
        p = run(["gh", "api", "-H", "Accept: application/vnd.github.raw+json", "repos/%s/contents/%s?ref=main" % (self.repo, name)])
        return p.stdout

    def view(self, pr):
        return json.loads(run(["gh", "pr", "view", pr, "--json", "state,statusCheckRollup"]).stdout)

    def api(self, path):
        return json.loads(run(["gh", "api", "repos/%s/%s" % (self.repo, path)]).stdout)

    def main_rules(self):
        """Whether one active ruleset without bypass makes main need a PR and the verify check, and what was read."""
        by_set = {}
        for r in self.api("rules/branches/main"):
            by_set.setdefault(r["ruleset_id"], {})[r["type"]] = r.get("parameters") or {}
        for rid, rules in by_set.items():
            s = self.api("rulesets/%s" % rid)
            checks = [c["context"] for c in rules.get("required_status_checks", {}).get("required_status_checks", [])]
            # GitHub leaves bypass_actors out for a reader who may not see them: that is no proof
            if s["enforcement"] == "active" and s.get("bypass_actors") == [] and "pull_request" in rules and "verify" in checks:
                return True, "ruleset %s: active, %s, checks %s, no bypass; no push was tried" % (rid, ", ".join(sorted(rules)), checks)
        return False, "rules on main: %s" % by_set

    def go(self):
        check("main requires a PR and verify", *self.main_rules())
        old = self.on_main("greeting.txt")
        opened = {"trial-a": {"a.txt": "fast %s\n" % self.stamp}, "trial-b": {"greeting.txt": "wrong %s\n" % self.stamp},
                  "trial-red": {"red.txt": "broken %s\n" % self.stamp}}
        for job, files in opened.items():
            self.command(job, "open", "--dir", self.clone(job, files), "--title", "trial: %s %s" % (job, self.stamp),
                         "--reason", "trial of the fast fix (%s)" % job)
        a_b = JOBS[:2]
        r = self.until("both fast PRs merge", lambda r: all(r[j]["state"] == "merged" for j in a_b))
        check("run A: the fast PR is merged and the record is merged", self.view(r["trial-a"]["fast_pr"])["state"] == "MERGED",
              r["trial-a"]["fast_pr"])
        check("run B: the fast PR is merged", self.on_main("greeting.txt") != old, r["trial-b"]["fast_pr"])
        flags = [f for f in self.hub.job("trial-a")["flags"] if f["kind"] == "devops" and f["reason"].startswith(FLAG)]
        check("run A: a devops flag asks for the permanent PR", len(flags) == 1)
        self.command("trial-a", "permanent", "--id", r["trial-a"]["id"], "--title", "trial: permanent %s" % self.stamp, "--dir",
                     self.clone("permanent", {"a.txt": "permanent %s\n" % self.stamp}))
        self.command("trial-b", "undo", "--id", r["trial-b"]["id"], "--reason", "trial of the undo")
        r = self.until("the permanent and the undo PR merge",
                       lambda r: (r["trial-a"]["state"], r["trial-b"]["state"]) == ("closed", "undone"))
        check("run A: the permanent PR is merged and the record is closed", self.on_main("a.txt").startswith("permanent"),
              r["trial-a"]["permanent_pr"])
        check("run B: the revert PR is merged, the record is undone and the file is back", self.on_main("greeting.txt") == old,
              r["trial-b"]["undo_pr"])
        red = r["trial-red"]["fast_pr"]
        self.until("the red check ends", lambda r: any(c.get("conclusion") == "FAILURE" for c in self.view(red)["statusCheckRollup"]))
        self.passes()
        self.passes()
        check("the red PR is not merged", (self.view(red)["state"], self.records()["trial-red"]["state"]) == ("OPEN", "open"), red)
        run(["gh", "pr", "close", red, "--comment", "The trial is over."])


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--repo", required=True)
    a.add_argument("--hub", default=json.loads(os.environ.get("OPSCTL_WORKTREES") or "{}").get("milosanokklis-debug/ops-hub"),
                   help="default: the job's own ops-hub worktree")
    a.add_argument("--hub-only", action="store_true")
    args = a.parse_args()
    if not args.hub:
        a.error("--hub is needed outside a hub job")
    with tempfile.TemporaryDirectory(prefix="fast-fix-") as tmp, LocalHub(args.hub, tmp, args.repo) as hub:
        trial = Trial(args.repo, hub, tmp)
        try:
            check("the device signs in to the local hub", trial.hub.get_project("trial")["mode"] == "managed", hub.url)
        except HubError as e:
            check("the device signs in to the local hub", False, str(e))
        if not args.hub_only:
            trial.go()
    print("trial passed")


if __name__ == "__main__":
    main()
