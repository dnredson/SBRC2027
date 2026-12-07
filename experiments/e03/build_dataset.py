"""Construct paired A/B observations with an explicit causal replay clock."""
import argparse
from hashlib import file_digest
from pathlib import Path
import tarfile

import numpy as np

from audit import EXPECTED, PERIODS, PROFILES

WINDOWS = (10, 30, 60)
LAGS = (1, 5, 10)
HISTORY = ("mean_cpu", "std_cpu", "mean_abs_step", "slope",
           *(f"delta_{lag}s" for lag in LAGS))
FEATURES = ("age_s", "last_cpu", *HISTORY)
ORIGIN = ("seed", "profile", "period_s", "phase_s", "decision_row")


def summarize(t, u, available, observation, window):
    end = t[observation]
    indices = available[(t[available] >= end - window) & (available < observation)]
    x, y = t[indices], u[indices]
    std = step = slope = np.nan
    mean = y.mean() if len(y) else np.nan
    if len(y) >= 2:
        centered = x - x.mean()
        std = y.std()
        step = np.abs(np.diff(y)).mean()
        slope = centered @ (y - mean) / (centered @ centered)
    deltas = []
    for lag in LAGS:
        k = np.searchsorted(x, end - lag, side="right") - 1
        deltas.append(u[observation] - y[k] if k >= 0 else np.nan)
    return (mean, std, step, slope, *deltas)


def replay(t, u, seed, profile, period, phase):
    ticks = np.arange(phase, t[-1] + 1e-9, period)
    sent = np.searchsorted(t, ticks, side="right") - 1
    ticks, sent = ticks[sent >= 0], sent[sent >= 0]
    assert np.all(np.diff(sent) > 0) and np.all(t[sent] <= ticks)
    active = np.searchsorted(ticks, t, side="right") - 1
    valid = np.flatnonzero((active >= 0) & (t[sent[np.maximum(active, 0)]] >= t[0] + max(WINDOWS)))
    message = active[valid]
    obs = sent[message]
    assert np.all(obs <= valid) and np.all(ticks[message] <= t[valid])
    base = dict(seed=np.full(len(valid), seed), profile=np.full(len(valid), profile),
                campaign=np.full(len(valid), f"e02-{seed}"),
                source=np.full(len(valid), f"e02-{seed}/{profile}.csv"),
                decision_row=valid + 2, observation_row=obs + 2,
                period_s=np.full(len(valid), period), phase_s=np.full(len(valid), phase),
                decision_s=t[valid], observation_s=t[obs], message_s=ticks[message],
                age_s=t[valid] - t[obs], last_cpu=u[obs], target=np.abs(u[valid] - u[obs]))
    for window in WINDOWS:
        for scenario, history in (("A", sent), ("B", np.arange(len(t)))):
            features = np.array([summarize(t, u, history, i, window) for i in sent])
            yield (scenario, window), {**base, **dict(zip(HISTORY, features[message].T))}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.archive.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != EXPECTED["freshbind-e02.tar.gz"]:
            raise ValueError("Unexpected E0.2 bytes")
    batches = {(s, w): [] for s in ("A", "B") for w in WINDOWS}
    with tarfile.open(args.archive, "r:gz") as archive:
        for seed in range(101, 106):
            for profile in PROFILES:
                with archive.extractfile(f"e02-{seed}/{profile}.csv") as stream:
                    t, u = np.loadtxt(stream, delimiter=",", skiprows=1, usecols=(0, 2)).T
                if not (np.isfinite(t).all() and np.isfinite(u).all() and np.all(np.diff(t) > 0)):
                    raise ValueError(f"Invalid trace: {seed}/{profile}")
                for key, batch in (item for period in PERIODS
                                   for phase in np.arange(4) * period / 4
                                   for item in replay(t, u, seed, profile, period, phase)):
                    batches[key].append(batch)
    args.output.mkdir(parents=True, exist_ok=True)
    for (scenario, window), group in batches.items():
        data = {field: np.concatenate([batch[field] for batch in group]) for field in group[0]}
        np.savez_compressed(args.output / f"{scenario}-{window}.npz", **data)


if __name__ == "__main__":
    main()
