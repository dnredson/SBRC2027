"""Deploy the continuum-v2 code to the physical sites (authorised 22/12/2026), keeping a rollback copy.

For each site of the private inventory (configs/testbed/inventory.json, never committed):
  1. refuse if FreshBind processes are running there;
  2. copy the current installation to <repo>.rollback-<tag> (refuse if it already exists) and hash it;
  3. ship ONLY code (freshbind/__init__.py, freshbind/testbed/*.py, freshbind/continuum/*.py) via tar over SSH;
  4. verify every shipped file by SHA-256 on the device; record apps.py hash and Python version.
Rollback: python3 experiments/continuum_v2/deploy_devices.py --rollback  (moves the rollback copy back).
Writes data/continuum_v2/deploy/<tag>.json (hashes only; no addresses).
"""
import argparse
import glob
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SITES = ("mist-ros", "fog-jetson")


def files():
    out = ["freshbind/__init__.py"] + sorted(glob.glob("freshbind/testbed/*.py", root_dir=ROOT)) + sorted(
        glob.glob("freshbind/continuum/*.py", root_dir=ROOT))
    return [f for f in out if os.path.exists(os.path.join(ROOT, f))]


def sha(path):
    with open(os.path.join(ROOT, path), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def ssh(alias, cmd, data=None, timeout=120):
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "LogLevel=ERROR", alias, cmd],
                       input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    if r.returncode != 0:
        raise SystemExit("ssh step failed on a site: %s" % r.stderr.decode()[-300:])
    return r.stdout.decode()


def tarball(fs):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        for f in fs:
            t.add(os.path.join(ROOT, f), arcname=f)
    return buf.getvalue()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="20261222")
    ap.add_argument("--rollback", action="store_true")
    ap.add_argument("--update", action="store_true", help="re-ship code; the rollback copy must already exist")
    a = ap.parse_args()
    inv = json.load(open(os.path.join(ROOT, "configs/testbed/inventory.json")))
    nodes = {n["name"]: n for n in inv["nodes"]}
    report = dict(tag=a.tag, sites={})
    for name in SITES:
        n = nodes[name]
        repo, rb = n["repo"], "%s.rollback-%s" % (n["repo"], a.tag)
        busy = ssh(n["ssh"], "pgrep -f '[f]reshbind.testbed|[w]orker.py|[a]gent.py|[t]ruth.py|[l]oadgen.py' | wc -l").strip()
        if busy != "0":
            raise SystemExit("%s: FreshBind processes running; refusing" % name)
        if a.rollback:
            ssh(n["ssh"], "test -d %s && rm -rf %s.failed && mv %s %s.failed && mv %s %s" % (rb, repo, repo, repo, rb, repo))
            print(name, "rolled back (previous deployment kept as %s.failed)" % repo)
            continue
        exists = ssh(n["ssh"], "test -e %s && echo yes || echo no" % rb).strip()
        if a.update and exists != "yes":
            raise SystemExit("%s: --update needs the existing rollback copy" % name)
        if not a.update and exists == "yes":
            raise SystemExit("%s: rollback copy already exists; refusing to overwrite it" % name)
        if not a.update:
            ssh(n["ssh"], "cp -a %s %s" % (repo, rb))
        before = ssh(n["ssh"], "cd %s && find . -name '*.py' -not -path '*/__pycache__/*' | sort | xargs sha256sum | sha256sum" % rb)
        fs = files()
        ssh(n["ssh"], "mkdir -p %s/freshbind/continuum && tar -x -C %s" % (repo, repo), data=tarball(fs))
        got = ssh(n["ssh"], "cd %s && sha256sum %s" % (repo, " ".join(fs)))
        remote = {line.split()[1]: line.split()[0] for line in got.strip().splitlines()}
        bad = [f for f in fs if remote.get(f) != sha(f)]
        if bad:
            raise SystemExit("%s: hash mismatch after deploy: %s" % (name, bad))
        py = ssh(n["ssh"], "%s -c 'import sys;print(sys.version.split()[0])'" % n.get("python", "python3")).strip()
        report["sites"][name] = dict(rollback_dir_suffix=".rollback-" + a.tag, rollback_py_tree_sha256=before.split()[0],
                                     files=len(fs), all_hashes_match=True, python=py,
                                     apps_sha256=remote["freshbind/testbed/apps.py"])
        print(name, "deployed", len(fs), "files, hashes OK, python", py)
    if not a.rollback:
        report["local_hashes"] = {f: sha(f) for f in files()}
        out = os.path.join(ROOT, "data/continuum_v2/deploy")
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "%s%s.json" % (a.tag, "-update" if a.update else "")), "w") as f:
            json.dump(report, f, indent=1, sort_keys=True)


if __name__ == "__main__":
    sys.exit(main())
