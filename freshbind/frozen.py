"""Uniform loader for frozen portable artefacts (pure Python, >= 3.6).

E0.5 evaluated models (all frozen before E0.5 data collection):
  age_only     models/freshbind-v0-addendum/reference-age-ridge.portable.json
  fb_stat      models/freshbind-v0/freshbind-stat.json
  gb_a3        models/freshbind-v0/freshbind-ml-gb-a3.portable.json
  rf_a3        models/freshbind-v0/reference-rf-a3.portable.json
  gb_a6        models/freshbind-v0/reference-gb-a6.portable.json
plus references stat_age (AoI lookup) and constant.
"""
import json
import math
import os

from freshbind.portable_trees import PortableTrees
from freshbind.stat_model import StatModel

E05_MODELS = (
    ("age_only", "freshbind-v0-addendum/reference-age-ridge.portable.json"),
    ("fb_stat", "freshbind-v0/freshbind-stat.json"),
    ("gb_a3", "freshbind-v0/freshbind-ml-gb-a3.portable.json"),
    ("rf_a3", "freshbind-v0/reference-rf-a3.portable.json"),
    ("gb_a6", "freshbind-v0/reference-gb-a6.portable.json"),
    ("stat_age", "freshbind-v0/reference-stat-age.json"),
    ("constant", "freshbind-v0-addendum/reference-constant.json"),
)


class Linear(object):
    def __init__(self, spec):
        self.coef, self.intercept = spec["coef"], spec["intercept"]
        self.lo, self.hi = spec["clip"]

    def predict_one(self, sample):
        a = float(sample["age_s"])
        y = self.intercept + self.coef[0] * a + self.coef[1] * math.log1p(a) + self.coef[2] * math.sqrt(a)
        return min(self.hi, max(self.lo, y))


class Constant(object):
    def __init__(self, spec):
        self.value = spec["value"]

    def predict_one(self, sample):
        return self.value


def load(path):
    with open(path) as f:
        text = f.read()
    spec = json.loads(text)
    kind = spec.get("format") or spec.get("kind")
    if kind == "freshbind-portable-trees":
        return PortableTrees(spec)
    if kind == "freshbind-portable-linear":
        return Linear(spec)
    if kind == "freshbind-constant":
        return Constant(spec)
    if kind == "freshbind-stat":
        return StatModel.from_json(text)
    raise ValueError("unknown artefact format: %s" % kind)


def load_e05(models_root):
    return [(name, load(os.path.join(models_root, rel))) for name, rel in E05_MODELS]
