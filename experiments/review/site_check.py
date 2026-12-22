"""Offline checks for a NEW fixed-route CPU campaign. Never schedules a run.

Use python3 -m experiments.review.site_check --help from the repository.
The receipt checks effective host separation and deterministic application
outputs. A different boot does not prove a different physical site or cloud.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import sys

from freshbind.testbed import apps


def check(ok, why):
    if not ok:
        raise ValueError(why)


def receipt(nonce):
    check(len(nonce) >= 16, "use a fresh common campaign nonce")
    boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    check(boot, "missing Linux boot identity")
    outputs = {}
    for demand in ('low', 'medium'):
        task, params = apps.DEMANDS[demand]
        check(task == 'agri_ts', 'different task')
        for seed in (90521, 90522):
            outputs[demand + '-' + str(seed)] = apps.run_task(task, dict(params, seed=seed))
    return dict(nonce=nonce, python=platform.python_version(), arch=platform.machine(),
                kernel_tag=hashlib.sha256((nonce + boot).encode()).hexdigest(),
                apps_sha256=hashlib.sha256(Path(apps.__file__).read_bytes()).hexdigest(),
                outputs=outputs)


def no_injection(config):
    for field in ('emulated_rtt_ms', 'telemetry_delay_ms', 'extra_delay_ms',
                  'decision_delay_s', 'probe_delay_ms', 'loss'):
        check(config.get(field, 0) == 0, 'injection: ' + field)


def validate(inv, matrix, receipts):
    from freshbind.testbed.campaign import expand
    nodes = inv['nodes']
    names = {n['name'] for n in nodes}
    check(len(nodes) in (2, 3) and len(nodes) == len(names), 'expected 2 or 3 unique workers')
    check(names in ({'mist-ros', 'fog-jetson'}, {'mist-ros', 'fog-jetson', 'site-c'}),
          'use neutral site-c for an independent third worker')
    check(set(receipts) == names | {'controller'}, 'missing or extra receipt')
    ref = receipts['controller']
    check(receipt(ref['nonce']) == ref, 'run validation on the original controller')
    tags = set()
    for rec in receipts.values():
        for key in ('nonce', 'apps_sha256', 'outputs'):
            check(rec[key] == ref[key], 'cross-host mismatch: ' + key)
        tag = rec['kernel_tag']
        check(len(tag) == 64 and tag not in tags, 'missing or shared kernel identity')
        tags.add(tag)
    no_injection(inv)
    for n in nodes:
        no_injection(n)
        check(isinstance(n.get('ssh'), str) and n['ssh'].strip(), 'local execution fallback')
        host = n['host'].strip().lower()
        check(host and host not in ('localhost','::1','0.0.0.0','::',inv['controller_host'].lower())
              and not host.startswith('127.'), 'local worker address')
        check(n.get('slots') == 1, 'pilot requires one service slot')
        check(math.isfinite(n['rtt_ms']) and n['rtt_ms'] > 0, 'missing application RTT')
    for k in ('ssh','host'):
        check(len({n[k].strip().lower() for n in nodes}) == len(nodes), 'duplicate '+k)
    runs = expand(matrix)
    check(runs, 'empty matrix')
    pairs = {}
    for run in runs:
        no_injection(run)
        check(run['policy'] == 'fixed' and run.get('refresh','none') == 'none', 'fixed routes only')
        check(run.get('demand') in ('low','medium') and run['rate'] == 1, 'unexpected workload')
        check('exo_seed' in run and run['interval_s'] == 30, 'explicit schedule required')
        k = (run['block'], run['replicate'], run['demand'])
        common = {a:b for a,b in run.items() if a not in ('arm','fixed_node','run_id')}
        shared, used = pairs.setdefault(k, (common, set()))
        check(shared == common, 'unmatched settings within block')
        check(run['fixed_node'] in names - used, 'wrong or repeated route')
        used.add(run['fixed_node'])
    check(all(s == names for _,s in pairs.values()), 'incomplete block')
    return len(runs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--receipt', metavar='NONCE')
    group.add_argument('--validate', nargs=3, metavar=('INVENTORY','MATRIX','RECEIPT_DIR'))
    args = parser.parse_args()
    if args.receipt is not None:
        print(json.dumps(receipt(args.receipt), sort_keys=True))
    else:
        inv, matrix, folder = map(Path, args.validate)
        records = {f.stem:json.loads(f.read_text()) for f in folder.glob('*.json')}
        count = validate(json.loads(inv.read_text()),json.loads(matrix.read_text()),records)
        print('Static checks passed for %d runs. Site provenance and live routes still require review.' % count)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, AssertionError) as exc:
        sys.exit('BLOCKED: ' + str(exc))
