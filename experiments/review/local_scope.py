"""Descriptive subset of historical CPU runs. No interpolation of missing sites.

Run at the experimental repository root. Python 3.9+, standard library only.
The controller and local background processes were still active in these data.
"""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import mean
import csv
import json
import math
import tarfile

PI, JET, DESKTOP = 'mist-ros', 'fog-jetson', 'cloud-luffyub'
ROUTES = {
    'fixed-routes': ('low', 1300, 24, 130, 83101, 4,
                     '3b7cad877f0dc4878051cafac2ba0bd13afe0a7e76591c999ef8e14a5ac090ef'),
    'medium-routes': ('medium', 5100, 48, 500, 85101, 6,
                      'b7d74ead1b9f07d5d29d2ebb1a15fe0adeb118fbbdf84c47a011a9844c88d4d3'),
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read_routes(label):
    demand, points, window, deadline, first, count, digest = ROUTES[label]
    path = Path('data') / label / ('freshbind-'+label+'-raw.tar.gz')
    require(sha256(path.read_bytes()).hexdigest() == digest, 'archive mismatch')
    with tarfile.open(path, 'r:gz') as t:
        raw = {m.name:t.extractfile(m).read() for m in t if m.isfile()
               and m.name.startswith(label+'/campaign/')
               and m.name.endswith(('/run.json','/plan.json','/requests.jsonl','/decisions.jsonl'))}
    pairs = defaultdict(dict)
    local_runs = 0
    for key in sorted(raw):
        if not key.endswith('/run.json'):
            continue
        r = json.loads(raw[key])['run']
        if r['policy'] != 'fixed':
            continue
        root = key[:-8]
        cmd = dict(json.loads(raw[root+'plan.json'])['plan'])
        worker, agent = cmd['worker-'+DESKTOP], cmd['agent-'+DESKTOP]
        require(worker[worker.index('-c')+1]=='7' and worker[worker.index('--slots')+1]=='1'
                and float(agent[agent.index('--extra-delay-ms')+1])==40, 'local setup changed')
        node = r['fixed_node']
        dec = list(map(json.loads,raw[root+'decisions.jsonl'].splitlines()))
        idx = {x['req_id']:x for x in dec}
        require(len(idx)==len(dec)==299, 'decision count')
        require(all(x['node']==node and x.get('emulated_rtt_ms',0)==(80 if node==DESKTOP else 0)
                    for x in dec), 'route/RTT mismatch')
        if node == DESKTOP:
            local_runs += 1
            continue
        b = r['block']
        require(node in (PI,JET) and node not in pairs[b], 'unexpected node or duplicate')
        require(r['rate']==1 and r['interval_s']==30 and r['refresh']=='none', 'scenario drift')
        rows = pairs[b][node] = {}
        for q in map(json.loads,raw[root+'requests.jsonl'].splitlines()):
            rid = q['req_id']
            d = idx[rid]
            require(rid not in rows and q['ok'] and d['ok'] and q['node']==node, 'delivery mismatch')
            require(q['demand']==demand and q['params']['points']==points and q['params']['window']==window
                    and q['task']=='agri_ts' and q['deadline_ms']==deadline, 'different task')
            require(0 < q['e2e_mono_ms'] <= deadline and d['exec_mono_ms'] > 0, 'latency')
            rows[rid] = (q['offset_s'],q['params'],q['e2e_mono_ms'],d['exec_mono_ms'])
        require(rows.keys()==idx.keys(), 'incomplete requests')
    require(set(pairs)=={'S%d'%i for i in range(first,first+count)} and local_runs==count, 'block set')
    result = {}
    for b,routes in sorted(pairs.items()):
        a,c = routes[PI],routes[JET]
        require(a.keys()==c.keys() and all(a[i][:2]==c[i][:2] for i in a), 'unmatched request')
        pi,jet = [[r[i][2] for i in sorted(a)] for r in (a,c)]
        result[b] = dict(pairs=len(pi), pi_wins=sum(x<y for x,y in zip(pi,jet)),
                         pi_e2e_ms=mean(pi),jetson_e2e_ms=mean(jet),
                         pi_service_ms=mean(x[3] for x in a.values()),
                         jetson_service_ms=mean(x[3] for x in c.values()),
                         gap_ms=mean(jet)-mean(pi),
                         G_ms=min(mean(pi),mean(jet))-mean(min(x,y) for x,y in zip(pi,jet)))
    return dict(blocks=result, excluded_desktop_runs=local_runs,
                equal_weight_ms={k:mean(r[k] for r in result.values()) for k in result[b] if k.endswith('_ms')},
                pairs=sum(r['pairs'] for r in result.values()),pi_wins=sum(r['pi_wins'] for r in result.values()))


def prediction():
    base = Path('analysis/e06b')
    with (base/'p2_per_run.csv').open(newline='') as f:
        rows = list(csv.DictReader(f))
    ref = json.loads((base/'confirmatory_summary.json').read_bytes())['P2']
    require(len(rows)==len({r['run'] for r in rows})==120,'unexpected P2 inputs')
    out = {}
    for model in ('te_a','te_b','gb_rel_b'):
        by_block = defaultdict(list)
        for row in rows:
            by_block[row['block']].append(float(row['mae_'+model])-float(row['mae_age_only']))
        require(len(by_block)==12 and all(len(x)==10 for x in by_block.values()),'P2 blocks')
        diff = {k:mean(v) for k,v in by_block.items()}
        require(all(math.isclose(v,ref[model]['diffs'][k],abs_tol=1e-9) for k,v in diff.items()),'P2 mismatch')
        sub = {k:v for k,v in diff.items() if k.startswith(('ros-','jetson-'))}
        require(len(sub)==8,'edge subset')
        out[model] = dict(by_block_pp=sub, lower_mae_blocks=sum(d<0 for d in sub.values()),
                          mean_change_pp=mean(sub.values()))
    return out


def service():
    cal = json.loads(Path('analysis/service-calibration/calibration_summary.json').read_bytes())
    rows = [s for s in cal['steps'] if s['device'] in (PI,JET)]
    require(cal['all_checks_ok'] and len(rows)==72,'E-S steps')
    groups = defaultdict(list)
    for r in rows:
        groups[(r['device'],r['mechanism'],r['level'])].append(r['exec_ms']['median'])
    require(len(groups)==24 and all(len(x)==3 for x in groups.values()),'E-S cells')
    return {'%s/%s/%d'%k:mean(v) for k,v in groups.items()}


if __name__=='__main__':
    print(json.dumps(dict(scope='Historical CPU only, descriptive subset, no cloud inference',
                          routes={label:read_routes(label) for label in ROUTES},
                          e06b_edge_sensitivity=prediction(),service_mean_of_step_medians_ms=service()),
                     sort_keys=True,indent=2,allow_nan=False))
