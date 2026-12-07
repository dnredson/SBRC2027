"""Message-count history for scenario A (E0.4, exploratory supplement).

E0.3 computes scenario-A history over a time window measured in seconds.  When
the monitoring period is >= the window, no earlier message falls inside it and
all history descriptors are structurally missing.  This builder replays the same
causal clock as experiments/e03/build_dataset.py but summarises the last K
*messages* actually delivered to the orchestrator, irrespective of the period.

Only values the orchestrator has received at decision time are used: the current
message and up to K earlier messages on the same grid and phase.  Output rows are
aligned one-to-one with results/e03/dataset/A-10.npz (checked by ORIGIN fields).
"""
import argparse
from hashlib import file_digest
from pathlib import Path
import sys
import tarfile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "e03"))
from audit import EXPECTED, PERIODS, PROFILES  # noqa: E402
from build_dataset import WINDOWS  # noqa: E402

K = 3
MSG_FEATURES = ("msg_delta1", "msg_absdelta_mean", "msg_std")
ALIGN = ("seed", "period_s", "phase_s", "decision_row", "observation_row")


def message_history(values, k=K):
    """Per message i: features from messages i-k..i (only earlier/current messages)."""
    n = len(values)
    delta1 = np.full(n, np.nan)
    delta1[1:] = values[1:] - values[:-1]
    absdelta = np.full(n, np.nan)
    std = np.full(n, np.nan)
    for i in range(1, n):
        window = values[max(0, i - k):i + 1]
        absdelta[i] = np.abs(np.diff(window)).mean()
        std[i] = window.std()
    return np.column_stack((delta1, absdelta, std))


def replay(t, u, seed, period, phase):
    # Identical clock to e03 build_dataset.replay (asserted against A-10 afterwards).
    ticks = np.arange(phase, t[-1] + 1e-9, period)
    sent = np.searchsorted(t, ticks, side="right") - 1
    ticks, sent = ticks[sent >= 0], sent[sent >= 0]
    active = np.searchsorted(ticks, t, side="right") - 1
    valid = np.flatnonzero((active >= 0) & (t[sent[np.maximum(active, 0)]] >= t[0] + max(WINDOWS)))
    message = active[valid]
    features = message_history(u[sent])[message]
    return dict(seed=np.full(len(valid), seed), period_s=np.full(len(valid), period),
                phase_s=np.full(len(valid), phase), decision_row=valid + 2,
                observation_row=sent[message] + 2, **dict(zip(MSG_FEATURES, features.T)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("reference", type=Path, help="e03 A-10.npz used for alignment")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.archive.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != EXPECTED["freshbind-e02.tar.gz"]:
            raise ValueError("Unexpected E0.2 bytes")
    parts = []
    with tarfile.open(args.archive, "r:gz") as archive:
        for seed in range(101, 106):
            for profile in PROFILES:
                with archive.extractfile(f"e02-{seed}/{profile}.csv") as stream:
                    t, u = np.loadtxt(stream, delimiter=",", skiprows=1, usecols=(0, 2)).T
                for period in PERIODS:
                    for phase in np.arange(4) * period / 4:
                        parts.append(replay(t, u, seed, period, phase))
    data = {key: np.concatenate([p[key] for p in parts]) for key in parts[0]}
    with np.load(args.reference) as ref:
        for key in ALIGN:
            if not np.array_equal(ref[key], data[key]):
                raise AssertionError(f"misaligned with reference on {key}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(args.output, **{k: data[k] for k in MSG_FEATURES})
    for key in MSG_FEATURES:
        print(key, "missing %.3f%%" % (100 * np.mean(~np.isfinite(data[key]))))


if __name__ == "__main__":
    main()
