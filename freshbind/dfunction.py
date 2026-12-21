"""Multi-lag mean absolute difference D(tau) = E|U(t) - U(t - tau)| (pure Python, >= 3.6).

Device side: DTracker keeps a ring buffer of the last W seconds of 4 Hz samples and,
for every lag, a running sum of |u_i - u_{i-k}| over pairs fully inside the window,
so each new sample costs O(number of lags).  snapshot() returns the curve and
encode() packs it into one byte per lag (0.5 pp steps, 255 = unavailable).
Orchestrator side: predict(curve, age) interpolates linearly in tau, goes linearly
to 0 below the smallest lag and holds the last value beyond the largest lag (the
variant selected most often in E0.6a; see reports/E06A_RESULTS.md).
"""
import struct

LAGS_S = (0.25, 1, 2, 5, 10, 15, 30)
UNAVAILABLE = 255


class DTracker(object):
    def __init__(self, window_s=120.0, sample_s=0.25, lags_s=LAGS_S, min_pairs=8):
        self.n = int(round(window_s / sample_s))
        self.lags = [int(round(l / sample_s)) for l in lags_s]
        self.lags_s = tuple(lags_s)
        self.buf = [0.0] * self.n
        self.count = 0          # samples seen (capped logic below)
        self.head = 0           # index of next write
        self.sums = [0.0] * len(self.lags)
        self.min_pairs = min_pairs

    def _at(self, back):
        """value `back` samples before the most recent (0 = most recent)."""
        return self.buf[(self.head - 1 - back) % self.n]

    def update(self, u):
        full = self.count >= self.n
        # remove pairs whose older element leaves the window
        if full:
            oldest = self.buf[self.head]          # value about to be overwritten
            for j, k in enumerate(self.lags):
                if k < self.n:
                    partner = self.buf[(self.head + k) % self.n]
                    self.sums[j] -= abs(partner - oldest)
        self.buf[self.head] = u
        self.head = (self.head + 1) % self.n
        self.count += 1
        avail = min(self.count, self.n)
        for j, k in enumerate(self.lags):
            if k < avail:
                self.sums[j] += abs(u - self._at(k))

    def snapshot(self):
        avail = min(self.count, self.n)
        out = []
        for j, k in enumerate(self.lags):
            pairs = avail - k
            out.append(self.sums[j] / pairs if pairs >= self.min_pairs else None)
        return out

    @staticmethod
    def encode(curve):
        return bytes(UNAVAILABLE if v is None else min(254, int(round(v * 2))) for v in curve)

    @staticmethod
    def decode(payload):
        return [None if b == UNAVAILABLE else b / 2.0 for b in bytearray(payload)]


def predict(curve, age, lags_s=LAGS_S):
    pts = [(l, v) for l, v in zip(lags_s, curve) if v is not None]
    if not pts:
        return None
    if age <= pts[0][0]:
        return pts[0][1] * max(age, 0.0) / pts[0][0]
    for (l0, v0), (l1, v1) in zip(pts[:-1], pts[1:]):
        if age <= l1:
            return v0 + (v1 - v0) * (age - l0) / (l1 - l0)
    return pts[-1][1]


def _selftest():
    import random
    rnd = random.Random(1)
    tr = DTracker(window_s=30)
    xs = []
    for _ in range(500):
        x = rnd.uniform(0, 100)
        xs.append(x)
        tr.update(x)
    w = xs[-120:]
    for j, k in enumerate(tr.lags):
        if 120 - k >= 8:
            ref = sum(abs(w[i] - w[i - k]) for i in range(k, 120)) / (120 - k)
            assert abs(ref - tr.snapshot()[j]) < 1e-6, (k, ref, tr.snapshot()[j])
    assert DTracker.decode(DTracker.encode([1.0, None, 3.24])) == [1.0, None, 3.0]
    return True


if __name__ == "__main__":
    print("selftest", _selftest())
    s = struct.calcsize("f")
    print("payload bytes (uint8 curve):", len(LAGS_S), "| float32 curve:", s * len(LAGS_S))
