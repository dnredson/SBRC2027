"""Preflight and descriptive analysis only. Never starts workers, SSH or CPU loads."""
import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path
from statistics import mean
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from freshbind.testbed import campaign

NODES = ('mist-ros', 'fog-jetson', 'cloud-luffyub')
ARMS = ('fixed_pi', 'fixed_jetson', 'fixed_cloud')
PI = NODES[0]


def check(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def fingerprint(item):
    return hashlib.sha256(campaign.canonical(item).encode()).hexdigest()


def design(smoke):
    name = 'medium-routes' + ('-smoke' if smoke else '')
    matrix = read(ROOT / ('configs/testbed/matrix.' + name + '.json'))
    runs = {(r['block'], r['arm']): r for r in campaign.expand(matrix)}
    order = [tuple(k) for k in matrix['explicit_order']]
    seeds = [85190] if smoke else list(range(85101, 85107))
    check(len(order) == len(set(order)) == len(runs) == len(seeds)*3 and set(order) == set(runs), 'Order')
    ordered = [runs[k] for k in order]
    check([r['exo_seed'] for r in ordered] == [s for s in seeds for _ in ARMS], 'Blocks')
    check(all(r['fixed_node'] == NODES[ARMS.index(r['arm'])] and r['policy'] == 'fixed' for r in ordered), 'Route')
    if not smoke:
        check({tuple(a for _, a in order[i:i+3]) for i in range(0, 18, 3)}
              == set(itertools.permutations(ARMS)), 'Balance')
    return matrix, ordered


def commands(plan):
    # Read values only. Never run a command or open a file named by a recorded plan.
    req = plan['reqgen']
    def opts(cmd, keys):
        return {k: cmd[cmd.index('--'+k)+1] for k in keys.split()}
    q = opts(req, 'rate duration demand seed arrivals')
    loads = {name[8:]: opts(cmd, 'generator profile intensity amp-pp device seed duration')
             for name, cmd in plan['plan'] if name.startswith('loadgen-')}
    check(set(loads) == set(NODES), 'Missing node')
    check('--demands-json' not in req and '--deadlines-json' in req, 'Demand override')
    return {'reqgen': q, 'loadgen': loads}


def emit(module, options):
    args = [sys.executable, str(ROOT / 'freshbind/testbed' / (module+'.py')), '--emit-trace']
    for k, v in options.items():
        args.extend(['--'+k, v])
    return json.loads(subprocess.check_output(args, cwd=ROOT))


def traces(smoke):
    matrix, ordered = design(smoke)
    inv = dict(controller_host='127.0.0.1', nodes=[dict(name=n, host='127.0.0.1', port=7100+i)
                                                  for i, n in enumerate(NODES)])
    by_block = {}
    with tempfile.TemporaryDirectory() as tmp:
        for run in ordered:
            campaign.execute(run, inv, tmp, dry=True)
            cmd = commands(read(Path(tmp)/'plan.json'))
            b = run['block']
            check(cmd == by_block.setdefault(b, cmd), 'Plans differ within block')
    out, stamps = {}, {}
    seen = {n:set() for n in NODES}
    for b, cmd in by_block.items():
        q = emit('reqgen', dict(cmd['reqgen'], **{'deadlines-json': str(ROOT/matrix['fixed']['deadlines'])}))
        check(len(q) == (59 if smoke else 299) and all(
            x['params']['points'] == 5100 and x['params']['window'] == 48 and x['deadline_ms'] == 500
            and x['task'] == 'agri_ts' and x['demand'] == 'medium' for x in q), 'Demand or deadline')
        tr = {n:emit('loadgen', cmd['loadgen'][n]) for n in NODES}
        for n, v in tr.items():
            h = fingerprint(v['trace'])
            check(h not in seen[n], 'Duplicate load schedule')
            seen[n].add(h)
        out[b] = (cmd, q, tr)
        stamps[b] = dict(requests=len(q), arrivals=fingerprint(q), loads={n:fingerprint(v) for n,v in tr.items()})
    return ordered, out, dict(matrix=fingerprint(matrix), blocks=stamps, run_ids=[r['run_id'] for r in ordered])


def keyed(path):
    rows = [json.loads(x) for x in path.read_bytes().splitlines() if x.strip()]
    items = {x['req_id']:x for x in rows}
    check(len(rows) == len(items), 'Duplicate request ID')
    return items


def p95(xs):
    if not xs:
        return None
    s = sorted(xs)
    k = (len(s)-1)*.95
    return s[int(k)] + (s[math.ceil(k)] - s[int(k)])*(k-int(k))


def observed(d, idx, run, expected):
    cmd, arrivals, tr = expected
    actual = read(d/'run.json')
    check(actual['run'] == run and actual['order_index'] == idx, 'Unexpected run or position')
    plan = read(d/'plan.json')
    check(commands(plan) == cmd, 'Wrong generator parameters or inventory order')
    nodes = read(d/'nodes.json')
    check([x['name'] for x in nodes] == list(NODES) and
          [x['emulated_rtt_ms'] for x in nodes] == [0, 0, 80], 'Unexpected topology')
    check((d/'DONE').is_file(), 'Incomplete run')
    req, dec = keyed(d/'requests.jsonl'), keyed(d/'decisions.jsonl')
    check(set(req) == set(dec) == {q['req_id'] for q in arrivals}, 'Missing/extra IDs')
    values, misses, overlaps, failures = [], 0, 0, 0
    execution, queue = [], []
    last_end = -math.inf
    for a in arrivals:
        q, x = req[a['req_id']], dec[a['req_id']]
        check(all(q[k] == v for k,v in a.items()), 'Plan mismatch including task seed')
        check(x['node'] == run['fixed_node'] and not (x.get('refresh') or {}).get('asked'), 'Route or probe')
        check(not q['ok'] or (q['node'] == x['node'] and x['ok']), 'Reply mismatch')
        overlaps += int(q['t_gen'] < last_end)
        last_end = max(last_end, q['t_reply'])
        t = q['e2e_mono_ms'] if q['ok'] else None
        if q['ok']:
            execution.append(x['exec_mono_ms'])
            queue.append(1000*(x['t_exec_start']-x['t_worker_recv']))
            check(t is not None and math.isfinite(t) and t >= 0, 'Bad latency')
        failures += int(not q['ok'])
        misses += int(t is None or t > a['deadline_ms'])
        values.append(t)
    ok = [v for v in values if v is not None]
    return values, dict(successes=len(ok), failures=failures, deadline_misses=misses,
                        mean_ms=mean(ok) if ok else None, p95_ms=p95(ok), overlaps=overlaps,
                        service_ms=mean(execution) if execution else None,
                        queue_and_startup_ms=mean(queue) if queue else None,
                        violation_rate=misses/len(arrivals))


def metrics(rows):
    means = {n:mean(r[n] for r in rows) for n in NODES}
    minima = [min(r.values()) for r in rows]
    wins = {n:sum(r[n] == v and list(r.values()).count(v)==1 for r,v in zip(rows,minima)) for n in NODES}
    margin = max(3.0, .05*min(means.values()))
    return dict(n=len(rows), mean_ms=means, wins=wins, margin_ms=margin, ties=len(rows)-sum(wins.values()),
                fixed_best_ms=min(means.values()), hindsight_ms=mean(minima),
                G_ms=min(means.values())-mean(minima))


def analyze(folder, ordered, blocks):
    check(read(folder/'order.json') == [r['run_id'] for r in ordered], 'Order differs')
    check({p.parent.name for p in folder.glob('*/run.json')} == {r['run_id'] for r in ordered}, 'Run set')
    info, data = {}, {}
    end = -math.inf
    for i,r in enumerate(ordered):
        d = folder/r['run_id']
        b,n = r['block'],r['fixed_node']
        check(campaign.verify(str(d)), 'Invalid original manifest '+d.name)
        start = read(d/'plan.json')['t0'] + r['warmup_s']
        check(start >= end, 'Overlapping runs')
        end = start+r['duration_s']
        vals, summary = observed(d,i,r,blocks[b])
        info.setdefault(b,{})[n] = summary
        data.setdefault(b,{})[n] = vals
    result = dict(routes=info, paired={}, blocks=len(blocks))
    clean = True
    for b, (_,arrivals,loads) in blocks.items():
        rows = []
        for i,q in enumerate(arrivals):
            row = {n:data[b][n][i] for n in NODES}
            if None in row.values():
                clean = False
                continue
            k = int(ordered[0]['warmup_s'] + q['offset_s'])
            high = loads[PI]['trace'][k] >= loads[PI]['intensity']
            rows.append(('high' if high else 'low',row))
        groups = {'all':[x for _,x in rows]}
        groups.update({g:[x for s,x in rows if s==g] for g in ('low','high')})
        result['paired'][b] = {g:metrics(x) if x else None for g,x in groups.items()}
    result['complete_pairs_only'] = not clean
    result['overlap_detected'] = any(x['overlaps'] for block in info.values() for x in block.values())
    result['G_equal_weight_ms'] = (mean(x['all']['G_ms'] for x in result['paired'].values())
                                   if clean else None)
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--smoke',action='store_true')
    p.add_argument('--campaign',type=Path)
    args = p.parse_args()
    ordered, data, digests = traces(args.smoke)
    kind = 'smoke' if args.smoke else 'main'
    check(digests == read(HERE/'expected.json')[kind], 'Exogenous trace drift, do not collect')
    result = analyze(args.campaign,ordered,data) if args.campaign else digests
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))


if __name__ == '__main__':
    main()
