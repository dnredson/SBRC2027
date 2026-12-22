"""Freeze the exploratory snapshot sets (synthetic, see freshbind/continuum/snapshot.py).

  train  seed 2, 120 snapshots  -> used ONLY to fit the hindsight fixed-destination references
  bench  seed 1, 120 snapshots  -> decider characterisation (latency, validity, agreement)
Confirmatory snapshot sets must use new seeds registered in the protocol before collection.

python3 experiments/continuum_v2/make_snapshots.py   (writes data/continuum_v2/snapshots/*.json)
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from freshbind.continuum.snapshot import digest, generate  # noqa: E402

OUT = os.path.join("data", "continuum_v2", "snapshots")

if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    manifest = {}
    for name, seed in (("bench", 1), ("train", 2)):
        snaps = generate(120, seed)
        path = os.path.join(OUT, name + ".json")
        with open(path, "w") as f:
            json.dump(snaps, f, sort_keys=True, indent=0)
        manifest[name] = dict(seed=seed, n=snaps["n"], tries=snaps["tries"], sha256=digest(snaps))
    with open(os.path.join(OUT, "MANIFEST.json"), "w") as f:
        json.dump(manifest, f, sort_keys=True, indent=1)
    print(json.dumps(manifest, indent=1))
