"""Task implementations executed by workers (pure Python, >= 3.6).

`synthetic`  : parameterisable CPU-bound loop (calibration unit).
`agri_ts`    : demonstrative agricultural sensor time-series analysis. A
               deterministic synthetic series (soil moisture, air temperature,
               relative humidity, hourly) is generated from a seed, then the
               task computes rolling statistics, robust anomaly flags, a linear
               trend forecast of soil moisture and a simplified Hargreaves-like
               evapotranspiration index to produce an irrigation recommendation.
               No external data or LLMs are involved.
Demand levels map to parameter sizes; the final values for E1 are fixed after
calibration (see reports/E1_E4_PROTOCOL.md).
"""
import math
import random

DEMANDS = {
    # Calibrated 2026-12-07 on the slowest node (Jetson Nano, 5 W mode, ~39 us/point):
    # target isolated service time ~50 / 200 / 800 ms there (Pi 4 ~3.1x faster, LuffyUB ~50x).
    # Provisional pre-calibration values were 2000/8000/24000 points (smoke tests of 2026-12-07).
    "low": ("agri_ts", dict(points=1300, window=24)),
    "medium": ("agri_ts", dict(points=5100, window=48)),
    "high": ("agri_ts", dict(points=20000, window=96)),
}


def synthetic(iterations=200000, **_):
    acc = 0
    for i in range(int(iterations)):
        acc = (acc * 1103515245 + i) & 0x7FFFFFFF
    return dict(checksum=acc)


def _series(points, seed):
    rnd = random.Random(seed)
    soil, out = 32.0, []
    for h in range(points):
        day = 2 * math.pi * (h % 24) / 24.0
        temp = 24 + 7 * math.sin(day - 1.9) + rnd.gauss(0, 0.8)
        rh = min(100.0, max(15.0, 70 - 18 * math.sin(day - 1.9) + rnd.gauss(0, 3)))
        soil += -0.04 - 0.01 * max(0.0, temp - 25) + (6.0 if rnd.random() < 0.004 else 0.0) + rnd.gauss(0, 0.05)
        soil = min(45.0, max(5.0, soil))
        if rnd.random() < 0.002:  # sensor glitch
            temp += rnd.choice((-1, 1)) * 25
        out.append((temp, rh, soil))
    return out


def agri_ts(points=8000, window=48, seed=0, **_):
    data = _series(int(points), int(seed))
    w = int(window)
    temps = [r[0] for r in data]
    soil = [r[2] for r in data]
    # Rolling mean/std (O(n) running sums) and robust anomaly detection.
    s = s2 = 0.0
    anomalies = 0
    roll_mean = []
    for i, v in enumerate(temps):
        s += v
        s2 += v * v
        if i >= w:
            old = temps[i - w]
            s -= old
            s2 -= old * old
        n = min(i + 1, w)
        m = s / n
        sd = math.sqrt(max(s2 / n - m * m, 1e-9))
        roll_mean.append(m)
        if n >= 8 and abs(v - m) > 4 * sd:
            anomalies += 1
    # Median absolute deviation over the last window (sort-based, extra CPU work).
    tail = sorted(temps[-w:])
    med = tail[len(tail) // 2]
    mad = sorted(abs(v - med) for v in tail)[len(tail) // 2]
    # Linear trend of soil moisture over the last 3 windows -> 24 h forecast.
    k = min(len(soil), 3 * w)
    xs = list(range(k))
    ys = soil[-k:]
    xm, ym = sum(xs) / k, sum(ys) / k
    sxx = sum((x - xm) ** 2 for x in xs) or 1.0
    slope = sum((x - xm) * (y - ym) for x, y in zip(xs, ys)) / sxx
    forecast = ys[-1] + 24 * slope
    # Daily Hargreaves-like ET index from hourly temperatures.
    et = []
    for d in range(0, len(temps) - 23, 24):
        day = temps[d:d + 24]
        tmax, tmin = max(day), min(day)
        et.append(0.0023 * 15.0 * (sum(day) / 24 + 17.8) * math.sqrt(max(tmax - tmin, 0.0)))
    irrigate = forecast < 20.0 or (et and et[-1] > 5.0 and soil[-1] < 25.0)
    return dict(anomalies=anomalies, mad=round(mad, 4), soil_now=round(soil[-1], 3),
                soil_forecast_24h=round(forecast, 3), et_last=round(et[-1], 4) if et else None,
                irrigate=bool(irrigate), roll_mean_last=round(roll_mean[-1], 4))


TASKS = dict(synthetic=synthetic, agri_ts=agri_ts)


def run_task(task, params):
    return TASKS[task](**(params or {}))
