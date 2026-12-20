"""opsctl doctor: which parts of the stack are not set to start at boot, with the exact fix (fakes on PATH only)."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE = r'''#!%s
import json, os, sys
tool, a = os.path.basename(sys.argv[0]), sys.argv[1:]
with open(os.environ["FAKE_STATE"]) as f:
    s = json.load(f)
if tool == "loginctl":
    print(s.get("linger", "yes"))
elif tool == "systemctl":
    a = [x for x in a if x != "--user"]
    key = {"is-enabled": "enabled", "is-failed": "failed"}[a[0]]
    for u in a[1:]:
        print(s[key].get(u, "enabled" if key == "enabled" else "active"))
elif tool == "docker":
    for n in a[3:]:
        if n in s["docker"]:
            print("/%%s %%s" %% (n, s["docker"][n]))
        else:
            print("error: no such object: " + n, file=sys.stderr)
''' % sys.executable


class DoctorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        bindir = os.path.join(t, "bin")
        os.makedirs(bindir)
        for tool in ("systemctl", "loginctl", "docker"):
            p = os.path.join(bindir, tool)
            with open(p, "w") as f:
                f.write(FAKE)
            os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
        os.makedirs(os.path.join(t, ".config", "opsctl"))
        with open(os.path.join(t, ".config", "opsctl", "settings.json"), "w") as f:
            json.dump({"lane": "personal"}, f)
        self.fake = os.path.join(t, "fake.json")
        self.env = dict(os.environ, HOME=t, USER="tester", FAKE_STATE=self.fake,
                        PATH=bindir + os.pathsep + "/usr/bin:/bin", OPSCTL_STATE_DIR=os.path.join(t, "state"))
        for k in ("XDG_CONFIG_HOME", "OPSCTL_SETTINGS", "OPSCTL_INSTANCE"):
            self.env.pop(k, None)

    def tearDown(self):
        self.tmp.cleanup()

    def doctor(self, enabled=None, failed=None, docker=None, lane="personal", linger="yes"):
        with open(os.path.join(self.tmp.name, ".config", "opsctl", "settings.json"), "w") as f:
            json.dump({"lane": lane}, f)
        with open(self.fake, "w") as f:
            json.dump({"linger": linger, "enabled": enabled or {}, "failed": failed or {},
                       "docker": docker or {"personal-planner-planner-1": "unless-stopped", "kokoro": "always"}}, f)
        return subprocess.run([sys.executable, "-m", "opsctl", "doctor"], cwd=ROOT, env=self.env,
                              capture_output=True, text=True, timeout=30)

    def test_gaps_print_the_fix_and_exit_1(self):
        p = self.doctor(enabled={"ops-hub-backup.timer": "disabled", "cloudflared.service": "disabled"},
                        docker={"personal-planner-planner-1": "unless-stopped", "kokoro": "no"})
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        for want in ("gap ops-hub-backup.timer", "fix: systemctl --user enable --now ops-hub-backup.timer",
                     "gap cloudflared.service", "fix: sudo systemctl enable --now cloudflared.service",
                     "gap kokoro", "fix: docker update --restart unless-stopped kokoro",
                     "ok opsctl-listen.service", "ok linger", "ok personal-planner-planner-1"):
            self.assertIn(want, p.stdout)

    def test_all_enabled_exits_0(self):
        p = self.doctor()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotIn("gap ", p.stdout)
        self.assertIn("ok network-online", p.stdout)

    def test_failed_unit_is_info_not_a_gap(self):
        p = self.doctor(failed={"opsctl-clean.service": "failed"})
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("info opsctl-clean.service: failed now", p.stdout)

    def test_missing_backup_timer_points_at_the_install_script(self):
        p = self.doctor(enabled={"ops-hub-backup.timer": "not-found"})
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("fix: ~/code/ops-hub/scripts/install-backup-timer.sh", p.stdout)

    def test_missing_ops_pc_unit_points_at_the_qol_agents_install(self):
        p = self.doctor(enabled={"ops-pc-canvas.timer": "not-found"})
        self.assertIn("fix: cd ~/code/ops-qol-agents && ./install.sh --lane personal", p.stdout)

    def test_work_lane_without_wait_online_units_skips_it(self):
        p = self.doctor(enabled={n: "not-found" for n in ("NetworkManager-wait-online.service",
                                                          "systemd-networkd-wait-online.service")}, lane="work")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotIn("network-online", p.stdout)

    def test_no_docker_access_is_unknown_not_a_gap(self):
        bindir = os.path.join(self.tmp.name, "bin")
        with open(os.path.join(bindir, "docker"), "w") as f:
            f.write("#!/bin/sh\necho 'permission denied while trying to connect to the docker daemon socket' >&2\n"
                    "exit 1\n")
        p = self.doctor()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("unknown kokoro", p.stdout)
        self.assertIn("fix: sudo usermod -aG docker tester\n", p.stdout)

    def test_docker_daemon_down_is_unknown_not_missing_containers(self):
        with open(os.path.join(self.tmp.name, "bin", "docker"), "w") as f:
            f.write("#!/bin/sh\necho 'Cannot connect to the Docker daemon at unix:///var/run/docker.sock.' >&2\n"
                    "exit 1\n")
        p = self.doctor()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("unknown kokoro: Cannot connect to the Docker daemon", p.stdout)
        self.assertNotIn("no such container", p.stdout)

    def test_missing_container_is_a_gap_with_its_create_command(self):
        p = self.doctor(docker={"personal-planner-planner-1": "unless-stopped"})
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("gap kokoro: no such container", p.stdout)
        self.assertIn("fix: docker run -d --name kokoro --restart unless-stopped", p.stdout)

    def test_loginctl_failing_is_unknown_not_a_gap(self):
        with open(os.path.join(self.tmp.name, "bin", "loginctl"), "w") as f:
            f.write("#!/bin/sh\necho 'Failed to connect to bus' >&2\nexit 1\n")
        p = self.doctor()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("unknown linger", p.stdout)

    def test_no_wait_online_service_is_a_gap(self):
        p = self.doctor(enabled={"NetworkManager-wait-online.service": "disabled",
                                 "systemd-networkd-wait-online.service": "disabled"})
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("fix: sudo systemctl enable NetworkManager-wait-online.service", p.stdout)

    def test_work_lane_skips_owner_parts_and_missing_system_units(self):
        p = self.doctor(enabled={"docker.service": "not-found", "containerd.service": "not-found",
                                 "cloudflared.service": "disabled"}, lane="work")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        for absent in ("cloudflared", "kokoro", "ops-pc-", "ops-hub-backup", "docker.service"):
            self.assertNotIn(absent, p.stdout)
        self.assertIn("ok opsctl-listen.service", p.stdout)

    def test_linger_off_needs_sudo(self):
        p = self.doctor(linger="no")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("gap linger", p.stdout)
        self.assertIn("fix: sudo loginctl enable-linger tester", p.stdout)

    def test_hub_instance_checks_its_own_units(self):
        self.env.update(OPSCTL_INSTANCE="hub",
                        OPSCTL_SETTINGS=os.path.join(self.tmp.name, ".config", "opsctl", "settings.json"))
        p = self.doctor(enabled={"opsctl-listen.service": "not-found"}, lane="hub")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        for want in ("ok opsctl-listen@hub.service", "ok opsctl-watchdog@hub.timer", "ok opsctl-clean@hub.timer",
                     "ok opsctl-update.timer"):
            self.assertIn(want, p.stdout)
        self.assertNotIn("opsctl-listen.service", p.stdout)

    def test_default_instance_checks_the_default_units(self):
        p = self.doctor(lane="work")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        for want in ("ok opsctl-listen.service", "ok opsctl-watchdog.timer", "ok opsctl-clean.timer",
                     "ok opsctl-update.timer"):
            self.assertIn(want, p.stdout)
        self.assertNotIn("@", p.stdout)

    def test_unknown_instance_falls_back_to_the_default_units(self):
        from opsctl import autostart

        def run(argv, **kw):
            return subprocess.CompletedProcess(argv, 0, "\n".join("enabled" for _ in argv), "")
        parts = [r["part"] for r in autostart.check(run, "tester", "work", env={"OPSCTL_INSTANCE": "bogus"})]
        self.assertIn("opsctl-listen.service", parts)


if __name__ == "__main__":
    unittest.main()
