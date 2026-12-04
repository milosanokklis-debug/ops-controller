"""What this user's Claude and systemd setup loads from outside the hub repos, for `opsctl status` (outside:,
personal:). Read-only; it only lists. Inside means this checkout (or the clone a job worktree belongs to), a hub
repo's checkout next to it, or a hub repo on GitHub."""
import glob
import os
import re
import shlex

from opsctl.setup import under

HUB_REPOS = ("ops-controller", "ops-hub", "ops-pc-agents", "personal-planner")
HUB_OWNER = "milosanokklis-debug"
# third-party plugins the roles use on purpose; figma@synced is the claude.ai Figma connector
ALLOWED = ("agent-skills@addy-agent-skills", "hallmark@hallmark", "design-and-refine@design-plugins", "figma@synced")
SYSTEM = ("/dev/", "/usr/", "/bin/", "/etc/")  # OS paths in a hook command are not the hub's own files
PERSONAL = ("superpowers-marketplace", "mattpocock", "basicmachines-co", "claude-plugins-official")


def scan(s):
    """(outside, personal): lists of short descriptions, for the opsctl.setup.Setup s."""
    rc, common = s.probe(["git", "-C", s.here, "rev-parse", "--path-format=absolute", "--git-common-dir"])
    mains = {s.here} | ({os.path.dirname(common)} if rc == 0 and common else set())
    checkouts = list(mains) + [os.path.join(os.path.dirname(m), n) for m in mains for n in HUB_REPOS]

    def inside(path):
        return any(under(path, c) for c in checkouts)

    def hub_source(src):
        src = src if isinstance(src, dict) else {}
        if src.get("source") == "directory":
            return inside(src.get("path") or "/")
        m = re.search(r"github\.com[/:]([^/]+/[^/]+?)(\.git)?/?$", src.get("url") or "")
        repo = src.get("repo") or (m.group(1) if m else "")
        return repo in ["%s/%s" % (HUB_OWNER, n) for n in HUB_REPOS]

    c = os.path.join(s.home, ".claude")
    outside, personal = [], []
    mine = {"ops-builder.md" if n == "builder.md" else n for n in _ls(os.path.join(s.here, "agents"))}
    outside += ["agent " + n for n in _ls(os.path.join(c, "agents")) if n.endswith(".md") and n not in mine]
    skills = set(_ls(os.path.join(s.here, "skills")))
    outside += ["skill " + n for n in _ls(os.path.join(c, "skills")) if n not in skills]

    conf = s._json(os.path.join(c, "settings.json"))
    markets = {}
    for d in (conf.get("extraKnownMarketplaces"), s._json(os.path.join(c, "plugins", "known_marketplaces.json"))):
        markets.update((k, v.get("source")) for k, v in (d.items() if isinstance(d, dict) else ())
                       if isinstance(v, dict))
    allowed = {p.split("@")[1] for p in ALLOWED}
    for name, src in sorted(markets.items()):
        if name in PERSONAL:
            personal.append("marketplace " + name)
        elif name not in allowed and not hub_source(src):
            where = (src or {}).get("path") or (src or {}).get("repo") or (src or {}).get("url") or "?"
            outside.append("marketplace %s (%s)" % (name, where))
    enabled = conf.get("enabledPlugins")
    for pid, on in sorted(enabled.items() if isinstance(enabled, dict) else ()):
        market = pid.partition("@")[2]
        if not on or pid in ALLOWED or hub_source(markets.get(market)):
            continue
        (personal if market in PERSONAL else outside).append("plugin " + pid)

    hooks = conf.get("hooks")
    for event, groups in sorted(hooks.items() if isinstance(hooks, dict) else ()):
        for h in [h for g in (groups if isinstance(groups, list) else ()) if isinstance(g, dict)
                  for h in (g.get("hooks") if isinstance(g.get("hooks"), list) else ())]:
            cmd = h.get("command") if isinstance(h, dict) else None
            if isinstance(cmd, str) and any(w.startswith("/") and not w.startswith(SYSTEM) and not inside(w)
                                            for w in _words(cmd, s.home)):
                outside.append("hook %s: %s" % (event, cmd))

    for p in sorted(glob.glob(os.path.join(s.cfg, "systemd", "user", "*.service"))):
        try:
            with open(p) as f:
                starts = re.findall(r"^ExecStart=[-@:+!]*(.+)$", f.read(), re.M)
        except OSError as e:
            outside.append("unit %s: unreadable (%s)" % (os.path.basename(p), e.strerror))
            continue
        for x in starts:
            exe = (_words(x, s.home) or [""])[0]
            if not (exe.startswith("/") and inside(exe)):
                outside.append("unit %s: %s" % (os.path.basename(p), x))
    return outside, personal


def _ls(d):
    return sorted(n for n in os.listdir(d) if not n.startswith(".")) if os.path.isdir(d) else []


def _words(cmd, home):
    """A command line's words, $HOME and ~ expanded."""
    try:
        words = shlex.split(cmd)
    except ValueError:
        words = cmd.split()
    return [re.sub(r"^(\$HOME|\$\{HOME\}|~)(?=/)", home, w) for w in words]
