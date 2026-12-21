"""E0.6b load schedules (proposal; NOT collected before approval).  Python >= 3.6, stdlib.

Design goals, from the E0.5/E0.6a diagnosis:
  * decouple level and amplitude: amplitude A (pp) is a separate factor, feasible at every level;
  * dynamics never used in development: triangle wave, two-state regime switching,
    AR(1) fluctuation, clustered burst trains, and a mid-run level shift (regime change);
  * schedules depend on the device as well, so no two physical runs share an exogenous trace.
Every schedule is a per-second duty target in [0, 1]; the realised mean equals the nominal
level within 0.005 (level_shift: the mean of the two halves equals the nominal level).
"""
import math
import random

DYNAMICS = ("triangle", "regime_switch", "ar1", "burst_train", "level_shift")
LEVELS = (0.30, 0.45, 0.65, 0.80)
AMPLITUDES_PP = (8.0, 18.0)


def _rng(dynamics, level, amp, seed, device):
    return random.Random("e06b|%s|%.2f|%.1f|%d|%s" % (dynamics, level, amp, seed, device))


def _fix_mean(xs, m):
    for _ in range(60):
        err = m - sum(xs) / len(xs)
        if abs(err) < 1e-9:
            break
        free = [i for i, x in enumerate(xs) if (0.0 < x < 1.0) or (err > 0 and x <= 0) or (err < 0 and x >= 1)]
        if not free:
            break
        step = err * len(xs) / len(free)
        for i in free:
            xs[i] = min(1.0, max(0.0, xs[i] + step))
    return xs


def schedule(dynamics, level, amp_pp, seed, device, seconds=300):
    rng = _rng(dynamics, level, amp_pp, seed, device)
    m, a = float(level), float(amp_pp) / 100.0
    if dynamics == "triangle":
        period = rng.choice((30, 45, 70, 90))
        ph = rng.random() * period
        xs = [m + a * (4 * abs(((t + ph) / period) % 1 - 0.5) - 1) for t in range(seconds)]
    elif dynamics == "regime_switch":
        xs, state, dwell = [], rng.choice((-1, 1)), 0
        for _ in range(seconds):
            if dwell <= 0:
                state, dwell = -state, max(2, int(rng.expovariate(1 / 20.0)))
            xs.append(m + state * a)
            dwell -= 1
    elif dynamics == "ar1":
        phi = rng.choice((0.8, 0.9, 0.95))
        sigma = a * math.sqrt(1 - phi ** 2)
        x, xs = 0.0, []
        for _ in range(seconds):
            x = phi * x + rng.gauss(0, sigma)
            xs.append(m + max(-2 * a, min(2 * a, x)))
    elif dynamics == "burst_train":
        xs = [m - 0.25 * a] * seconds
        t = rng.randint(0, 10)
        while t < seconds:
            for _ in range(rng.randint(2, 4)):                    # a train of 2-4 short bursts
                d = rng.randint(1, 5)
                for k in range(t, min(seconds, t + d)):
                    xs[k] = m + a
                t += d + rng.randint(1, 3)
            t += int(rng.expovariate(1 / 30.0)) + 5
    elif dynamics == "level_shift":
        delta = a * rng.choice((-1, 1))
        half = seconds // 2
        noise = [rng.gauss(0, a / 4) for _ in range(seconds)]
        xs = [m - delta + noise[t] if t < half else m + delta + noise[t] for t in range(seconds)]
    else:
        raise ValueError(dynamics)
    xs = [min(1.0, max(0.0, x)) for x in xs]
    return [round(v, 4) for v in _fix_mean(xs, m)]
