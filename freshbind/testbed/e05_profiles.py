"""E0.5 load schedules (independent validation).  Python >= 3.6, stdlib only.

Each schedule is a per-second duty target (fraction of every allotted core),
deterministic in (profile, mean, seed, seconds).  Shapes, periods, amplitudes
and burst durations deliberately differ from E0.2 training, where every
profile had mean 0.5:
  E0.2 stable   0.5 constant              -> E0.5 constant at the nominal mean (0.2/0.5/0.75)
  E0.2 periodic square 0.2/0.8, half-period 3-17 s
                                            -> sinusoid, period 40/60/120 s, amplitude 0.8*min(m,1-m)
  E0.2 burst    1.0 for 2-7 s, 1/3 for 3d   -> high h=m+0.8(1-m) for 1-15 s, gaps ~ exponential,
                                               baseline solved so the run mean equals m
  E0.2 random   levels {.1,.3,.7,.9}, 2-9 s -> continuous Beta(m, kappa=4) levels held 1-12 s,
                                               shifted so the run mean equals m
All values are clipped to [0, 1]; the realised schedule mean is reported and
must match m within 0.005 (checked by tests and by the collector metadata).
"""
import math
import random

PROFILES = ("stable", "periodic", "burst", "random")
MEANS = (0.20, 0.50, 0.75)
PERIODS_S = (40, 60, 120)


def _rng(profile, mean, seed):
    return random.Random("e05|%s|%.2f|%d" % (profile, mean, seed))


def _match_mean(values, mean, movable):
    """Shift entries flagged movable (bounded to [0,1]) so the average equals mean."""
    n = len(values)
    for _ in range(50):
        err = mean * n - sum(values)
        idx = [i for i in range(n) if movable[i] and (0.0 < values[i] < 1.0 or
                                                       (err > 0 and values[i] <= 0.0) or
                                                       (err < 0 and values[i] >= 1.0))]
        if abs(err) < 1e-9 or not idx:
            break
        step = err / len(idx)
        for i in idx:
            values[i] = min(1.0, max(0.0, values[i] + step))
    return values


def schedule(profile, mean, seed, seconds=300):
    rng = _rng(profile, mean, seed)
    m = float(mean)
    out = []
    if profile == "stable":
        out = [m] * seconds
    elif profile == "periodic":
        period = rng.choice(PERIODS_S)
        amp = 0.8 * min(m, 1 - m)
        phase = rng.random() * 2 * math.pi
        out = [m + amp * math.sin(2 * math.pi * t / period + phase) for t in range(seconds)]
        # discretisation residual only (integer seconds over a non-integer number of periods)
        out = _match_mean(out, m, [True] * seconds)
    elif profile == "burst":
        high = m + 0.8 * (1 - m)
        base = 0.4 * m
        frac = (m - base) / (high - base)
        flags = []
        while len(flags) < seconds:
            d = rng.randint(1, 15)
            gap = max(1, int(round(rng.expovariate(1.0 / (d * (1 - frac) / frac)))))
            flags += [False] * gap + [True] * d
        flags = flags[:seconds]
        nb = sum(flags)
        if nb in (0, seconds):  # degenerate draw: force one burst of mean length
            flags = [False] * seconds
            for t in range(seconds // 3, seconds // 3 + max(1, int(frac * seconds))):
                flags[t] = True
            nb = sum(flags)
        # solve baseline so that the run mean is exactly m (if feasible), then clip
        base = (m * seconds - high * nb) / (seconds - nb)
        if base < 0:  # too much burst time drawn: lower the burst level instead
            base = 0.0
            high = m * seconds / nb
        out = [high if f else min(1.0, max(0.0, base)) for f in flags]
        out = _match_mean(out, m, [not f for f in flags])
    elif profile == "random":
        kappa = 4.0
        a, b = m * kappa, (1 - m) * kappa
        while len(out) < seconds:
            d = rng.randint(1, 12)
            out += [rng.betavariate(a, b)] * d
        out = _match_mean(out[:seconds], m, [True] * seconds)
    else:
        raise ValueError(profile)
    return [round(min(1.0, max(0.0, v)), 4) for v in out]


def describe(profile, mean, seed, seconds=300):
    s = schedule(profile, mean, seed, seconds)
    return dict(profile=profile, mean=mean, seed=seed, seconds=seconds, realised_mean=sum(s) / len(s),
                minimum=min(s), maximum=max(s))
