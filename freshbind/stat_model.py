"""FreshBind-Stat: transparent lookup-table risk estimator.

Predicts E[|cpu(decision) - cpu(last observation)|] in percentage points from
discretised causal inputs (age, last utilisation, message-history volatility).
Cell means are shrunk toward the age-only marginal, which is itself shrunk
toward the global mean.  Fitting uses NumPy; prediction is pure Python so the
JSON artefact can run on the Raspberry Pi / Jetson Nano without scikit-learn.
Python >= 3.6 compatible on the inference path.
"""
import bisect
import json
import math

AGE_EDGES = (0.25, 0.5, 1.0, 2.0, 3.5, 5.0, 7.5, 10.0, 15.0, 20.0, 30.0)
LAST_EDGES = (10.0, 30.0, 70.0, 90.0)
SHRINK = 200.0
VARIANTS = {
    "stat_age": ("age_s",),
    "stat_age_last": ("age_s", "last_cpu"),
    "stat_age_last_vol": ("age_s", "last_cpu", "msg_absdelta_mean"),
}


def _bin(value, edges):
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return -1
    return bisect.bisect_right(edges, value)


class StatModel:
    def __init__(self, inputs, edges, table, age_table, global_mean, shrink=SHRINK):
        self.inputs = tuple(inputs)
        self.edges = {k: tuple(v) for k, v in edges.items()}
        self.table = table          # "i,j,k" -> [mean, count]
        self.age_table = age_table  # "i" -> [mean, count]
        self.global_mean = global_mean
        self.shrink = shrink

    @classmethod
    def fit(cls, columns, target, inputs, shrink=SHRINK):
        import numpy as np
        edges = {"age_s": AGE_EDGES, "last_cpu": LAST_EDGES}
        for name in inputs:
            if name not in edges:  # volatility: training tertiles of available values
                values = columns[name][np.isfinite(columns[name])]
                edges[name] = tuple(float(q) for q in np.quantile(values, (1 / 3, 2 / 3)))
        codes = [np.array([_bin(float(v), edges[n]) for v in columns[n]]) for n in inputs]
        target = np.asarray(target, dtype=float)
        table, age_table = {}, {}
        keys = np.stack(codes, axis=1)
        uniq, inverse = np.unique(keys, axis=0, return_inverse=True)
        sums = np.bincount(inverse.ravel(), weights=target)
        counts = np.bincount(inverse.ravel())
        for row, s, c in zip(uniq, sums, counts):
            table[",".join(str(int(x)) for x in row)] = [float(s / c), int(c)]
        for a in np.unique(codes[0]):
            mask = codes[0] == a
            age_table[str(int(a))] = [float(target[mask].mean()), int(mask.sum())]
        return cls(inputs, {n: edges[n] for n in inputs}, table, age_table, float(target.mean()), shrink)

    def predict_one(self, sample):
        """sample: mapping feature -> float (NaN/None allowed for volatility)."""
        codes = [_bin(sample.get(n), self.edges[n]) for n in self.inputs]
        m = self.shrink
        age = self.age_table.get(str(codes[0]))
        prior = self.global_mean if age is None else (
            (age[0] * age[1] + self.global_mean * m) / (age[1] + m))
        if len(self.inputs) == 1:
            return prior
        cell = self.table.get(",".join(str(c) for c in codes))
        if cell is None:
            return prior
        return (cell[0] * cell[1] + prior * m) / (cell[1] + m)

    def predict(self, columns):
        n = len(columns[self.inputs[0]])
        return [self.predict_one({k: float(columns[k][i]) for k in self.inputs}) for i in range(n)]

    def to_json(self):
        return json.dumps(dict(kind="freshbind-stat", version=1, inputs=self.inputs, edges=self.edges,
                               table=self.table, age_table=self.age_table,
                               global_mean=self.global_mean, shrink=self.shrink), sort_keys=True)

    @classmethod
    def from_json(cls, text):
        d = json.loads(text)
        return cls(d["inputs"], d["edges"], d["table"], d["age_table"], d["global_mean"], d["shrink"])
