"""Reproduce the registered calibration analysis from the published, sanitized archive.

The archive (data/service-calibration/) replaces LAN addresses and home paths in the files listed in
SANITIZED_FILES, so those files no longer match each unit's MANIFEST.sha256. This wrapper does not change the
registered analysis. It only replaces the manifest check (freshbind.testbed.campaign.verify) with an equivalent
provenance check:
  - a file that is not sanitized must match its manifest digest, as before;
  - a sanitized file is accepted only if RAW_SHA256SUMS records, for that same path, exactly the manifest digest,
    i.e. the published raw-hash list certifies that the original file was the one the runner sealed.
Then analyze.main() runs unchanged with the remaining command-line arguments.

usage: python experiments/service_calibration/reproduce_from_archive.py <data-dir> <extracted-root> \
           <campaign-dir> [analyze.py options...]
  data-dir       directory with RAW_SHA256SUMS and SANITIZED_FILES (data/service-calibration)
  extracted-root directory where the tarball was extracted (contains service-calibration/)
"""
import importlib.util
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, ROOT)
from freshbind.testbed import campaign as C  # noqa: E402


def main():
    data_dir, root = sys.argv[1], os.path.abspath(sys.argv[2])
    raw = {}
    for line in open(os.path.join(data_dir, "RAW_SHA256SUMS")):
        if line.strip():
            d, rel = line.rstrip("\n").split("  ", 1)
            raw[rel] = d
    sanitized = set(l.strip() for l in open(os.path.join(data_dir, "SANITIZED_FILES")) if l.strip())
    stats = dict(units=0, files_hash_ok=0, files_raw_certified=0, rejected=[])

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
                stats["files_hash_ok"] += 1
            elif arc in sanitized and raw.get(arc) == digest and os.path.exists(p):
                stats["files_raw_certified"] += 1
            else:
                stats["rejected"].append(arc)
                ok = False
        stats["units"] += 1
        return ok

    C.verify = verify
    spec = importlib.util.spec_from_file_location("cal_analyze", os.path.join(ROOT, "experiments", "service_calibration", "analyze.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.C.verify = verify
    sys.argv = ["analyze.py"] + sys.argv[3:]
    mod.main()
    print("provenance: %(units)d units, %(files_hash_ok)d files hash-identical, "
          "%(files_raw_certified)d sanitized files certified by RAW_SHA256SUMS, rejected=%(rejected)s" % stats)
    if stats["rejected"]:
        sys.exit(2)


if __name__ == "__main__":
    main()
