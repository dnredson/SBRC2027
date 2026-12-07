"""Portable (pure-Python, >=3.6) inference for frozen scikit-learn tree pipelines.

The exported JSON contains the full inference pipeline: feature order, median
imputation, missing-indicator columns, tree arrays, aggregation and clipping.
scikit-learn trees evaluate `x <= threshold` on float32-cast inputs; this is
reproduced with struct round-tripping so results match sklearn bit-for-bit
up to float64 summation order.
"""
import json
import math
import struct

_F32 = struct.Struct("f")


def _f32(v):
    return _F32.unpack(_F32.pack(v))[0]


def export(pipeline, feature_names):
    """Serialise a make_pipeline(SimpleImputer, GB/RF regressor) to a dict."""
    imputer, model = pipeline[0], pipeline[-1]
    kind = type(model).__name__
    trees = []
    estimators = ([e[0] for e in model.estimators_] if kind == "GradientBoostingRegressor"
                  else list(model.estimators_))
    for est in estimators:
        t = est.tree_
        trees.append(dict(left=t.children_left.tolist(), right=t.children_right.tolist(),
                          feature=t.feature.tolist(), threshold=t.threshold.tolist(),
                          value=[float(v) for v in t.value[:, 0, 0]]))
    indicator = [] if imputer.indicator_ is None else [int(i) for i in imputer.indicator_.features_]
    out = dict(format="freshbind-portable-trees", version=1, kind=kind,
               features=list(feature_names), medians=[float(m) for m in imputer.statistics_],
               indicator_features=indicator, trees=trees, clip=[0.0, 100.0])
    if kind == "GradientBoostingRegressor":
        out.update(init=float(model.init_.constant_.ravel()[0]), learning_rate=float(model.learning_rate))
    return out


class PortableTrees:
    def __init__(self, spec):
        if isinstance(spec, str):
            spec = json.loads(spec)
        self.spec = spec
        self.features = spec["features"]
        self.medians = spec["medians"]
        self.indicator = spec["indicator_features"]
        self.trees = spec["trees"]
        self.kind = spec["kind"]
        self.lo, self.hi = spec["clip"]

    def _row(self, sample):
        raw = [sample.get(f) for f in self.features]
        missing = [v is None or (isinstance(v, float) and math.isnan(v)) for v in raw]
        x = [self.medians[i] if missing[i] else float(raw[i]) for i in range(len(raw))]
        x += [1.0 if missing[i] else 0.0 for i in self.indicator]
        return [_f32(v) for v in x]

    @staticmethod
    def _leaf(tree, x):
        left, right, feat, thr = tree["left"], tree["right"], tree["feature"], tree["threshold"]
        node = 0
        while left[node] != -1:
            node = left[node] if x[feat[node]] <= thr[node] else right[node]
        return tree["value"][node]

    def predict_one(self, sample):
        x = self._row(sample)
        if self.kind == "GradientBoostingRegressor":
            y = self.spec["init"] + self.spec["learning_rate"] * sum(self._leaf(t, x) for t in self.trees)
        else:
            y = sum(self._leaf(t, x) for t in self.trees) / len(self.trees)
        return min(self.hi, max(self.lo, y))
