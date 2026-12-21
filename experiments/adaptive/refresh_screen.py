"""Exploratory offline diagnostic on archived E0.6b traces. Python 3 + NumPy.

Run from repo root: python3 experiments/adaptive/refresh_screen.py > /tmp/screen.csv
No model training or network access. Rankings use hindsight quantiles of scores,
never of outcomes, except for the explicitly clairvoyant bound. The separate
--stream mode uses causal thresholds and caches probe replies.
"""
import csv
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import numpy as np

ARCHIVE = Path("data/e06b/freshbind-e06b-raw.tar.gz")
SHA = "1a9464e05e9293af5ca117299d67dd80e209ee54c40ce74414e43170d706f988"
NODES = ("ros", "jetson", "luffyub")
RTT = np.array([2.7, 6.1, 80.2])
US_PER_POINT = np.array([12.55, 39.1, 0.79])
LAGS = (1, 4, 8, 20, 40, 60, 120)  # ticks of 250 ms
SEEDS = (20261221, 20261222, 20261223, 20261224, 20261225)


def load(path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != SHA:
        raise ValueError("Unexpected E0.6b archive digest")
    records = {node: [] for node in NODES}
    schedules = set()
    with tarfile.open(path, "r:gz") as archive:
        for member in sorted(archive.getmembers(), key=lambda m: m.name):
            if not member.isfile() or not member.name.endswith(".csv"):
                continue
            lines = archive.extractfile(member).read().splitlines()
            meta = json.loads(lines[0][6:])
            assert lines[-1].startswith(b"#END") and len(lines) == 1203
            vals = np.loadtxt(io.BytesIO(b"\n".join(lines[2:-1])),
                              usecols=(0, 2), delimiter=",")
            assert np.all(np.diff(vals[:, 0]) > 0) and np.isfinite(vals).all()
            assert np.all((0 <= vals[:, 1]) & (vals[:, 1] <= 100))
            schedules.add(meta["schedule_sha256"])
            records[meta["device"]].append(vals[:, 1])
    assert len(schedules) == 120
    cpu = np.array([records[node] for node in NODES])
    assert cpu.shape == (3, 40, 1200)
    return cpu


def curves(cpu):
    # D at each observation, trailing 480 samples. Only full windows are used.
    data = []
    for lag in LAGS:
        diff = np.abs(cpu[..., lag:] - cpu[..., :-lag])
        sums = np.pad(diff.cumsum(axis=-1), ((0, 0), (0, 0), (1, 0)))
        val = (sums[..., 480-lag:] - sums[..., :-(480-lag)]) / (480-lag)
        data.append(np.rint(2 * val) / 2)
    return np.stack(data, axis=-1)


def inputs(cpu, curve, seed, period):
    # All runs used once per node per matching. Nominal grid, not wall clock.
    rng = np.random.default_rng(seed)
    ids = np.stack([rng.permutation(40) for _ in NODES], axis=-1)[:, None, :]
    phase = rng.integers(0, 4, size=(40, 1, 3)) * period
    t = np.arange(600, 1200)[None, :, None]
    step = 4 * period
    obs = t - (t - phase) % step
    node = np.arange(3)
    assert obs.min() >= 479 and np.all(obs <= t)
    age = t - obs
    truth = cpu[node, ids, t].reshape(-1, 3)
    last = cpu[node, ids, obs].reshape(-1, 3)
    age = age.reshape(-1, 3)
    D = curve[node, ids, obs-479].reshape(-1, 3, len(LAGS))
    w = np.stack([np.interp(np.arange(step), (0,)+LAGS, e)
                  for e in np.eye(8)[1:]], axis=-1)
    te_b = np.sum(D * w[age], axis=-1)
    past = obs[..., None] - step * np.arange(8)
    hist = cpu[node[:, None], ids[..., None], np.maximum(past, 0)]
    valid = past[..., 1:] >= 0
    d1 = np.sum(abs(np.diff(hist, axis=-1)) * valid, axis=-1) / valid.sum(axis=-1)
    te_a = d1.reshape(-1, 3) * age / step
    return last, age / 4, te_a, te_b, truth


def cost(u, points, cap=False):
    u = np.clip(u, 0., 100.)
    c = 100. / (100. - np.minimum(u, 95.)) + 4. * np.maximum(u-95., 0.)
    if cap:
        c = np.minimum(c, 20.)
    return RTT + (points * US_PER_POINT / 1000.) * c


def priorities(x, age, a, b, points):
    est = cost(x, points)
    top2 = est.argsort(axis=1, kind="stable")[:, :2]
    row = np.arange(len(x))
    lead, other = top2.T
    gap = est[row, other] - est[row, lead]
    oldest = age[:, :2].max(axis=1)
    scores = {"age": oldest, "gap": -gap, "age_gap": oldest/(gap+1.)}
    # One-step scenarios. Only the two queried edges can change their estimates.
    # Rank by opportunity cost if the current winner becomes worse, or a rival
    # improves. Units are ms. No distribution or calibrated probability implied.
    for key, delta in (("te_a", a), ("te_b", b)):
        shift = delta.copy()
        shift[:, 2] = 0.
        shift[row, lead] *= -1.
        scenario = cost(x-shift, points)
        scores[key] = scenario[row, lead] - scenario.min(axis=1)
    return scores, lead


def screen(cpu, curve, seed, period, points):
    x, age, a, b, y = inputs(cpu, curve, seed, period)
    scores, lead = priorities(x, age, a, b, points)
    truth = cost(y, points)
    r = np.arange(len(y))
    base = truth[r, lead]
    # Parallel probes of BOTH edge nodes. Cloud snapshot stays unchanged.
    observed = x.copy()
    observed[:, :2] = y[:, :2]
    refreshed = cost(observed, points).argmin(axis=1)
    saving = base - truth[r, refreshed]
    assert np.all(saving <= base - truth.min(axis=1) + 1e-9)
    rng = np.random.default_rng(seed + 100)
    scores.update(random=np.zeros(len(y)), privileged=saving)
    tie = rng.random(len(y))
    order = {name: np.lexsort((tie, -s)) for name, s in scores.items()}
    for quota in (0., .10, .25, 1.):
        n = round(quota * len(y))
        ranks = order if 0 < quota < 1 else {"always" if quota else "never": r}
        for name, rank in ranks.items():
            ix = rank[:n]
            for delay in (6.1, 26.1):
                total = base.copy()
                total[ix] += delay - saving[ix]
                yield dict(seed=seed, T_s=period, points=points, probe_ms=delay,
                           quota=quota, score=name, states=len(y), probe_pairs=n,
                           switches=int((lead[ix] != refreshed[ix]).sum()),
                           net_wins=int((saving[ix] > delay).sum()),
                           gross_per_probe_ms=saving[ix].mean() if n else 0.,
                           mean_ms=total.mean(), p95_ms=np.percentile(total, 95),
                           net_saved_ms=(base-total).mean(),
                           perfect_free_upper_ms=(base-truth.min(axis=1)).mean())


def stream(cpu, curve, seed, period, points, cap, threshold, mode):
    """One isolated request per second. Probe replies cached until superseded."""
    rng = np.random.default_rng(seed)
    ids = np.stack([rng.permutation(40) for _ in NODES], axis=-1)
    phase = rng.integers(0, 4, size=(40, 3)) * period
    step = 4 * period
    row = np.arange(40)
    node = np.arange(3)
    cached = np.full_like(ids, -1)
    tokens = np.zeros(len(ids))
    events = []
    # Precompute periodic EWMA for the optional fixed-policy baseline.
    state = np.zeros_like(ids, dtype=float)
    prev = np.full_like(ids, -1)
    for t in range(0, 1200, 4):
        obs = t - (t - phase) % step
        fresh = obs > prev
        state = np.where(fresh, np.where(prev < 0, cpu[node, ids, obs.clip(min=0)],
                                         .3 * cpu[node, ids, obs.clip(min=0)] + .7 * state), state)
        prev = np.maximum(prev, obs)
        if t < 600:
            continue
        if mode == "periodic_no_reuse":
            cached.fill(-1)
        seen = np.maximum(cached, obs)
        x = cpu[node, ids, seen]
        est = cost(x, points, cap)
        top = est.argsort(axis=1, kind="stable")
        best = top[:, 0]
        gap = est[row, top[:, 1]] - est[row, best]
        age = (t-seen)/4
        # Token bucket: one parallel probe pair per four requests on average,
        # capacity one pair. Starts empty. Same ceiling for selective rules.
        tokens = np.minimum(tokens+.25, 1.)
        if mode == "te_b":
            d = curve[node, ids, seen-479]
            weights = np.stack([np.interp(t-seen, (0,)+LAGS, e)
                                for e in np.eye(8)[1:]], axis=-1)
            b = (d * weights).sum(axis=-1)
            b[:, 2] = 0.
            b[row, best] *= -1
            alt = cost(x-b, points, cap)
            ask = alt[row, best] - alt.min(axis=1) > threshold
        elif mode == "gap":
            ask = gap <= 10
        elif mode == "age":
            ask = age[:, :2].max(axis=1) >= period/2
        elif mode == "age_gap":
            ask = (age[:, :2].max(axis=1) >= period/2) & (gap <= 10)
        elif mode in ("periodic", "periodic_no_reuse", "every"):
            ask = np.ones(40, dtype=bool)
        elif mode in ("lv", "ewma"):
            ask = np.zeros(40, dtype=bool)
            if mode == "ewma":
                best = cost(state, points, cap).argmin(axis=1)
        else:
            raise ValueError(mode)
        if mode != "every":
            ask &= tokens >= 1
            tokens -= ask
        # Answer exactly at the current raw tick, neither edge reports the future.
        # Re-evaluate all candidates; truth is used for scoring only after action.
        cached[ask, :2] = t
        new = cpu[node, ids, np.maximum(cached, obs)]
        after = np.where(ask, cost(new, points, cap).argmin(axis=1), best)
        actual = cost(cpu[node, ids, t], points, cap)
        events.append(np.column_stack((actual[row, after] + threshold * ask,
                                       ask, best != after, actual.min(axis=1))))
    values = np.vstack(events)
    assert mode == "every" or values[:, 1].mean() <= .25
    return dict(seed=seed, T_s=period, points=points, probe_ms=threshold,
                cost_rule="cap95" if cap else "v2", mode=mode, states=len(values),
                probe_pairs=int(values[:, 1].sum()), switches=int(values[:, 2].sum()),
                mean_ms=values[:, 0].mean(), p95_ms=np.percentile(values[:, 0], 95),
                oracle_ms=values[:, 3].mean())


def streams(cpu, curve):
    for seed in SEEDS:
        for period in (5, 15, 30):
            for points in (1300, 5100, 20000):
                for cap in (False, True):
                    for delay in (6.1, 26.1):
                        for mode in ("lv", "ewma", "every", "periodic", "periodic_no_reuse", "age",
                                     "gap", "age_gap", "te_b"):
                            yield stream(cpu, curve, seed, period, points, cap, delay, mode)


def ranks(cpu, curve):
    for seed in SEEDS:
        for period in (5, 15, 30):
            for points in (1300, 5100, 20000):
                yield from screen(cpu, curve, seed, period, points)


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stream", action="store_true", help="Causal trigger replay with caching")
    args = parser.parse_args()
    cpu = load(ARCHIVE)
    curve = curves(cpu)
    writer = None
    for row in (streams if args.stream else ranks)(cpu, curve):
        if writer is None:
            writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
            writer.writeheader()
        writer.writerow({k: round(float(v), 6) if isinstance(v, np.floating)
                         else v for k, v in row.items()})


if __name__ == "__main__":
    main()
