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
# Anthropic decider for an OPTIONAL matrix-B arm (not in `arms`, never run without separate approval):
# same request as the API characterisation cell H-warm; spending through the persistent ledger.
ANTHROPIC = dict(kind="anthropic", model="claude-haiku-5-5", key_env="FRESHBIND_ANTHROPIC_API_KEY", thinking="disabled",
                 effort="low", structured=True, max_output_tokens=32, timeout_s=5.0, allow_paid=True,
                 price_in_per_mtok=0.10, price_out_per_mtok=0.50, ledger_campaign="matrixB-api")
SNAPSHOT_PROMPT = dict(prompt_format="snapshot", llm_fallback="cv2_last_value", cv2_fallback="last_value")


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
    # continuum-v2 queue-aware arms (need queue telemetry): the snapshot strategies applied live, LLM prompts
    # identical to the local benchmark / API characterisation text, paired controls against both the
    # simplest and the best immediate heuristic (d* is defined against the best immediate heuristic)
    a.update(q_lv=dict(policy="cv2_last_value"), q_aoi=dict(policy="cv2_aoi"), q_pred_unc=dict(policy="cv2_pred_unc"))
    for info in ("temporal", "uncertainty"):
        a["llmq_" + info[:4]] = dict(policy="llm_v2", policy_args=dict(SNAPSHOT_PROMPT, backend=OLLAMA, llm_info=info))
    a["pd_qlv_temp"] = dict(policy="paired_delay", policy_args=dict(base_policy="cv2_last_value", paired_arm="llmq_temp"))
    a["pd_qpu_temp"] = dict(policy="paired_delay", policy_args=dict(base_policy="cv2_pred_unc", paired_arm="llmq_temp"))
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


def build(name, cells, arm_names, blocks_per_cell, seed0, remote, queue_telemetry=False, extra=None):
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
    fixed = dict(warmup_s=60, duration_s=300, cooldown_s=20, arrivals="poisson",
                           deadlines="configs/testbed/deadlines.e1.json", inflight_weight=1.0,
                           load_generator="e06b", align_start_s=60, refresh="none",
                           e06b_load={"mist": ["regime_switch", 45, 18], "fog": ["regime_switch", 35, 18],
                                      "cloud": ["triangle", 20, 8]})
    note = ("DRAFT. Provisional rates from historical CPU service times; recompute from session "
            "calibration before registration. Requires: cloud VM, queue telemetry (D1), deployed "
            "continuum code, approved remote decider for api_* arms.")
    if queue_telemetry:
        fixed["queue_telemetry"] = True
    out = dict(name="continuum-v2-" + name, status="draft", note=note, arms=use, explicit_order=order, fixed=fixed,
               blocks=blocks)
    out.update(extra or {})
    return out


A_ARMS = ["fixed_mist", "fixed_fog", "fixed_cloud", "rr", "lv", "ewma", "aoi", "pred", "te_a", "te_b", "pred_unc",
          "llm_conv", "llm_temp", "llm_unce", "pd_lv_temp", "pd_pu_unce", "api_temp", "pd_lv_api"]
B_ARMS = ["fixed_mist", "fixed_fog", "fixed_cloud", "lv", "q_lv", "q_pred_unc", "llmq_temp", "llmq_unce",
          "pd_qlv_temp", "pd_qpu_temp"]
B_EXTRA = dict(
    version="B-v2 (2026-12-22)",
    note=("DRAFT v2. Queue telemetry implemented (agent --worker-port, flag queue_telemetry), NOT yet deployed on "
          "the devices. Provisional rates from historical CPU service times; recompute from session calibration. "
          "Requires: cloud VM (D2), deployment of the continuum-v2 code with receipts (D3), calibration of "
          "us_per_point per site, blinded variance-based sizing (protocol 5.4) before the number of blocks is "
          "frozen. lv (CPU-only, legacy) is kept as the bridge to the historical results."),
    changes_from_v1=["queue telemetry on (fixed.queue_telemetry)", "cv2_* heuristics replace the CPU-only pred_unc",
                     "LLM prompts = snapshot.render (same text as local benchmark and API characterisation)",
                     "paired controls against cv2_last_value AND cv2_pred_unc (best immediate heuristic)",
                     "8 -> 6 blocks per cell to keep the wall time (~15 h) of v1 until sizing"],
    optional_arms=dict(
        api_q_temp=dict(policy="llm_v2", policy_args=dict(SNAPSHOT_PROMPT, backend=ANTHROPIC, llm_info="temporal")),
        pd_qpu_api=dict(policy="paired_delay", policy_args=dict(base_policy="cv2_pred_unc", paired_arm="api_q_temp")),
        status="not runnable: needs the API characterisation results, a separately approved ledger campaign "
               "'matrixB-api' and explicit inclusion in `arms`"),
    hypotheses_dstar=["H-d1: the paired delay control pd_qpu_temp loses to q_pred_unc by the temporal cost predicted "
                      "from the measured decision latency (replay: d* ~ 13 ms vs pred_unc)",
                      "H-d2: llmq_* minus pd_* (same delay) estimates the decision effect live; replay predicted "
                      "it non-negative (no gain) at conventional/temporal levels"])

if __name__ == "__main__":
    out = "configs/continuum_v2"
    os.makedirs(out, exist_ok=True)
    A = build("A", [(m, r, T) for m in ("mixed", "high") for r in (0.5, 0.9, 1.3) for T in (1, 5)], A_ARMS, 5,
              910000, True)
    B = build("B", [("mixed", r, 5) for r in (0.5, 0.9)], B_ARMS, 6, 920000, False, queue_telemetry=True,
              extra=B_EXTRA)
    for tag, m in (("A", A), ("B", B)):
        with open(os.path.join(out, "matrix.%s.draft.json" % tag), "w") as f:
            json.dump(m, f, indent=1, sort_keys=True)
        runs = len(m["explicit_order"])
        print(tag, "blocks", len(m["blocks"]), "arms", len(m["arms"]), "runs", runs,
              "rates", sorted({b["fixed"]["rate"] for b in m["blocks"]}),
              "wall_h(7 min/run)", round(runs * 7 / 60, 1))
