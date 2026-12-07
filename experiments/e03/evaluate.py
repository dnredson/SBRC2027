"""Aggregate out-of-fold errors and plot all fixed configurations."""
import argparse
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from audit import PERIODS, PROFILES, write_csv
from build_dataset import HISTORY, ORIGIN, WINDOWS

MODELS = ("constant", "age", "statistical", "ridge", "forest", "boosting")
BINS = (0, 2, 5, 10, 20, 40, 60, 100.01)


def scores(actual, predicted):
    residual = predicted - actual
    mse = np.mean(residual ** 2)
    var = np.var(actual)
    return dict(n=len(actual), mae_pp=np.mean(abs(residual)), rmse_pp=np.sqrt(mse),
                r2=1 - mse / var if var else np.nan)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path)
    parser.add_argument("predictions", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    macro, groups, calibration, coverage, paired = [], [], [], [], []
    comparison, cmp_axes = plt.subplots(2, 3, figsize=(13, 7), sharey=True, layout="constrained")
    scatter, scat_axes = plt.subplots(6, 6, figsize=(15, 14), sharex=True, sharey=True, layout="constrained")
    curves, cal_axes = plt.subplots(6, 6, figsize=(15, 14), sharex=True, sharey=True, layout="constrained")
    references = {}
    for scenario_index, scenario in enumerate(("A", "B")):
        for window_index, window in enumerate(WINDOWS):
            stem = f"{scenario}-{window}.npz"
            with np.load(args.predictions / stem) as handle:
                out = dict(handle)
            with np.load(args.dataset / stem) as dataset:
                assert all(np.array_equal(dataset[key], out[key]) for key in ORIGIN)
                for period in PERIODS:
                    subset = dataset["period_s"] == period
                    for field in HISTORY:
                        coverage.append(dict(scenario=scenario, window_s=window, period_s=period,
                            feature=field, n=int(subset.sum()),
                            missing=int((~np.isfinite(dataset[field][subset])).sum())))
            if not references:
                references = {key: out[key] for key in (*ORIGIN, "target", "constant", "age")}
            else:
                assert all(np.array_equal(out[key], values) for key, values in references.items())
            actual = out["target"]
            column = scenario_index * 3 + window_index
            for row, name in enumerate(MODELS):
                predicted = out[name]
                label = dict(scenario=scenario, window_s=window, model=name)
                fold_scores = []
                for seed in np.unique(out["seed"]):
                    test = out["seed"] == seed
                    fold = scores(actual[test], predicted[test])
                    groups.append(dict(**label, seed=seed, profile="all", period_s="all", **fold))
                    fold_scores.append(fold)
                    for profile in PROFILES:
                        for period in PERIODS:
                            mask = test & (out["profile"] == profile) & (out["period_s"] == period)
                            groups.append(dict(**label, seed=seed, profile=profile, period_s=period,
                                               **scores(actual[mask], predicted[mask])))
                    if scenario == "B":
                        a = next(r for r in groups if r["scenario"] == "A" and r["window_s"] == window
                            and r["model"] == name and r["seed"] == seed and r["profile"] == "all")
                        paired.append(dict(window_s=window, model=name, seed=seed,
                            mae_B_minus_A_pp=fold["mae_pp"] - a["mae_pp"],
                            rmse_B_minus_A_pp=fold["rmse_pp"] - a["rmse_pp"], r2_B_minus_A=fold["r2"] - a["r2"]))
                aggregate = {f"macro_{key}": np.mean([f[key] for f in fold_scores])
                             for key in ("mae_pp", "rmse_pp", "r2")}
                macro.append(dict(**label, **scores(actual, predicted), **aggregate,
                                  fold_mae_min=min(f["mae_pp"] for f in fold_scores),
                                  fold_mae_max=max(f["mae_pp"] for f in fold_scores)))
                ax = cmp_axes[scenario_index, window_index]
                ax.bar(row, aggregate["macro_mae_pp"], color="tab:blue" if scenario == "A" else "tab:orange")
                ax.scatter([row] * len(fold_scores), [f["mae_pp"] for f in fold_scores], color="black", s=8)
                ax.set(xticks=range(len(MODELS)), xticklabels=MODELS, title=f"{scenario} · {window} s")
                ax.tick_params(axis="x", labelrotation=35)
                col = scat_axes[row, column]
                sample = np.random.default_rng(2027).choice(len(actual), size=1800, replace=False)
                col.scatter(actual[sample], predicted[sample], s=2, alpha=.16, rasterized=True)
                ax_cal = cal_axes[row, column]
                pooled = []
                for low, high in zip(BINS[:-1], BINS[1:]):
                    band = (predicted >= low) & (predicted < high)
                    for seed in [None, *np.unique(out["seed"])]:
                        mask = band if seed is None else band & (out["seed"] == seed)
                        if mask.any():
                            point = dict(**label, seed="all" if seed is None else seed, low_pp=low,
                                high_pp=high, n=int(mask.sum()), mean_prediction_pp=predicted[mask].mean(),
                                mean_target_pp=actual[mask].mean())
                            calibration.append(point)
                            if seed is None:
                                pooled.append((point["mean_prediction_pp"], point["mean_target_pp"]))
                ax_cal.plot(*np.array(pooled).T, "o-", markersize=3)
                for panel in (col, ax_cal):
                    panel.plot([0, 100], [0, 100], color="0.6", linestyle="--", linewidth=.7)
                    panel.set(xlim=(0, 100), ylim=(0, 100), xticks=(0, 50, 100), yticks=(0, 50, 100))
                    if row == 0:
                        panel.set_title(f"{scenario} · {window} s")
                    if column == 0:
                        panel.set_ylabel(name)
    comparison.supylabel("MAE da previsão (pp), média por campanha")
    scatter.supxlabel("Erro observado (pp)")
    scatter.supylabel("Erro previsto (pp)")
    curves.supxlabel("Média prevista na faixa (pp)")
    curves.supylabel("Média observada na faixa (pp)")
    for name, figure in (("comparison", comparison), ("scatter", scatter), ("calibration", curves)):
        figure.savefig(args.output / f"{name}.png", dpi=100)
        plt.close(figure)
    for name, value in (("metrics", macro), ("by_campaign_profile_period", groups),
                        ("calibration", calibration), ("missing", coverage), ("paired_B_minus_A", paired)):
        write_csv(args.output / f"{name}.csv", value)
    profiles = []
    for scenario in ("A", "B"):
        for window in WINDOWS:
            for model in MODELS:
                subset = [r for r in groups if (r["scenario"], r["window_s"], r["model"])
                          == (scenario, window, model)]
                for profile in PROFILES:
                    for period in PERIODS:
                        folds = [r for r in subset if (r["profile"], r["period_s"]) == (profile, period)]
                        profiles.append(dict(scenario=scenario, window_s=window, model=model,
                            profile=profile, period_s=period, campaigns=len(folds),
                            **{f"macro_{k}": np.mean([r[k] for r in folds])
                               for k in ("mae_pp", "rmse_pp", "r2")}))
    write_csv(args.output / "by_profile_period.csv", profiles)
    # Fixed-width float32 representations, with NaN indicating unavailable values.
    write_csv(args.output / "payload.csv", [
        dict(period_s=period, window_s=window, extra_bytes_per_message=4 * len(HISTORY),
             extra_bytes_per_second=4 * len(HISTORY) / period)
        for period in PERIODS for window in WINDOWS])
    for name in ("cost", "importance"):
        with (args.predictions / f"{name}.csv").open() as stream:
            write_csv(args.output / f"{name}.csv", list(csv.DictReader(stream)))
    with (args.output / "importance.csv").open() as stream:
        importance = list(csv.DictReader(stream))
    fig, axes = plt.subplots(2, 3, figsize=(13, 8), sharex=True, layout="constrained")
    for ax, scenario, window in zip(axes.flat, ("A",) * 3 + ("B",) * 3, WINDOWS * 2):
        labels = (*HISTORY, "age_s", "last_cpu", "missing_any")
        for offset, model in ((-.18, "forest"), (.18, "boosting")):
            feats = {field: np.zeros(5) for field in labels}
            for r in importance:
                if (r["scenario"], int(r["window_s"]), r["model"]) == (scenario, window, model):
                    feature = "missing_any" if r["feature"].startswith("missing_") else r["feature"]
                    feats[feature][int(r["held_out_seed"]) - 101] += float(r["importance"])
            ax.barh(np.arange(len(labels)) + offset, [feats[k].mean() for k in labels], height=.34, label=model)
        ax.set(title=f"{scenario} · {window} s", yticks=range(len(labels)), yticklabels=labels)
    axes[0, 0].legend()
    fig.supxlabel("Importância por redução de impureza (média dos cinco ajustes)")
    fig.savefig(args.output / "importance.png", dpi=100)


if __name__ == "__main__":
    main()
