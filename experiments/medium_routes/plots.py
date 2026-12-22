"""Publication figures for the medium-demand fixed-route diagnostic (descriptive; no effect on any decision).

Input: screen.py summary JSON (and, optionally, criterion.py output).  Output (PDF vector + PNG) in --outdir:
  fig_latency_by_block   mean (dot) and p95 (open marker) client latency per destination and block, deadline line
  fig_gain_by_block      retrospective saving G_b per block against its practical reference max(3 ms, 5%)
  fig_regime             paired mean latency per destination in the low (<65%) and high (>=65%) scheduled Pi
                         regime, one panel per block
  fig_service_queue      mean service time and mean wait (receive -> execution start) per destination and block
Destinations use validated categorical slots 1-3 in fixed order (Pi, Jetson, Cloud) and are also direct-labelled
or legended, so identity never depends on colour alone.
"""
import argparse
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

NODES = ("mist-ros", "fog-jetson", "cloud-luffyub")
NAMES = {"mist-ros": "Pi 4 (mist)", "fog-jetson": "Jetson Nano (fog)", "cloud-luffyub": "Cloud (80 ms RTT)"}
COLORS = {"mist-ros": "#257de0", "fog-jetson": "#f47230", "cloud-luffyub": "#00b894"}
MARKERS = {"mist-ros": "o", "fog-jetson": "s", "cloud-luffyub": "D"}
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
DEADLINE_MS = 500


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


def legend_top(fig, handles, ncol):
    fig.legend(handles=handles, loc="upper center", ncol=ncol, frameon=False, fontsize=8,
               bbox_to_anchor=(0.5, 1.04))


def node_handles(extra=()):
    hs = [plt.Line2D([], [], color=COLORS[n], marker=MARKERS[n], linestyle="", markersize=6, label=NAMES[n])
          for n in NODES]
    return hs + list(extra)


def fig_latency(s, outdir):
    blocks = sorted(s["routes"])
    fig, ax = plt.subplots(figsize=(7.0, 3.0))
    style(ax)
    for j, n in enumerate(NODES):
        xs = [i + (j - 1) * 0.22 for i in range(len(blocks))]
        mean = [s["routes"][b][n]["mean_ms"] for b in blocks]
        p95 = [s["routes"][b][n]["p95_ms"] for b in blocks]
        for x, m, p in zip(xs, mean, p95):
            if m is not None and p is not None:
                ax.plot([x, x], [m, p], color=COLORS[n], linewidth=1.2, alpha=0.6)
        ax.plot(xs, mean, MARKERS[n], color=COLORS[n], markersize=6, markeredgecolor="white", markeredgewidth=0.8)
        ax.plot(xs, p95, MARKERS[n], markerfacecolor="white", markeredgecolor=COLORS[n], markersize=6,
                markeredgewidth=1.2)
    top = max(p for b in blocks for n in NODES for p in [s["routes"][b][n]["p95_ms"]] if p is not None)
    if top > 0.6 * DEADLINE_MS:
        ax.axhline(DEADLINE_MS, color=INK2, linestyle="--", linewidth=1)
        ax.text(len(blocks) - 0.5, DEADLINE_MS, " deadline 500 ms", fontsize=7, color=INK2, va="bottom", ha="right")
    ax.set_xticks(range(len(blocks)))
    ax.set_xticklabels(blocks, fontsize=8)
    ax.set_ylabel("client latency (ms)", fontsize=9, color=INK)
    ax.set_xlabel("block (load and request seed)", fontsize=9, color=INK)
    extra = [plt.Line2D([], [], color=INK2, marker="o", linestyle="", label="mean"),
             plt.Line2D([], [], color=INK2, marker="o", markerfacecolor="white", linestyle="", label="p95")]
    legend_top(fig, node_handles(extra), 5)
    save(fig, outdir, "fig_latency_by_block")


def fig_gain(s, outdir):
    blocks = sorted(s["paired"])
    G = [s["paired"][b]["all"]["G_ms"] for b in blocks]
    M = [s["paired"][b]["all"]["margin_ms"] for b in blocks]
    fig, ax = plt.subplots(figsize=(5.2, 2.8))
    style(ax)
    ax.bar(range(len(blocks)), G, width=0.5, color="#257de0", edgecolor="white", linewidth=2, label="G$_b$ (hindsight)")
    ax.plot(range(len(blocks)), M, "_", color=INK, markersize=22, markeredgewidth=2,
            label="reference max(3 ms, 5%)")
    for i, g in enumerate(G):
        ax.text(i, g, "%.2f" % g, ha="center", va="bottom", fontsize=7, color=INK)
    ax.set_xticks(range(len(blocks)))
    ax.set_xticklabels(blocks, fontsize=8)
    ax.set_ylabel("retrospective saving G (ms)", fontsize=9, color=INK)
    ax.set_ylim(0, max(max(G), max(M)) * 1.25 + 0.5)
    legend_top(fig, ax.get_legend_handles_labels()[0], 2)
    save(fig, outdir, "fig_gain_by_block")


def fig_regime(s, outdir):
    blocks = sorted(s["paired"])
    fig, axes = plt.subplots(1, len(blocks), figsize=(1.45 * len(blocks) + 1, 2.9), sharey=True)
    axes = axes if len(blocks) > 1 else [axes]
    for ax, b in zip(axes, blocks):
        style(ax)
        g = s["paired"][b]
        for n in NODES:
            ys = [(g[r] or {}).get("mean_ms", {}).get(n) if g.get(r) else None for r in ("low", "high")]
            if None in ys:
                continue
            ax.plot([0, 1], ys, "-", color=COLORS[n], linewidth=2)
            ax.plot([0, 1], ys, MARKERS[n], color=COLORS[n], markersize=5, markeredgecolor="white")
        ax.set_xticks([0, 1])
        ax.set_xticklabels(["low\n(n=%s)" % (g["low"] or {}).get("n", 0), "high\n(n=%s)" % (g["high"] or {}).get("n", 0)],
                           fontsize=7)
        ax.set_xlim(-0.3, 1.3)
        ax.set_title(b, fontsize=8, color=INK)
    axes[0].set_ylabel("paired mean latency (ms)", fontsize=9, color=INK)
    legend_top(fig, node_handles(), 3)
    fig.text(0.5, -0.06, "scheduled Pi load regime (< 65% vs >= 65%)", ha="center", fontsize=9, color=INK)
    save(fig, outdir, "fig_regime")


def fig_service_queue(s, outdir):
    blocks = sorted(s["routes"])
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 2.8))
    for ax, key, lab in ((axes[0], "service_ms", "mean service time (ms)"),
                         (axes[1], "queue_and_startup_ms", "mean wait before execution (ms)")):
        style(ax)
        for j, n in enumerate(NODES):
            xs = [i + (j - 1) * 0.22 for i in range(len(blocks))]
            ax.plot(xs, [s["routes"][b][n][key] for b in blocks], MARKERS[n], color=COLORS[n], markersize=6,
                    markeredgecolor="white", markeredgewidth=0.8)
        ax.set_xticks(range(len(blocks)))
        ax.set_xticklabels(blocks, fontsize=7, rotation=30)
        ax.set_ylabel(lab, fontsize=9, color=INK)
    legend_top(fig, node_handles(), 3)
    fig.tight_layout()
    save(fig, outdir, "fig_service_queue")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("summary")
    ap.add_argument("--outdir", required=True)
    a = ap.parse_args()
    s = json.load(open(a.summary))
    os.makedirs(a.outdir, exist_ok=True)
    fig_latency(s, a.outdir)
    fig_gain(s, a.outdir)
    fig_regime(s, a.outdir)
    fig_service_queue(s, a.outdir)
    print("figures written to", a.outdir)


if __name__ == "__main__":
    main()
