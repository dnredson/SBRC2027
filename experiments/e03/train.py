"""Evaluate fixed CPU models with an outer physical-campaign split."""
import argparse
import csv
from pathlib import Path
import pickle
from time import perf_counter_ns

import numpy as np
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from build_dataset import FEATURES, ORIGIN, WINDOWS


def models(data):
    age = data["age_s"]
    std = data["std_cpu"]
    full = np.column_stack([data[k] for k in FEATURES])
    # The age basis accommodates rapid early changes and saturation.
    age_basis = np.column_stack((age, np.log1p(age), np.sqrt(age)))
    statistical = np.column_stack((age_basis, std, std * np.sqrt(age)))
    linear = lambda: make_pipeline(SimpleImputer(strategy="median", add_indicator=True,
                                                  keep_empty_features=True), StandardScaler(), Ridge(alpha=10))
    trees = lambda model: make_pipeline(SimpleImputer(strategy="median", add_indicator=True,
                                                       keep_empty_features=True), model)
    yield "constant", ("placeholder",), np.zeros((len(age), 1)), DummyRegressor(strategy="mean")
    yield "age", ("age_s", "log_age", "sqrt_age"), age_basis, linear()
    yield "statistical", ("age_s", "log_age", "sqrt_age", "std_cpu", "std_sqrt_age"), statistical, linear()
    yield "ridge", FEATURES, full, linear()
    yield "forest", FEATURES, full, trees(RandomForestRegressor(
        n_estimators=32, max_depth=8, min_samples_leaf=80, max_samples=.35, random_state=2027, n_jobs=1))
    yield "boosting", FEATURES, full, trees(GradientBoostingRegressor(
        n_estimators=60, max_depth=3, min_samples_leaf=80, subsample=.5, random_state=2027))


def predict(model, data):
    return np.clip(model.predict(data), 0, 100)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--scenario", choices=("A", "B"), action="append")
    parser.add_argument("--window", choices=WINDOWS, type=int, action="append")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output / "cost.csv").open("w", newline="") as f_cost, \
            (args.output / "importance.csv").open("w", newline="") as f_importance:
        cost = csv.writer(f_cost)
        cost.writerow(("scenario", "window_s", "model", "held_out_seed",
                       "serialized_bytes", "batch_ns_per_row", "single_row_median_ns"))
        importance = csv.writer(f_importance)
        importance.writerow(("scenario", "window_s", "model", "held_out_seed", "feature", "importance"))
        for scenario in args.scenario or ("A", "B"):
            for window in args.window or WINDOWS:
                with np.load(args.dataset / f"{scenario}-{window}.npz") as source:
                    data = dict(source)
                y, seeds = data["target"], data["seed"]
                predictions = {k: data[k] for k in (*ORIGIN, "target")}
                for name, names, x, model in models(data):
                    print(scenario, window, name, flush=True)
                    result = np.full(len(y), np.nan)
                    for seed in sorted(set(seeds)):
                        test = seeds == seed
                        assert set(data["campaign"][test]).isdisjoint(data["campaign"][~test])
                        model.fit(x[~test], y[~test])
                        test_x = x[test]
                        result[test] = predict(model, test_x)
                        start = perf_counter_ns()
                        predict(model, test_x)
                        batch_ns = (perf_counter_ns() - start) / len(test_x)
                        timings = []
                        for row in test_x[np.linspace(0, len(test_x) - 1, 31, dtype=int)]:
                            start = perf_counter_ns()
                            predict(model, row[None, :])
                            timings.append(perf_counter_ns() - start)
                        cost.writerow((scenario, window, name, seed, len(pickle.dumps(model, protocol=5)),
                                       batch_ns, np.median(timings)))
                        if name in ("forest", "boosting"):
                            indicators = model[0].indicator_.features_
                            labels = (*names, *(f"missing_{names[i]}" for i in indicators))
                            for label, weight in zip(labels, model[-1].feature_importances_, strict=True):
                                importance.writerow((scenario, window, name, seed, label, weight))
                    assert np.isfinite(result).all()
                    predictions[name] = result
                np.savez_compressed(args.output / f"{scenario}-{window}.npz", **predictions)


if __name__ == "__main__":
    main()
