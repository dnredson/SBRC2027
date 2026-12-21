"""Portable inference for frozen sklearn HistGradientBoostingRegressor models
(pure Python, >= 3.6).  Numerical splits only; NaN follows missing_go_to_left.
Raw prediction = baseline + sum of leaf values (learning rate is already folded
into sklearn's leaf values).  `offset_feature` optionally adds an input column to
the output (used by the direct-CPU model, which predicts u(t_dec) - last_cpu).
"""
import json
import math


def export(model, feature_names, offset_feature=None, clip=(0.0, 100.0)):
    trees = []
    for iteration in model._predictors:
        for pred in iteration:
            n = pred.nodes
            if n["is_categorical"].any():
                raise ValueError("categorical splits are not supported")
            trees.append(dict(value=[float(v) for v in n["value"]], feature=[int(v) for v in n["feature_idx"]],
                              threshold=[float(v) for v in n["num_threshold"]],
                              nan_left=[bool(v) for v in n["missing_go_to_left"]],
                              left=[int(v) for v in n["left"]], right=[int(v) for v in n["right"]],
                              leaf=[bool(v) for v in n["is_leaf"]]))
    base = model._baseline_prediction
    base = float(base.ravel()[0]) if hasattr(base, "ravel") else float(base)
    return dict(format="freshbind-portable-hgb", version=1, features=list(feature_names), baseline=base,
                trees=trees, offset_feature=offset_feature, clip=list(clip))


class PortableHGB(object):
    def __init__(self, spec):
        if isinstance(spec, str):
            spec = json.loads(spec)
        self.spec = spec
        self.features = spec["features"]
        self.trees = spec["trees"]
        self.base = spec["baseline"]
        self.offset = spec.get("offset_feature")
        self.lo, self.hi = spec["clip"]

    def raw(self, x):
        total = self.base
        for t in self.trees:
            node = 0
            leaf, feat, thr, nl, left, right = t["leaf"], t["feature"], t["threshold"], t["nan_left"], t["left"], t["right"]
            while not leaf[node]:
                v = x[feat[node]]
                if v is None or (isinstance(v, float) and math.isnan(v)):
                    node = left[node] if nl[node] else right[node]
                else:
                    node = left[node] if v <= thr[node] else right[node]
            total += t["value"][node]
        return total

    def predict_one(self, sample):
        x = [sample.get(f) for f in self.features]
        x = [float("nan") if v is None else float(v) for v in x]
        y = self.raw(x)
        if self.offset:
            y += float(sample[self.offset])
        return min(self.hi, max(self.lo, y))
