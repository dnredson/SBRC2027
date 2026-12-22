"""Run screen.py's registered analysis on the published, sanitized archive (data/medium-routes/).

Sanitization (LAN addresses, home paths) changes files covered by each run's MANIFEST.sha256, which screen.analyze
verifies through freshbind.testbed.campaign.verify.  As in experiments/service_calibration/reproduce_from_archive.py,
only that check is replaced: an unchanged file must match its manifest digest; a sanitized file is accepted only if
RAW_SHA256SUMS records exactly the manifest digest for the same path.  Everything else in screen.py runs unchanged.

usage: reproduce_from_archive.py <data-dir> <extracted-root> [--smoke] --campaign <dir>
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, ROOT)
from freshbind.testbed import campaign as C  # noqa: E402


def certifier(data_dir, root, stats):
    raw = {}
    for line in open(os.path.join(data_dir, "RAW_SHA256SUMS")):
        if line.strip():
            d, rel = line.rstrip("\n").split("  ", 1)
            raw[rel] = d
    sanitized = set(x.strip() for x in open(os.path.join(data_dir, "SANITIZED_FILES")) if x.strip())

    def verify(run_dir):
        m = os.path.join(run_dir, "MANIFEST.sha256")
        if not (os.path.exists(os.path.join(run_dir, "DONE")) and os.path.exists(m)):
            return False
        ok = True
        for line in open(m):
            if not line.strip():
                continue
            digest, rel = line.rstrip("\n").split("  ", 1)
            p = os.path.join(run_dir, rel)
            arc = os.path.relpath(os.path.abspath(p), root)
            if os.path.exists(p) and C.sha256(p) == digest:
                stats["hash_ok"] += 1
            elif os.path.exists(p) and arc in sanitized and raw.get(arc) == digest:
                stats["raw_certified"] += 1
            else:
                stats["rejected"].append(arc)
                ok = False
        return ok
    return verify


def main():
    data_dir, root = sys.argv[1], os.path.abspath(sys.argv[2])
    stats = dict(hash_ok=0, raw_certified=0, rejected=[])
    C.verify = certifier(data_dir, root, stats)
    from experiments.medium_routes import screen
    screen.campaign.verify = C.verify
    sys.argv = ["screen.py"] + sys.argv[3:]
    screen.main()
    sys.stderr.write("provenance: %d files hash-identical, %d sanitized files certified, rejected=%s\n"
                     % (stats["hash_ok"], stats["raw_certified"], stats["rejected"]))
    if stats["rejected"]:
        sys.exit(2)


if __name__ == "__main__":
    main()
