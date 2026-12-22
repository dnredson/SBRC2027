"""Print this host's continuum-v2 session receipt (Python >= 3.6).

python3 -m freshbind.continuum.receipt_cli --nonce <common session nonce> --role <site name>
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from freshbind.continuum.guards import receipt  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--nonce", required=True)
    ap.add_argument("--role", required=True)
    a = ap.parse_args()
    print(json.dumps(receipt(a.nonce, a.role), sort_keys=True))
