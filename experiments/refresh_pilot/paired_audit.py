"""Post hoc audit of the 16 runs at a67a9fc. Python 3.9+, stdlib only.

From repository root run python3 experiments/refresh_pilot/paired_audit.py
No extraction or network. Descriptive contrasts only, never a counterfactual
latency for an unobserved destination. Positive differences mean higher cost.
"""
from bisect import bisect_right
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean
import tarfile

ARCHIVE = Path('data/refresh-pilot/freshbind-refresh-pilot-raw.tar.gz')
EXPECTED = 'febf706f71947327dfe2d70ab9b64517f8d6c3cb758384757a87cefa18de0ef9'
SUMMARY = Path('analysis/refresh-pilot/refresh_summary.json')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_input():
    require(sha256(ARCHIVE.read_bytes()).hexdigest() == EXPECTED, 'Unexpected input archive')
    with tarfile.open(ARCHIVE, 'r:gz') as t:
        return {m.name: t.extractfile(m).read() for m in t if m.isfile() and
                (m.name.endswith(('/clock_monitor.jsonl', '/run.json', '/nodes.json',
                                  '/requests.jsonl', '/decisions.jsonl')) or
                 ('/truth/truth-' in m.name and m.name.endswith('.jsonl')))}


def lines(data):
    return [json.loads(line) for line in data.splitlines() if line.strip()]


def clock_corrector(log):
    # D4: minimum RTT per burst, interpolate node minus controller in seconds.
    bursts = defaultdict(list)
    for r in lines(log):
        if r['ok']:
            bursts[r['node'], r['burst_t']].append(r)
    offsets = defaultdict(dict)
    for (node, t), burst in bursts.items():
        offsets[node][t] = min(burst, key=lambda r: r['rtt_ms'])['offset_ms'] / 1000
    times = {n: sorted(o) for n, o in offsets.items()}

    def correct(n, t):
        if n == 'cloud-luffyub':
            return t
        ts = times[n]
        i = bisect_right(ts, t)
        a, b = ts[max(0, i-1)], ts[min(i, len(ts)-1)]
        if min(abs(a-t), abs(b-t)) > 30:
            return t  # original D4 fallback for uncovered samples
        w = (t-a)/(b-a) if b > a else 0
        return t - (offsets[n][a] + w*(offsets[n][b] - offsets[n][a]))
    return correct


def service(points, us_per_point, cpu):
    require(0 <= cpu <= 100, 'CPU outside physical domain')
    factor = 1 / (1 - cpu/100) if cpu <= 95 else 20 + 4*(cpu-95)
    return points * us_per_point / 1000 * factor


def audit_run(files, prefix, correct, bins, pi_routes, ref):
    run = json.loads(files[prefix+'run.json'])['run']
    nodes = {n['name']: n for n in json.loads(files[prefix+'nodes.json'])}
    truth = {}
    for n in nodes:
        rows = lines(files[prefix+'truth/truth-'+n+'.jsonl'])
        series = sorted((correct(n, r['ts']), r['cpu']) for r in rows)
        truth[n] = list(zip(*series))
    requests = lines(files[prefix+'requests.jsonl'])
    req = {r['req_id']: r for r in requests}
    decisions = lines(files[prefix+'decisions.jsonl'])
    out = {}
    for d in decisions:
        key, chosen = d['req_id'], d['node']
        q = req[key]
        require(key not in out and q['ok'] and d['ok'] and q['node'] == chosen, key)
        e2e = 1000*(q['t_reply'] - q['t_gen'])
        execution = 1000*(d['t_exec_end'] - d['t_exec_start'])
        costs, cpus = {}, {}
        for n, v in nodes.items():
            ts, cpu = truth[n]
            i = bisect_right(ts, d['t_decision_start']) - 1
            require(i >= 0, 'Missing prior sample')
            cpus[n] = cpu[i]
            costs[n] = v['rtt_ms'] + service(q['params']['points'], v['us_per_point'], cpu[i])
        pi = 'mist-ros'
        if 80 <= cpus[pi] < 90:
            pi_routes[chosen].append((d['snapshot'][pi]['last_cpu'],
                                      d['snapshot'][pi]['cost'],
                                      costs[pi], e2e))
        u = cpus[chosen]
        rtt = nodes[chosen]['rtt_ms']
        score = d['snapshot'][chosen]['cost'] - rtt
        bucket = min(9, int(u//10))*10
        bins[chosen, bucket].append((u, execution, score, costs[chosen]-rtt))
        plan = [q[k] for k in ('offset_s', 'task', 'params', 'demand', 'deadline_ms')]
        out[key] = dict(node=chosen, e2e=e2e, plan=plan, probe=d['refresh']['asked'],
                        regret=costs[chosen] - min(costs.values()))
    require(len(out) == len(requests) == len(decisions) == 299, 'Unexpected count')
    for key, metric in [('e2e', 'e2e_ms'), ('regret', 'modelled_regret_true_cpu_ms_clockcorr')]:
        require(abs(mean(r[key] for r in out.values()) - ref[metric]['mean']) < 1e-8,
                'Published mean mismatch '+run['run_id']+' '+metric)
    return (run['block'], run['refresh']), out


def contrast(discard, reuse):
    require(discard.keys() == reuse.keys(), 'Request IDs')
    groups = defaultdict(list)
    delta = []
    for k, a in discard.items():
        b = reuse[k]
        require(a['plan'] == b['plan'] and a['probe'] == b['probe'], 'Pair mismatch '+k)
        diff = b['e2e']-a['e2e']
        groups[a['node']+' -> '+b['node']].append(diff)
        delta.append(b['regret']-a['regret'])
    n = len(delta)
    return dict(n=n, probes=sum(bool(r['probe']) for r in reuse.values()),
                delta_model_regret_ms=mean(delta),
                delta_e2e_ms=mean(r['e2e'] for r in reuse.values()) -
                             mean(r['e2e'] for r in discard.values()),
                by_route={k: dict(n=len(ds), contribution_ms=sum(ds)/n)
                          for k, ds in groups.items()})


def main():
    files = read_input()
    correct = clock_corrector(files['refresh-pilot/clock_monitor.jsonl'])
    refs = {r['run_id']: r for r in json.loads(SUMMARY.read_bytes())['runs']}
    bins, runs, pi_routes = defaultdict(list), {}, defaultdict(list)
    for rid, ref in sorted(refs.items()):
        prefix = 'refresh-pilot/campaign/'+rid+'/'
        key, rows = audit_run(files, prefix, correct, bins, pi_routes, ref)
        runs[key] = rows
    require(len(runs) == len(refs) == 16, 'Expected 16 cells')
    contrasts = {b: contrast(runs[b, 'periodic_discard'], runs[b, 'periodic_reuse'])
                 for b in sorted({b for b, _ in runs})}
    changed = {}
    for period in ('T5', 'T30'):
        for mode in ('none', 'age', 'periodic_discard', 'periodic_reuse'):
            a, b = runs[period+'-d0', mode], runs[period+'-d20', mode]
            require(a.keys() == b.keys() and all(a[k]['plan'] == b[k]['plan'] for k in a),
                    'Different requests across probe delays')
            changed[period+' '+mode] = sum(a[k]['node'] != b[k]['node'] for k in a)
    table = []
    for (node, lower), values in sorted(bins.items()):
        u, execution, score, model = map(mean, zip(*values))
        table.append(dict(node=node, cpu_bin_lower=lower, n=len(values), cpu_pct=u,
                          worker_ms=execution, snapshot_service_ms=score,
                          reference_cpu_service_ms=model))
    pi_summary = {}
    for dest, vs in pi_routes.items():
        last, score, reference, e2e = map(mean, zip(*vs))
        pi_summary[dest] = dict(n=len(vs), pi_last_cpu_pct=last,
                                pi_last_min_pct=min(v[0] for v in vs),
                                pi_last_max_pct=max(v[0] for v in vs),
                                pi_snapshot_total_ms=score,
                                pi_reference_total_ms=reference, actual_chosen_e2e_ms=e2e)
    print(json.dumps(dict(pi_reference_80_to_90_by_destination=pi_summary,
                          sha256=EXPECTED, runs=len(runs), requests=sum(map(len, runs.values())),
                          reuse_minus_discard=contrasts, routes_changed_d0_vs_d20=changed,
                          chosen_nodes_only=table), sort_keys=True, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
