#!/usr/bin/env python3
"""Enable merge-on-green for a repo: kit-owned ruleset + auto-merge settings. Stdlib only."""
import argparse, glob, json, os, re, subprocess, sys, urllib.parse

RS_NAME = "agent-kit merge-on-green"


class Off(Exception): pass


def pages_of(text):
    # `gh api --paginate` prints one JSON array per page, back to back: [...][...]
    dec, out, i, text = json.JSONDecoder(), [], 0, text.strip()
    while i < len(text):
        try: val, i = dec.raw_decode(text, i)
        except ValueError: raise Off("bad json from gh")
        if not isinstance(val, list): raise Off("bad json from gh")
        out.extend(val)
        while i < len(text) and text[i].isspace(): i += 1
    return out


def gh(args, body=None, paged=False):
    cmd = ["gh", "api"] + args + (["--input", "-"] if body is not None else [])
    r = subprocess.run(cmd, input=None if body is None else json.dumps(body),
                       capture_output=True, text=True)
    if r.returncode != 0: raise Off((r.stderr.strip().splitlines() or ["gh failed"])[-1])
    if paged: return pages_of(r.stdout)
    try: return json.loads(r.stdout) if r.stdout.strip() else {}
    except ValueError: raise Off("bad json from gh")


def jobs_of(root):
    names, skipped, njobs = [], [], 0
    files = sorted(glob.glob(os.path.join(root, ".github", "workflows", "*.yml"))
                   + glob.glob(os.path.join(root, ".github", "workflows", "*.yaml")))
    for p in files:
        try: lines = open(p).read().splitlines()
        except OSError: continue
        in_jobs, kind_ind, key, child_ind, found, named = False, None, None, None, {}, set()
        in_on, on_txt, why, inline = False, [], {}, ""
        for ln in lines:
            if not ln.strip() or ln.lstrip().startswith("#"): continue
            ind = len(ln) - len(ln.lstrip())
            if ind == 0:
                head = ln.split("#")[0].strip()
                if in_on and head.startswith("-"): on_txt.append((0, head)); continue
                in_jobs = head == "jobs:"; kind_ind = None
                in_on = bool(re.match(r"['\"]?on['\"]?\s*:", head))
                if in_on: inline = head.split(":", 1)[1].strip()
                continue
            if in_on: on_txt.append((ind, ln.split("#")[0].strip()))
            if not in_jobs: continue
            if kind_ind is None: kind_ind = ind
            m = re.match(r"([^\s:#][^:]*?)\s*:(.*)$", ln.strip())
            if not m: continue
            if ind == kind_ind:
                key = m.group(1).strip("'\""); found[key] = key; child_ind = None
            elif key and ind > kind_ind:
                if child_ind is None: child_ind = ind
                if ind == child_ind and m.group(1) in ("if", "strategy", "uses"):
                    why[key] = {"if": "has if:", "strategy": "matrix job", "uses": "reusable workflow"}[m.group(1)]
                if ind == child_ind and m.group(1) == "name" and key not in named:
                    v = re.sub(r"\s+#.*$", "", m.group(2).strip()).strip("'\"")
                    if v: found[key] = v; named.add(key)
        njobs += len(found)
        pr, filt, base, cur = False, False, min([i for i, _ in on_txt], default=0), False
        T = r"['\"]?pull_request(?:_target)?['\"]?"
        if re.match(r"\[|" + T + r"$", inline) or inline.startswith("{"):
            pr = bool(re.search(r"(?:^|[\[{,]\s*)" + T + r"\s*(?:[,\]}]|:|$)", inline))
            filt = pr and bool(re.search(r"\bpaths(-ignore)?\s*:", inline))
        for i, t in on_txt:
            m = re.match(r"(?:-\s*)?(" + T + r")\s*(:|$)", t) if i == base else None
            if i == base: cur = bool(m)
            if m: pr = True
            if cur and i > base and re.match(r"paths(-ignore)?\s*:", t): filt = True
        if not pr: continue
        for k, v in found.items():
            if filt: skipped.append(f"{k}: path-filtered trigger")
            elif k in why: skipped.append(f"{k}: {why[k]}")
            elif "${{" in v: skipped.append(f"{v}: templated name")
            else: names.append(v)
    return list(dict.fromkeys(names)), skipped, njobs


def rs_strict(rs):
    for r in rs.get("rules") or []:
        if r.get("type") == "required_status_checks" and \
                (r.get("parameters") or {}).get("strict_required_status_checks_policy"): return True
    return False


def body(checks, strict):
    return {"name": RS_NAME, "target": "branch", "enforcement": "active",
            "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
            "rules": [{"type": "required_status_checks", "parameters": {
                "required_status_checks": [{"context": c} for c in checks],
                "strict_required_status_checks_policy": strict}}]}


def run(repo, root, dry):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo): raise Off("bad repo")
    r = "repos/" + repo
    info = gh([r])
    names, skipped, njobs = jobs_of(root)
    if not njobs: raise Off("no CI")
    if not (info.get("permissions") or {}).get("admin"): raise Off("no admin")
    for s in skipped: print("skipped check " + s)
    if not names: raise Off("no PR checks")
    default = urllib.parse.quote(info.get("default_branch") or "main", safe="")
    try: prot = gh([f"{r}/branches/{default}/protection"])
    except Off as e:
        if "404" not in str(e) and "Not Found" not in str(e): raise
        prot = {}
    strict = bool((prot.get("required_status_checks") or {}).get("strict"))
    kit = None
    listing = gh(["--paginate", r + "/rulesets"], paged=True)
    for s in listing:
        full = gh([f"{r}/rulesets/{s['id']}"])
        if s.get("name") == RS_NAME: kit = full
        elif rs_strict(full): strict = True
    if kit is None:
        plan = ("POST", r + "/rulesets", body(names, strict))
    else:
        new = json.loads(json.dumps(kit))
        for k in ("id", "source", "source_type", "created_at", "updated_at", "_links",
                  "node_id", "current_user_can_bypass"): new.pop(k, None)
        rules = new.setdefault("rules", [])
        rule = next((x for x in rules if x.get("type") == "required_status_checks"), None)
        if rule is None:
            rule = {"type": "required_status_checks", "parameters": {}}; rules.append(rule)
        par = rule.setdefault("parameters", {})
        cur = par.setdefault("required_status_checks", [])
        have = {c.get("context") for c in cur}
        cur.extend({"context": n} for n in names if n not in have)
        want = bool(par.get("strict_required_status_checks_policy")) or strict
        par["strict_required_status_checks_policy"] = want
        plan = None if new == {k: v for k, v in kit.items() if k in new} else ("PUT", f"{r}/rulesets/{kit['id']}", new)
    settings = not (info.get("allow_auto_merge") and info.get("delete_branch_on_merge"))
    patch = ["-X", "PATCH", r, "-f", "allow_auto_merge=true", "-f", "delete_branch_on_merge=true"]
    if dry:
        if plan:
            p = plan[2]["rules"][0]["parameters"] if kit is None else \
                next(x for x in plan[2]["rules"] if x.get("type") == "required_status_checks")["parameters"]
            print(f"dry-run: {plan[0]} {plan[1]} checks={[c.get('context') for c in p['required_status_checks']]} strict={p['strict_required_status_checks_policy']}")
        else: print("dry-run: ruleset up to date, checks=" + str(names))
        if settings: print(f"dry-run: PATCH {r} allow_auto_merge=true delete_branch_on_merge=true")
        return
    if plan: gh(["-X", plan[0], plan[1]], plan[2])   # ruleset first: a failure must not leave auto-merge on with no required checks
    if settings: gh(patch)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repo"); ap.add_argument("--root", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    try: run(a.repo, a.root, a.dry_run)
    except Off as e:
        print(f"auto-merge: off ({e})"); return 5
    print("auto-merge: dry-run" if a.dry_run else "auto-merge: on"); return 0


if __name__ == "__main__": sys.exit(main())
