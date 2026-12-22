"""Post-hoc standardization of fixed-route means, never a live mixed trial.

Python >= 3.9. Run from repository root. Hash-pinned inputs, no extraction.
Each block is weighted equally inside its own demand class. No cross-day pairing.
"""
from collections import Counter
from hashlib import sha256
import json
from math import isclose, isfinite
from pathlib import Path
from statistics import mean
import tarfile

PI, JET, CLOUD = NODES = ('mist-ros', 'fog-jetson', 'cloud-luffyub')
INPUTS = {
    'low': ('fixed-routes', 1300, 24, 130, range(83101, 83105),
            '3b7cad877f0dc4878051cafac2ba0bd13afe0a7e76591c999ef8e14a5ac090ef'),
    'medium': ('medium-routes', 5100, 48, 500, range(85101, 85107),
               'b7d74ead1b9f07d5d29d2ebb1a15fe0adeb118fbbdf84c47a011a9844c88d4d3'),
}


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def records(demand):
    label, points, window, deadline, seeds, digest = INPUTS[demand]
    path = Path('data') / label / ('freshbind-'+label+'-raw.tar.gz')
    check(sha256(path.read_bytes()).hexdigest() == digest, 'Wrong archive '+label)
    with tarfile.open(path) as tf:
        data = {m.name:tf.extractfile(m).read() for m in tf if m.isfile()
                and m.name.startswith(label+'/campaign/')
                and m.name.endswith(('/run.json','/requests.jsonl','/decisions.jsonl'))}
    cells, versions = {}, Counter()
    for name in sorted(data):
        if not name.endswith('/run.json'):
            continue
        meta = json.loads(data[name])
        run = meta['run']
        if run['policy'] != 'fixed':
            continue
        versions[meta['versions']['git_commit']] += 1
        block, node = run['block'], run['fixed_node']
        routes = cells.setdefault(block,{})
        check(node in NODES and node not in routes and run['exo_seed'] in seeds and
              block == 'S'+str(run['exo_seed']) and run['rate'] == 1 and run['refresh']=='none',
              'Bad route or scenario')
        base = name[:-len('run.json')]
        reqs = list(map(json.loads, data[base+'requests.jsonl'].splitlines()))
        decs = list(map(json.loads, data[base+'decisions.jsonl'].splitlines()))
        dec = {d['req_id']:d for d in decs}
        check(len(reqs) == len(decs) == len(dec) == 299, 'Unexpected count')
        out = routes[node] = {}
        for q in reqs:
            key = q['req_id']
            d = dec[key]
            check(key not in out and q['ok'] and d['ok'] and q['node'] == d['node'] == node
                  and not d['refresh']['asked'], 'Duplicate, failure, probe or wrong destination')
            check(q['task']=='agri_ts' and q['demand']==demand and q['deadline_ms']==deadline and
                  q['params']['points']==points and q['params']['window']==window, 'Task drift')
            ms = q['e2e_mono_ms']
            check(isfinite(ms) and 0 < ms <= deadline, 'Unexpected latency or deadline violation')
            out[key] = (q['offset_s'], q['params'], ms)
    check(set(cells)=={'S'+str(i) for i in seeds}, 'Block set')
    return cells, versions


def summarize(demand):
    cells, versions = records(demand)
    blocks = {}
    for b, routes in sorted(cells.items()):
        check(set(routes)==set(NODES), 'Incomplete block')
        ids = sorted(routes[PI])
        check(all(routes[n].keys()==routes[PI].keys() and
                  all(routes[n][k][:2]==routes[PI][k][:2] for k in ids) for n in NODES), 'Plan mismatch')
        times = [{n:routes[n][k][2] for n in NODES} for k in ids]
        means = {n:mean(r[n] for r in times) for n in NODES}
        retrospective = mean(min(r.values()) for r in times)
        wins = {n:sum(all(r[n]<r[j] for j in NODES if j!=n) for r in times) for n in NODES}
        blocks[b] = dict(fixed_ms=means, wins=wins, per_id_min_ms=retrospective,
                         G_ms=min(means.values())-retrospective)
    # Stability diagnostic only: choose using the remaining blocks of this class.
    for b, row in blocks.items():
        train = {n:mean(v['fixed_ms'][n] for k,v in blocks.items() if k!=b) for n in NODES}
        row['heldout_choice'] = min(train,key=train.get)
        row['heldout_ms'] = row['fixed_ms'][row['heldout_choice']]
    if demand == 'medium':
        ref = json.loads(Path('analysis/medium-routes/medium-summary.json').read_bytes())
        for b, row in blocks.items():
            orig = ref['paired'][b]['all']
            check(row['wins']==orig['wins'] and isclose(row['G_ms'],orig['G_ms'],abs_tol=1e-9)
                  and all(isclose(row['fixed_ms'][n],orig['mean_ms'][n],abs_tol=1e-9) for n in NODES),
                  'Medium summary mismatch')
    return dict(blocks=blocks, versions=versions,
                fixed_ms={n:mean(r['fixed_ms'][n] for r in blocks.values()) for n in NODES},
                per_id_min_ms=mean(r['per_id_min_ms'] for r in blocks.values()),
                heldout_ms=mean(r['heldout_ms'] for r in blocks.values()),
                wins={n:sum(r['wins'][n] for r in blocks.values()) for n in NODES})


def standardize(low, med, p):
    # p = assumed fraction of medium requests, not a measured traffic share.
    def mix(a,b):
        return (1-p)*a+p*b
    static = {n:mix(low['fixed_ms'][n],med['fixed_ms'][n]) for n in NODES}
    base = min(static.values())
    by_class = mix(low['heldout_ms'],med['heldout_ms'])
    hindsight = mix(low['per_id_min_ms'],med['per_id_min_ms'])
    return dict(medium_share=p, fixed_ms=static, best_fixed=min(static,key=static.get),
                class_rule_ms=by_class, delta_vs_fixed_ms=base-by_class,
                reduction_pct=100*(base-by_class)/base, per_id_min_ms=hindsight,
                remaining_to_min_ms=by_class-hindsight)


def main():
    low, med = [summarize(c) for c in ('low','medium')]
    lo, hi = low['fixed_ms'], med['fixed_ms']
    edge_advantage = lo[CLOUD]-lo[PI]
    cloud_advantage = hi[PI]-hi[CLOUD]
    check(min(edge_advantage,cloud_advantage)>0 and lo[JET]>lo[PI] and hi[JET]>hi[PI], 'Ordering changed')
    result = dict(input_sha256={k:v[-1] for k,v in INPUTS.items()}, low=low, medium=med,
                  fixed_pi_cloud_tie_medium_fraction=edge_advantage/(edge_advantage+cloud_advantage),
                  standardized=[standardize(low,med,p) for p in (0,.1,.25,.5,.75,.9,1)])
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))


if __name__ == '__main__':
    main()
