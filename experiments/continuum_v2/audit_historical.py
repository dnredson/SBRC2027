"""Independent audit of the historical fixed-route archives (continuum-v2, 22/12/2026).

Re-reads the pinned raw archives WITHOUT reusing experiments/review/local_scope.py and
reports all three historical arms, including the desktop CPU arm ('cloud-luffyub') that
the site-replication subset excluded.  Descriptive only: the desktop arm carried a
programmed 80 ms sleep (40 ms each way) and shared the host with client and controller.

Run from the repository root: python3 experiments/continuum_v2/audit_historical.py
Standard library only.
"""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import mean, median
import json
import tarfile

PI, JET, DESK = 'mist-ros', 'fog-jetson', 'cloud-luffyub'
BLOCKS = {'fixed-routes': {'S%d' % i for i in range(83101, 83105)},
          'medium-routes': {'S%d' % i for i in range(85101, 85107)}}
ARCHIVES = {
    'fixed-routes': '3b7cad877f0dc4878051cafac2ba0bd13afe0a7e76591c999ef8e14a5ac090ef',
    'medium-routes': 'b7d74ead1b9f07d5d29d2ebb1a15fe0adeb118fbbdf84c47a011a9844c88d4d3',
}


def q(xs, p):
    xs = sorted(xs)
    k = (len(xs) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def load(label, digest):
    path = Path('data') / label / ('freshbind-' + label + '-raw.tar.gz')
    assert sha256(path.read_bytes()).hexdigest() == digest, 'archive mismatch'
    runs = defaultdict(dict)
    with tarfile.open(path, 'r:gz') as t:
        files = {m.name: t.extractfile(m).read() for m in t if m.isfile() and '/campaign/' in m.name
                 and m.name.endswith(('/run.json', '/decisions.jsonl', '/plan.json'))}
    for key in sorted(files):
        if not key.endswith('/run.json'):
            continue
        r = json.loads(files[key])['run']
        if r['policy'] != 'fixed' or r['block'] not in BLOCKS[label]:
            continue   # smoke blocks (e.g. S83191) are excluded, as in the registered analyses
        root = key[:-len('run.json')]
        decs = [json.loads(x) for x in files[root + 'decisions.jsonl'].splitlines()]
        plan = dict(json.loads(files[root + 'plan.json'])['plan'])
        runs[r['block']][r['fixed_node']] = dict(run=r, decs={d['req_id']: d for d in decs}, plan=plan)
    return runs


def summarise(label, runs):
    out = dict(blocks={}, notes=[])
    tot = defaultdict(int)
    for b, arms in sorted(runs.items()):
        assert set(arms) == {PI, JET, DESK}, (b, sorted(arms))
        ids = set.intersection(*(set(a['decs']) for a in arms.values()))
        row = {}
        e2e = {}
        for node, a in arms.items():
            d = [a['decs'][i] for i in sorted(ids)]
            assert all(x['ok'] and x['node'] == node for x in d)
            handler = [x['handler_mono_ms'] for x in d]
            exe = [x['exec_mono_ms'] for x in d]
            wan = [x.get('emulated_rtt_ms', 0.0) for x in d]
            e2e[node] = handler
            row[node] = dict(handler_mean_ms=mean(handler), handler_p95_ms=q(handler, .95),
                             exec_mean_ms=mean(exe), exec_p95_ms=q(exe, .95),
                             programmed_sleep_ms=mean(wan),
                             handler_minus_sleep_mean_ms=mean(h - w for h, w in zip(handler, wan)))
        n = len(ids)
        wins3 = defaultdict(int)
        wins_nosleep = defaultdict(int)
        for k, i in enumerate(sorted(ids)):
            best = min(e2e, key=lambda nd: e2e[nd][k])
            wins3[best] += 1
            ns = {nd: e2e[nd][k] - (arms[nd]['decs'][i].get('emulated_rtt_ms', 0.0)) for nd in e2e}
            wins_nosleep[min(ns, key=ns.get)] += 1
        # retrospective best-per-request gain over best fixed arm, three arms, with and without the programmed sleep
        def gain(sub_sleep):
            vals = {nd: [e2e[nd][k] - (arms[nd]['decs'][i].get('emulated_rtt_ms', 0.0) if sub_sleep else 0)
                         for k, i in enumerate(sorted(ids))] for nd in e2e}
            best_fixed = min(mean(v) for v in vals.values())
            return best_fixed - mean(min(vals[nd][k] for nd in vals) for k in range(n))
        row.update(pairs=n, wins_3arm=dict(wins3), wins_3arm_without_programmed_sleep=dict(wins_nosleep),
                   G3_ms=gain(False), G3_without_sleep_ms=gain(True))
        out['blocks'][b] = row
        for nd, c in wins3.items():
            tot['wins_' + nd] += c
        tot['pairs'] += n
    out['totals'] = dict(tot)
    out['equal_weight'] = {
        nd: {k: mean(out['blocks'][b][nd][k] for b in out['blocks'])
             for k in ('handler_mean_ms', 'exec_mean_ms', 'handler_minus_sleep_mean_ms', 'programmed_sleep_ms')}
        for nd in (PI, JET, DESK)}
    out['equal_weight']['G3_ms'] = mean(out['blocks'][b]['G3_ms'] for b in out['blocks'])
    out['equal_weight']['G3_without_sleep_ms'] = mean(out['blocks'][b]['G3_without_sleep_ms'] for b in out['blocks'])
    return out


if __name__ == '__main__':
    res = {label: summarise(label, load(label, d)) for label, d in ARCHIVES.items()}
    print(json.dumps(dict(scope='Historical CPU fixed routes, three arms, descriptive; desktop arm had a programmed '
                                '80 ms sleep and shared the controller host', routes=res),
                     sort_keys=True, indent=2, allow_nan=False))
