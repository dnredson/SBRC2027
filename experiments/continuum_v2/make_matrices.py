"""Generate the continuum-v2 DRAFT matrices A (complete) and B (reduced).  Never runnable as is:
status is "draft" and arrival rates are PROVISIONAL, derived from historical single-slot CPU service
times.  Before registration, rates must be recomputed from the session calibration (protocol §5.2),
and the cloud site, remote decider and queue telemetry must exist.

python3 experiments/continuum_v2/make_matrices.py   (writes configs/continuum_v2/matrix.{A,B}.draft.json)
"""
import json
import os
import random

SITES = ("mist", "fog", "cloud")
# historical single-slot execution time (ms) per class: low/medium measured; high scaled linearly by
# points (20000/5100) from medium - PROVISIONAL, to be replaced by session calibration
SVC = {"mist": {"medium": 86.1, "high": 337.6}, "fog": {"medium": 268.9, "high": 1054.5}}
MIX = {"mixed": ("medium", "high"), "high": ("high",)}
DEMAND_ARG = {"mixed": "medium+high", "high": "high"}
OLLAMA = dict(kind="ollama", model="qwen3.6:35b", timeout_s=2.0)
REMOTE = dict(kind="openai", model="TO-BE-APPROVED", key_env="FRESHBIND_REMOTE_KEY", timeout_s=5.0)


def edge_capacity(mix):
    """req/s that mist + fog serve with one slot each under the class mix (equal shares)."""
    classes = MIX[mix]
    return sum(1000.0 / (sum(SVC[s][c] for c in classes) / len(classes)) for s in ("mist", "fog"))


def arms(remote):
    a = {"fixed_" + s: dict(policy="fixed", fixed_node=s) for s in SITES}
    a.update(rr=dict(policy="round_robin"), lv=dict(policy="last_value"), ewma=dict(policy="ewma"),
             aoi=dict(policy="aoi_aware"), pred=dict(policy="cpu_gb"), te_a=dict(policy="unc_te_a"),
             te_b=dict(policy="unc_te_b"), pred_unc=dict(policy="cpu_unc_te_b"))
    for info in ("conventional", "temporal", "uncertainty"):
        a["llm_" + info[:4]] = dict(policy="llm_v2", policy_args=dict(backend=OLLAMA, llm_info=info,
                                                                       llm_fallback="last_value"))
    a["pd_lv_temp"] = dict(policy="paired_delay", policy_args=dict(base_policy="last_value", paired_arm="llm_temp"))
    a["pd_pu_unce"] = dict(policy="paired_delay", policy_args=dict(base_policy="cpu_unc_te_b", paired_arm="llm_unce"))
    if remote:
        a["api_temp"] = dict(policy="llm_v2", policy_args=dict(backend=REMOTE, llm_info="temporal",
                                                                llm_fallback="last_value"))
        a["pd_lv_api"] = dict(policy="paired_delay", policy_args=dict(base_policy="last_value", paired_arm="api_temp"))
    return a


def ordered(names, pairs, rnd):
    """Random order in which each paired arm follows its LLM arm."""
    while True:
        o = list(names)
        rnd.shuffle(o)
        if all(o.index(p) > o.index(src) for p, src in pairs.items() if p in o):
            return o


def build(name, cells, arm_names, blocks_per_cell, seed0, remote):
    all_arms = arms(remote)
    use = {k: all_arms[k] for k in arm_names}
    pairs = {k: v["policy_args"]["paired_arm"] for k, v in use.items() if v["policy"] == "paired_delay"}
    rnd = random.Random("continuum-v2-%s" % name)
    blocks, order = [], []
    k = 0
    cell_list = list(cells)
    rnd.shuffle(cell_list)
    for b in range(blocks_per_cell):                  # replicate b of every cell, cells in random order
        for (mix, rho, T) in cell_list:
            k += 1
            bname = "%s-%s-r%.1f-T%d-b%d" % (name, mix, rho, T, b)
            rate = round(rho * edge_capacity(mix), 3)
            blocks.append(dict(name=bname, fixed=dict(exo_seed=seed0 + k, demand=DEMAND_ARG[mix], rate=rate,
                                                      interval_s=T, rho_edge=rho, mix=mix),
                               factors=dict(arm=sorted(use))))
            order += [[bname, a] for a in ordered(sorted(use), pairs, rnd)]
    return dict(name="continuum-v2-" + name, status="draft",
                note=("DRAFT. Provisional rates from historical CPU service times; recompute from session "
                      "calibration before registration. Requires: cloud VM, queue telemetry (D1), deployed "
                      "continuum code, approved remote decider for api_* arms."),
                arms=use, explicit_order=order,
                fixed=dict(warmup_s=60, duration_s=300, cooldown_s=20, arrivals="poisson",
                           deadlines="configs/testbed/deadlines.e1.json", inflight_weight=1.0,
                           load_generator="e06b", align_start_s=60, refresh="none",
                           e06b_load={"mist": ["regime_switch", 45, 18], "fog": ["regime_switch", 35, 18],
                                      "cloud": ["triangle", 20, 8]}),
                blocks=blocks)


A_ARMS = ["fixed_mist", "fixed_fog", "fixed_cloud", "rr", "lv", "ewma", "aoi", "pred", "te_a", "te_b", "pred_unc",
          "llm_conv", "llm_temp", "llm_unce", "pd_lv_temp", "pd_pu_unce", "api_temp", "pd_lv_api"]
B_ARMS = ["fixed_mist", "fixed_fog", "fixed_cloud", "lv", "pred_unc", "llm_temp", "llm_unce", "pd_lv_temp"]

if __name__ == "__main__":
    out = "configs/continuum_v2"
    os.makedirs(out, exist_ok=True)
    A = build("A", [(m, r, T) for m in ("mixed", "high") for r in (0.5, 0.9, 1.3) for T in (1, 5)], A_ARMS, 5,
              910000, True)
    B = build("B", [("mixed", r, 5) for r in (0.5, 0.9)], B_ARMS, 8, 920000, False)
    for tag, m in (("A", A), ("B", B)):
        with open(os.path.join(out, "matrix.%s.draft.json" % tag), "w") as f:
            json.dump(m, f, indent=1, sort_keys=True)
        runs = len(m["explicit_order"])
        print(tag, "blocks", len(m["blocks"]), "arms", len(m["arms"]), "runs", runs,
              "rates", sorted({b["fixed"]["rate"] for b in m["blocks"]}),
              "wall_h(7 min/run)", round(runs * 7 / 60, 1))
