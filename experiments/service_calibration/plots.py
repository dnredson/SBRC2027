"""Descriptive figures for the service calibration (no effect on any registered decision).

Reads <campaign>/calibration_summary.json (analyze.py output) and writes PDF + PNG to --outdir:
  fig_service_vs_signal  observed step medians (p10-p90 bars) vs the policy's CPU signal, per device x mechanism,
                         coloured by session; frozen const / v2 / pwl curves (all sessions), v2 clipped to the axis
  fig_service_vs_freq    step median service vs median CPU frequency (DVFS), per device, shade = load level
  fig_cpu_share          process CPU time / wall service time vs programmed level, per device x mechanism
Palette: default validated categorical slots 1-3 (sessions) and the blue sequential ramp (levels); model
curves are neutral ink with line style + direct labels, so identity never relies on colour alone.
"""
import argparse
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import analyze as A  # noqa: E402

SESSION_COLORS = ["#257de0", "#f47230", "#00b894"]
LEVEL_RAMP = {0: "#b6d5f8", 25: "#84b9f3", 50: "#519ced", 75: "#2370cd", 90: "#1757ac", 100: "#0e3d7e"}
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
NAMES = {"mist-ros": "Pi 4 (mist)", "fog-jetson": "Jetson Nano 5 W (fog)", "cloud-luffyub": "Cloud (1 core)"}
MODEL_STYLE = {"pwl": ("-", "hinge (pwl)"), "const": ("--", "constant"), "v2": (":", "v2 (historical)")}


def style(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(INK2)
    ax.tick_params(colors=INK2, labelsize=8)
    ax.grid(True, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)


def save(fig, outdir, name):
    for ext in ("pdf", "png"):
        fig.savefig(os.path.join(outdir, "%s.%s" % (name, ext)), dpi=200, bbox_inches="tight")
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("summary")
    ap.add_argument("--outdir", required=True)
    a = ap.parse_args()
    s = json.load(open(a.summary))
    os.makedirs(a.outdir, exist_ok=True)
    steps = s["steps"]
    devices = [d for d in NAMES if any(x["device"] == d for x in steps)]
    mechs = sorted(set(x["mechanism"] for x in steps))
    sessions = sorted(set(x["session"] for x in steps))
    plt.rcParams.update({"font.size": 9, "axes.titlesize": 9, "axes.labelcolor": INK, "text.color": INK})

    # Figure 1
    fig, axes = plt.subplots(len(mechs), len(devices), figsize=(3.2 * len(devices), 2.6 * len(mechs)), squeeze=False)
    for i, m in enumerate(mechs):
        for j, d in enumerate(devices):
            ax = axes[i][j]
            style(ax)
            cell = [x for x in steps if x["device"] == d and x["mechanism"] == m and x["u"] is not None]
            ys = []
            for k, sess in enumerate(sessions):
                pts = [x for x in cell if x["session"] == sess]
                for x in pts:
                    e = x["exec_ms"]
                    ax.errorbar(x["u"] + (k - 1) * 0.8, e["median"],
                                yerr=[[e["median"] - e["p10"]], [e["p90"] - e["median"]]], fmt="o", ms=5,
                                color=SESSION_COLORS[k % 3], mec="white", mew=1, elinewidth=1, capsize=0,
                                label=sess if (i, j, x is pts[0]) == (0, 0, True) else None)
                    ys += [e["p10"], e["p90"]]
            fz = s["frozen"].get("%s/%s" % (d, m))
            if fz and ys:
                lo, hi = min(ys), max(ys)
                pad = 0.15 * (hi - lo or 1)
                ax.set_ylim(max(0, lo - pad), hi + pad)
                us = [u / 2.0 for u in range(0, 201)]
                for name, (ls, lab) in MODEL_STYLE.items():
                    yy = [A.predict(fz["model"], name, dict(u=u, points=fz["demand_points"], us_per_point=fz["us_per_point"]))
                          for u in us]
                    ax.plot(us, yy, ls, color=INK if name != "const" else INK2, lw=1.5 if name == "pwl" else 1.2,
                            label=lab if (i, j) == (0, 0) else None)
                if fz.get("model", {}).get("domain_u"):
                    lo_u, hi_u = fz["model"]["domain_u"]
                    ax.axvspan(-2, lo_u, color="#f2f2f2", zorder=0)
                    ax.axvspan(hi_u, 102, color="#f2f2f2", zorder=0)
                ax.text(0.02, 0.97, "chosen: %s" % fz["chosen"], transform=ax.transAxes, va="top", fontsize=7,
                        color=INK2)
            ax.set_xlim(-2, 102)
            ax.set_title("%s, %s" % (NAMES[d], m), color=INK)
            if i == len(mechs) - 1:
                ax.set_xlabel("CPU signal seen by the policy (%)")
            if j == 0:
                ax.set_ylabel("service time (ms)")
    h, l = axes[0][0].get_legend_handles_labels()
    fig.legend(h, l, loc="upper center", ncol=len(l), frameon=False, fontsize=8, bbox_to_anchor=(0.5, 1.04))
    fig.tight_layout()
    save(fig, a.outdir, "fig_service_vs_signal")

    # Figure 2
    fig, axes = plt.subplots(1, len(devices), figsize=(3.2 * len(devices), 2.6), squeeze=False)
    for j, d in enumerate(devices):
        ax = axes[0][j]
        style(ax)
        for x in steps:
            if x["device"] == d and x["truth_freq_mhz_median"]:
                ax.plot(x["truth_freq_mhz_median"], x["exec_ms"]["median"], "o" if x["mechanism"] == "M1" else "s",
                        ms=5, color=LEVEL_RAMP.get(x["level"], INK2), mec="white", mew=1)
        ax.set_title(NAMES[d])
        ax.set_xlabel("median CPU frequency (MHz)")
        if j == 0:
            ax.set_ylabel("service time (ms)")
    handles = [plt.Line2D([], [], marker="o", ls="", color=c, mec="white", label="%d %%" % lv) for lv, c in LEVEL_RAMP.items()]
    handles += [plt.Line2D([], [], marker="o", ls="", color=INK2, label="M1"),
                plt.Line2D([], [], marker="s", ls="", color=INK2, label="M2")]
    fig.legend(handles=handles, loc="upper center", ncol=len(handles), frameon=False, fontsize=8,
               bbox_to_anchor=(0.5, 1.08))
    fig.tight_layout()
    save(fig, a.outdir, "fig_service_vs_freq")

    # Figure 3
    fig, axes = plt.subplots(1, len(devices), figsize=(3.2 * len(devices), 2.4), squeeze=False)
    for j, d in enumerate(devices):
        ax = axes[0][j]
        style(ax)
        for k, m in enumerate(mechs):
            xs = sorted(set(x["level"] for x in steps if x["device"] == d and x["mechanism"] == m))
            ys = [[x["cpu_share"] for x in steps if x["device"] == d and x["mechanism"] == m and x["level"] == lv
                   and x["cpu_share"] is not None] for lv in xs]
            ax.plot(xs, [sum(v) / len(v) if v else None for v in ys], "-o" if m == "M1" else "--s", ms=4, lw=1.5,
                    color=INK if m == "M1" else INK2, label=m if j == 0 else None)
        ax.set_ylim(0, 1.05)
        ax.set_title(NAMES[d])
        ax.set_xlabel("programmed load level (%)")
        if j == 0:
            ax.set_ylabel("CPU time / service time")
    fig.legend(loc="upper center", ncol=2, frameon=False, fontsize=8, bbox_to_anchor=(0.5, 1.1))
    fig.tight_layout()
    save(fig, a.outdir, "fig_cpu_share")
    print("figures written to", a.outdir)


if __name__ == "__main__":
    main()
