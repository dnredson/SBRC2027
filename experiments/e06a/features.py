"""E0.6a causal feature construction for E0.2 + E0.5 (development data).

Replay clock identical to E0.3 (grid ticks with 4 phases per period; each message
carries the last completed sample; decisions at raw sample instants; decision
kept iff the delivered observation is >= 60 s after the first sample).

Scenario A (orchestrator only): statistics of the last K=8 delivered messages
(including the current one).  Scenario B (device-local, transmitted compactly):
statistics of the 4 Hz local samples in (t_obs - W, t_obs], W in {30, 60, 120} s,
including the multi-lag mean absolute difference function
    D(tau) = mean |u(i) - u(i - tau)|  for tau in {0.25, 1, 2, 5, 10, 15, 30} s.
Nothing after t_obs is used for features.  No profile, seed, nominal level or
generator parameter is a feature (they are kept only as grouping metadata).
Targets: risk = |u(t_dec) - u(t_obs)|, cpu = u(t_dec).
"""
import io
import json
import tarfile
from pathlib import Path

import numpy as np

PERIODS = (1, 5, 15, 30)
K_MSG = 8
LAGS_S = (1, 2, 5, 10, 15, 30)
WINDOWS_S = (30, 60, 120)
SAMPLE_S = 0.25
WARMUP_S = 60.0


def replay_index(t, period, phase):
    ticks = np.arange(phase, t[-1] + 1e-9, period)
    sent = np.searchsorted(t, ticks, side="right") - 1
    ticks, sent = ticks[sent >= 0], sent[sent >= 0]
    active = np.searchsorted(ticks, t, side="right") - 1
    valid = np.flatnonzero((active >= 0) & (t[sent[np.maximum(active, 0)]] >= t[0] + WARMUP_S))
    return sent, active[valid], valid


def _windowed(prefix, lo, hi):
    """sum over i in [lo, hi] given prefix p with p[k] = sum_{i<k}."""
    return prefix[hi + 1] - prefix[lo]


def local_features(t, u, obs, window_s):
    """Scenario B features at observation indices `obs` with a W-second local window."""
    n = len(u)
    lo = np.searchsorted(t, t[obs] - window_s, side="right")
    cnt = obs - lo + 1
    pu = np.concatenate([[0.0], np.cumsum(u)])
    pu2 = np.concatenate([[0.0], np.cumsum(u * u)])
    pt = np.concatenate([[0.0], np.cumsum(t)])
    pt2 = np.concatenate([[0.0], np.cumsum(t * t)])
    ptu = np.concatenate([[0.0], np.cumsum(t * u)])
    su, su2 = _windowed(pu, lo, obs), _windowed(pu2, lo, obs)
    st, st2, stu = _windowed(pt, lo, obs), _windowed(pt2, lo, obs), _windowed(ptu, lo, obs)
    mean = su / cnt
    var = np.maximum(su2 / cnt - mean ** 2, 0.0)
    den = st2 - st * st / cnt
    slope = np.where(den > 1e-9, (stu - st * su / cnt) / np.where(den > 1e-9, den, 1), np.nan)
    out = dict(n=cnt.astype(float), mean=mean, std=np.sqrt(var), center=u[obs] - mean, slope=slope)
    # lag-1 (0.25 s) and lag-4 (1 s) autocorrelation within the window
    for k, name in ((1, "ac1"), (4, "ac4")):
        prod = np.zeros(n)
        prod[k:] = u[k:] * u[:-k]
        pp = np.concatenate([[0.0], np.cumsum(prod)])
        m = cnt - k
        ok = m >= 8
        lo_k = np.minimum(lo + k, obs)
        sxy = _windowed(pp, lo_k, obs)
        cov = sxy / np.maximum(m, 1) - mean ** 2
        out[name] = np.where(ok & (var > 1e-9), cov / np.where(var > 1e-9, var, 1), np.nan)
    # multi-lag mean absolute difference D(tau)
    for tau in (SAMPLE_S,) + LAGS_S:
        k = int(round(tau / SAMPLE_S))
        a = np.zeros(n)
        a[k:] = np.abs(u[k:] - u[:-k])
        pa = np.concatenate([[0.0], np.cumsum(a)])
        m = cnt - k
        lo_k = np.minimum(lo + k, obs)
        val = _windowed(pa, lo_k, obs) / np.maximum(m, 1)
        out["D%g" % tau] = np.where(m >= 8, val, np.nan)
    return out


def message_features(t, u, sent):
    """Scenario A features per message j (last K messages, including j)."""
    J = len(sent)
    v, tv = u[sent], t[sent]
    idx = np.arange(J)[:, None] - np.arange(K_MSG)[None, ::-1]      # (J, K) oldest..newest
    ok = idx >= 0
    V = np.where(ok, v[np.maximum(idx, 0)], np.nan)
    T = np.where(ok, tv[np.maximum(idx, 0)], np.nan)
    n = ok.sum(1).astype(float)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.nanmean(V, 1)
        std = np.nanstd(V, 1)
        dif = np.abs(np.diff(V, axis=1))
        mad1 = np.nanmean(dif, 1)
        prev_mean = np.nanmean(V[:, :-1], 1)
        center = v - prev_mean
        tm = np.nanmean(T, 1)
        cov = np.nanmean((T - tm[:, None]) * (V - mean[:, None]), 1)
        vt = np.nanmean((T - tm[:, None]) ** 2, 1)
        slope = np.where((n >= 3) & (vt > 0), cov / vt, np.nan)
        a = V[:, 1:] - mean[:, None]
        b = V[:, :-1] - mean[:, None]
        ac1 = np.where(n >= 4, np.nanmean(a * b, 1) / np.where(std > 1e-9, std ** 2, np.nan), np.nan)
    out = dict(n=n, mean=mean, std=np.where(n >= 2, std, np.nan), mad1=np.where(n >= 2, mad1, np.nan),
               center=np.where(n >= 2, center, np.nan), slope=slope, ac1=ac1)
    for k in (1, 2, 4):
        d = np.full(J, np.nan)
        d[k:] = np.abs(v[k:] - v[:-k])
        out["d%d" % k] = d                                          # |last - k-th previous message|
        # structure function over all message pairs at lag k inside the K window
        pairs = np.abs(V[:, k:] - V[:, :-k])
        with np.errstate(invalid="ignore"):
            out["D%d" % k] = np.nanmean(pairs, 1) if pairs.shape[1] else np.full(J, np.nan)
    return out


def trace_rows(t, u, meta, rng, per_period, need_cpu=True):
    """All replays of one trace; returns a dict of decision-row arrays (subsampled)."""
    parts = []
    for period in PERIODS:
        rows_p = []
        for phase in np.arange(4) * period / 4:
            sent, msg_of_dec, dec = replay_index(t, period, phase)
            obs_all = sent
            A = message_features(t, u, sent)
            Bw = {w: local_features(t, u, obs_all, w) for w in WINDOWS_S}
            obs = obs_all[msg_of_dec]
            r = dict(period_s=np.full(len(dec), float(period)), phase_s=np.full(len(dec), float(phase)),
                     decision_row=dec + 2, observation_row=obs + 2,
                     age_s=t[dec] - t[obs], last_cpu=u[obs], target=np.abs(u[dec] - u[obs]), cpu_dec=u[dec])
            for k, val in A.items():
                r["a_" + k] = val[msg_of_dec]
            for w, B in Bw.items():
                for k, val in B.items():
                    if w == 60 or k.startswith("D"):
                        r["b%d_%s" % (w, k)] = val[msg_of_dec]
            rows_p.append(r)
        rp = {k: np.concatenate([x[k] for x in rows_p]) for k in rows_p[0]}
        take = rng.permutation(len(rp["target"]))[:per_period]
        parts.append({k: v[np.sort(take)] for k, v in rp.items()})
    out = {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}
    n = len(out["target"])
    for k, v in meta.items():
        out[k] = np.full(n, v)
    return out


def load_e02(archive):
    with tarfile.open(archive, "r:gz") as tar:
        for seed in range(101, 106):
            for profile in ("stable", "periodic", "burst", "random"):
                with tar.extractfile("e02-%d/%s.csv" % (seed, profile)) as f:
                    t, u = np.loadtxt(f, delimiter=",", skiprows=1, usecols=(0, 2)).T
                yield dict(dataset="e02", run="e02-%d-%s" % (seed, profile), group="e02-%d" % seed, device="ros",
                           level=0.5, profile=profile, seed=seed), t, u


def load_e05(raw, runs_csv):
    import csv
    valid = {r["run"]: r["valid"] == "True" for r in csv.DictReader(open(runs_csv))}
    for path in sorted(Path(raw).glob("*/*.csv")):
        if not valid.get(path.stem, False):
            continue
        meta, rows = None, []
        for line in open(path):
            if line.startswith("#META"):
                meta = json.loads(line[6:])
            elif not line.startswith(("#END", "elapsed_s")):
                rows.append(line)
        t, u = np.loadtxt(io.StringIO("".join(rows)), delimiter=",", usecols=(0, 2)).T
        dev = path.parent.name
        yield dict(dataset="e05", run=path.stem, group="%s-%d" % (dev, meta["seed"]), device=dev,
                   level=float(meta["mean"]), profile=meta["profile"], seed=int(meta["seed"])), t, u
