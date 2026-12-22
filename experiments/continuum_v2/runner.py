"""Continuum-v2 campaign runner: mandatory guards around freshbind.testbed.campaign.

Before any run:
  1. inventory v2 is valid for the PHYSICAL arm (roles.validate_inventory): no service site on the
     controller host, no retired 'cloud-luffyub' name, cloud sites documented, no emulation;
  2. matrix and every expanded run carry no artificial delay/loss (guards.no_injection, recursive);
  3. a fresh session nonce is sent to every service site; receipts (hashed boot/machine id, hardware
     model, service-code hash, reference outputs, tc qdisc state) are validated: distinct kernels and
     installations, identical outputs, no shaping qdisc, declared hardware matches;
  4. if a run uses an Ollama decider: no foreign model loaded and the GPU idle (no concurrent use);
  5. paired_delay runs are ordered after the LLM run of their block.
During each run, the worker identity check is strict: besides the run tag, the live `info` reply must
carry the boot/machine hashes of the session receipt.

Execution is refused unless the matrix has "status": "approved" and --confirm is given; --dry-run
performs every check and writes plans only.  Addresses stay in the git-ignored local inventory; the
legacy node file handed to campaign.py is written to a private temporary directory.
"""
import argparse
import json
import os
import secrets
import shlex
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, ROOT)
from freshbind.continuum import guards, roles  # noqa: E402
from freshbind.testbed import campaign  # noqa: E402


def collect_receipts(inv, nonce, run=subprocess.check_output):
    recs = {"controller": guards.receipt(nonce, "controller")}
    for s in inv["service_sites"]:
        remote = "cd %s && %s -m freshbind.continuum.receipt_cli --nonce %s --role %s" % (
            s.get("repo", "~/freshbind-tb"), s.get("python", "python3"), shlex.quote(nonce), shlex.quote(s["name"]))
        try:
            out = run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "LogLevel=ERROR", s["ssh"], remote],
                      universal_newlines=True, timeout=120)
        except subprocess.CalledProcessError as exc:
            raise guards.GuardError("%s: receipt failed (is the continuum-v2 code deployed?): %s" % (s["name"], exc))
        recs[s["name"]] = json.loads(out.strip().splitlines()[-1])
    return recs


def check_receipts(inv, recs):
    guards.validate_receipts(recs, [s["name"] for s in inv["service_sites"]])
    for s in inv["service_sites"]:
        guards.check_expected_model(recs[s["name"]], s["hardware_pattern"], s["name"])


def _urls(obj):
    if isinstance(obj, dict):
        return [k for k in obj if k in ("url", "llm_url", "api_key", "key")] + sum((_urls(v) for v in obj.values()), [])
    if isinstance(obj, list):
        return sum((_urls(v) for v in obj), [])
    return []


def check_matrix(matrix, runs):
    """No injection, and no endpoint or key inside the matrix: plans and run records are committed, so
    decider endpoints come from the private inventory through the environment."""
    guards.check(not _urls(matrix), "matrix must not carry endpoints or keys: %s" % sorted(set(_urls(matrix))))
    guards.no_injection(matrix)
    for r in runs:
        guards.no_injection(r)
    by_block = {}
    for k, r in enumerate(runs):
        by_block.setdefault(r["block"], []).append((k, r))
    return by_block


def order_paired(matrix):
    """Matrices with paired_delay arms need an explicit order in which, in every block, the paired
    LLM arm precedes the paired_delay arm."""
    arms = matrix.get("arms", {})
    paired = {a: (c.get("policy_args") or {}).get("paired_arm") for a, c in arms.items()
              if c.get("policy") == "paired_delay"}
    if not paired:
        return
    guards.check(matrix.get("explicit_order"), "paired_delay arms require explicit_order")
    seen = {}
    for block, arm in matrix["explicit_order"]:
        if arm in paired:
            guards.check(paired[arm] and paired[arm] in seen.get(block, set()),
                         "block %s: %s runs before its paired arm %s" % (block, arm, paired[arm]))
        seen.setdefault(block, set()).add(arm)


def gpu_gate(inv):
    from experiments.continuum_v2.bench_local_llm import api, gate, gpu_card
    for d in inv["deciders"]:
        if d["kind"] == "ollama" and d.get("url"):
            gate(d["url"].rstrip("/"), gpu_card(), [d.get("model")])


def strict_verify(recs, inv):
    by_name = {s["name"]: s for s in inv["service_sites"]}
    original = campaign.verify_workers

    def verify(legacy_inv, tag, timeout=30.0):
        original(legacy_inv, tag, timeout)
        from freshbind.testbed.common import send_request
        for n in legacy_inv["nodes"]:
            reply = send_request(n["host"], int(n["port"]), dict(task="info"), timeout=5)
            guards.check_live_identity(reply, recs[n["name"]], n["name"])
            guards.check(by_name[n["name"]]["name"] == n["name"], "unknown site")
    return verify


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--inventory", required=True, help="continuum-v2 inventory (local, git-ignored)")
    ap.add_argument("--matrix", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--confirm", action="store_true")
    ap.add_argument("--max-runs", type=int, default=0)
    a = ap.parse_args(argv)
    inv = json.load(open(a.inventory))
    matrix = json.load(open(a.matrix))
    roles.validate_inventory(inv, physical=True)
    runs = campaign.expand(matrix)
    check_matrix(matrix, runs)
    order_paired(matrix)
    if not a.dry_run:
        guards.check(matrix.get("status") == "approved" and a.confirm,
                     "execution needs an approved matrix (status) and --confirm; use --dry-run otherwise")
    nonce = secrets.token_hex(16)
    recs = collect_receipts(inv, nonce)
    check_receipts(inv, recs)
    tc = guards.local_tc()
    guards.check(tc is not None and not guards.shaping_qdiscs(tc), "controller: shaping qdisc or tc unavailable")
    if any(r.get("policy") in ("llm", "llm_v2") for r in runs):
        gpu_gate(inv)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "session_receipts.json"), "w") as f:
        json.dump(dict(nonce=nonce, receipts=recs), f, indent=1, sort_keys=True)
    campaign.verify_workers = strict_verify(recs, inv)
    for d in inv["deciders"]:
        if d["kind"] == "ollama" and d.get("url"):
            os.environ["FRESHBIND_OLLAMA_URL"] = d["url"]   # inherited by the controller, never written to plans
    private = tempfile.mkdtemp(prefix="continuum-v2-")
    legacy = os.path.join(private, "inventory.legacy.json")
    with open(legacy, "w") as f:
        json.dump(roles.to_legacy_nodes(inv), f)
    os.chmod(legacy, 0o600)
    args = ["--matrix", a.matrix, "--inventory", legacy, "--out", a.out]
    if a.dry_run:
        args.append("--dry-run")
    if a.max_runs:
        args += ["--max-runs", str(a.max_runs)]
    sys.argv = ["campaign.py"] + args
    campaign.main()


if __name__ == "__main__":
    try:
        main()
    except guards.GuardError as exc:
        sys.exit("BLOCKED: %s" % exc)
