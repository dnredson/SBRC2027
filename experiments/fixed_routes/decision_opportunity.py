"""Post-hoc route opportunity screen. Python >= 3.9, standard library.

Run at repository root. Reads fixed routes only, never the dynamic arm or smoke.
Outcomes come from different runs, not simultaneous potential outcomes.
No probe penalty, deployment, model fitting or experiment authorization.
"""
import argparse
import hashlib
import json
import tarfile
from pathlib import Path
from statistics import mean

PI, JET, CLOUD = 'mist-ros', 'fog-jetson', 'cloud-luffyub'
NODES = (PI, JET, CLOUD)
DIGEST = '3b7cad877f0dc4878051cafac2ba0bd13afe0a7e76591c999ef8e14a5ac090ef'


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def read_runs(path):
    require(hashlib.sha256(path.read_bytes()).hexdigest() == DIGEST, 'Archive hash mismatch')
    with tarfile.open(path, 'r:gz') as tf:
        raw = {f.name: tf.extractfile(f).read() for f in tf
               if f.isfile() and f.name.startswith('fixed-routes/campaign/')
               and f.name.endswith(('/requests.jsonl', '/run.json', '/decisions.jsonl'))}
    blocks = {}
    for name in sorted(raw):
        if not name.endswith('/run.json'):
            continue
        run = json.loads(raw[name])['run']
        if run['policy'] != 'fixed':
            continue
        node = run['fixed_node']
        runs = blocks.setdefault(run['block'], {})
        require(node in NODES and node not in runs and run['interval_s'] == 30, 'Cell mismatch')
        prefix = name[:-len('run.json')]
        req = [json.loads(r) for r in raw[prefix+'requests.jsonl'].splitlines() if r.strip()]
        dec = [json.loads(r) for r in raw[prefix+'decisions.jsonl'].splitlines() if r.strip()]
        decisions = {r['req_id']: r for r in dec}
        require(len(req) == len(dec) == len(decisions) == 299, 'Rows missing or duplicated')
        records = runs[node] = {}
        for q in req:
            k = q['req_id']
            d = decisions[k]
            require(k not in records and q['node'] == d['node'] == node and q['ok'] and d['ok'],
                    'Identity or delivery error')
            require(q['params']['points'] == 1300 and not d['refresh']['asked'], 'Scenario mismatch')
            records[k] = dict(plan=[q[t] for t in ('offset_s', 'demand', 'params', 'deadline_ms', 'task')],
                              wall=1000*(q['t_reply']-q['t_gen']), mono=q['e2e_mono_ms'],
                              dispatch=d['dispatch_mono_ms'], u=d['snapshot'][node]['last_cpu'])
    require(set(blocks) == {'S83101','S83102','S83103','S83104'}, 'Blocks missing')
    for runs in blocks.values():
        require(set(runs) == set(NODES), 'Routes missing')
        for n in NODES:
            require(runs[n].keys() == runs[PI].keys() and
                    all(runs[n][k]['plan'] == runs[PI][k]['plan'] for k in runs[PI]), 'Bad match')
    return blocks


def predict(m, u):
    model = m['model']
    lo, hi = model['domain_u']
    if m['chosen'] == 'const' or not (lo <= u <= hi):
        return m['net_ms'] + model['const']['c']
    p = model['pwl']
    return m['net_ms'] + p['a'] + p['b1']*min(p['u0'], u) + p['b2']*max(0, u-p['u0'])


def screen(runs, metric, models):
    ids = sorted(runs[PI])
    pi, jet, cloud = [[runs[n][k][metric] for k in ids] for n in NODES]
    paired = [min(j,c) for j,c in zip(jet,cloud)]
    winner = [j < c for j,c in zip(jet,cloud)]
    est = [predict(models[JET+'/M1'], runs[JET][k]['u']) <
           predict(models[CLOUD+'/M1'], runs[CLOUD][k]['u']) for k in ids]
    projected = [j if use_jet else c for j,c,use_jet in zip(jet,cloud,est)]
    out_of_range = 0
    for n in (JET, CLOUD):
        low, high = models[n+'/M1']['model']['domain_u']
        out_of_range += sum(not (low <= runs[n][k]['u'] <= high) for k in ids)
    return dict(n=len(ids), out_of_range_inputs=out_of_range, pi_wins=sum(p < v for p,v in zip(pi,paired)),
                pi_ms=mean(pi), jetson_ms=mean(jet), cloud_ms=mean(cloud),
                jetson_wins=sum(winner), cloud_wins=sum(j > c for j,c in zip(jet,cloud)),
                cloud_faster_by_3ms_or_more=sum(j-c >= 3 for j,c in zip(jet,cloud)),
                jetson_faster_by_3ms_or_more=sum(c-j >= 3 for j,c in zip(jet,cloud)),
                changes_of_observed_winner=sum(a != b for a,b in zip(winner,winner[1:])),
                min_by_id_ms=mean(paired), best_fixed_minus_min_ms=min(mean(jet),mean(cloud))-mean(paired),
                jetson_minus_min_ms=mean(jet)-mean(paired),
                m1_T30_projected_jetson=sum(est), m1_T30_projected_ms=mean(projected),
                m1_T30_projected_minus_jetson_ms=mean(projected)-mean(jet),
                m1_T30_projected_minus_min_ms=mean(projected)-mean(paired))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--archive', type=Path, default=Path('data/fixed-routes/freshbind-fixed-routes-raw.tar.gz'))
    ap.add_argument('--models', type=Path, default=Path('models/service-v1/service_models.json'))
    args = ap.parse_args()
    blocks = read_runs(args.archive)
    require(hashlib.sha256(args.models.read_bytes()).hexdigest() ==
            '3f902054074a8f082ce09c568a0388819d717c44ec164ce9e601bc38ad765274',
            'Model artifact mismatch')
    models = json.loads(args.models.read_bytes())['frozen']
    results = {}
    for metric in ('wall','mono','dispatch'):
        rows = {b:screen(runs,metric,models) for b,runs in sorted(blocks.items())}
        avg = {k:mean(row[k] for row in rows.values()) for k in rows['S83101'] if k.endswith('_ms')}
        counts = {k:sum(row[k] for row in rows.values()) for k in rows['S83101'] if not k.endswith('_ms')}
        results[metric] = dict(by_seed=rows, equal_weight_means_ms=avg, sums=counts)
    print(json.dumps(dict(archive_sha256=DIGEST,models_sha256=hashlib.sha256(args.models.read_bytes()).hexdigest(),
                          results=results), indent=2,sort_keys=True,allow_nan=False))


if __name__ == '__main__':
    main()
