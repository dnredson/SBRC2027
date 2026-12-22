"""Summarise an exploratory LLM-decider benchmark session (no tuning, no confirmatory claim).

python3 experiments/continuum_v2/analyze_bench.py data/continuum_v2/llm_bench/<session> > analysis/continuum_v2/<session>.json

Decomposition on IDENTICAL synthetic snapshots, per warm call with measured decision time d:
  immediate   heuristic H decided at once (d_H ~ microseconds)
  delayed     the same choice of H applied after d (paired-delay control, same initial snapshot)
  llm         the LLM choice applied after d
  temporal cost   = J(delayed) - J(immediate)       (cost of waiting, choice fixed)
  decision effect = J(llm) - J(delayed)             (choice quality at equal delay)
  net             = J(llm) - J(immediate)
H = last_value for 'conventional', pred_unc for 'temporal'/'uncertainty' (strongest heuristic with the
same information), and the snapshot-cost reference shown to the model in 'uncertainty'.
Invalid answers and timeouts are scored with the declared fallback (last_value) applied after d.
"""
import json
import math
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from freshbind.continuum import strategies as S  # noqa: E402
from freshbind.continuum.snapshot import oracle_label, score  # noqa: E402

PAIR = dict(conventional="last_value", temporal="pred_unc", uncertainty="pred_unc")


def q(xs, p):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    k = (len(xs) - 1) * p
    lo = int(math.floor(k))
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def boot_ci(xs, reps=2000, seed=11):
    import random
    rnd = random.Random(seed)
    xs = [x for x in xs if x is not None]
    if len(xs) < 2:
        return None
    ms = sorted(sum(rnd.choice(xs) for _ in xs) / len(xs) for _ in range(reps))
    return [ms[int(0.025 * reps)], ms[int(0.975 * reps) - 1]]


def main(sess):
    calls = [json.loads(l) for l in open(os.path.join(sess, "calls.jsonl"))]
    meta = json.load(open(os.path.join(sess, "session.json")))
    snaps = {s["id"]: s for s in json.load(open(meta["snapshots"]))["snapshots"]}
    out = dict(session=os.path.basename(sess), exploratory=True, ollama_version=meta.get("ollama_version"),
               provider=meta.get("provider", "ollama"), mock=meta.get("mock", False),
               snapshot_set=meta["snapshots"], models={})
    groups = defaultdict(list)
    for c in calls:
        groups[(c["model"], c["phase"] if not c["phase"].startswith("conc") else c["phase"], c["info"])].append(c)
    for (model, phase, info), cs in sorted(groups.items()):
        valid = [c for c in cs if c.get("label")]
        walls = [c.get("wall_ms") for c in cs if c.get("wall_ms")]
        row = dict(n=len(cs), valid=len(valid), invalid=sum(1 for c in cs if not c.get("label") and not c.get("timeout")),
                   timeouts=sum(1 for c in cs if c.get("timeout")),
                   reasons=dict(Counter(c.get("reason") for c in cs)),
                   wall_ms=dict(mean=mean(walls), p50=q(walls, .5), p95=q(walls, .95), max=max(walls) if walls else None),
                   ttft_ms_p50=q([c.get("ttft_ms") for c in cs], .5),
                   load_ms_mean=mean([c.get("load_ms") for c in cs]),
                   prompt_tokens_mean=mean([c.get("prompt_tokens") for c in cs]),
                   output_tokens_mean=mean([c.get("output_tokens") for c in cs]),
                   thinking_chars_mean=mean([c.get("thinking_chars") for c in cs]),
                   prompt_tok_per_s=mean([c["prompt_tokens"] / c["prompt_eval_ms"] * 1e3 for c in cs
                                          if c.get("prompt_tokens") and c.get("prompt_eval_ms")]),
                   eval_tok_per_s=mean([c["output_tokens"] / c["eval_ms"] * 1e3 for c in cs
                                        if c.get("output_tokens") and c.get("eval_ms")]),
                   overhead_ms_p50=q([c["wall_ms"] - c["total_ms"] for c in cs if c.get("wall_ms") and c.get("total_ms")], .5),
                   gpu_busy_mean=mean([c["window"].get("gpu_busy_mean") for c in cs]),
                   vram_mib_max=max([c["window"].get("vram_used_mib_max") or 0 for c in cs]),
                   power_w_mean=mean([c["window"].get("power_w_mean") for c in cs]),
                   ollama_cpu_s_per_call=mean([c["window"].get("ollama_cpu_s") for c in cs]),
                   label_share=dict(Counter(str(c.get("label")) for c in cs)))
        if phase == "think" or phase.startswith(("warm", "conc")):
            agree = defaultdict(int)
            dec = defaultdict(list)
            per_class = defaultdict(lambda: defaultdict(list))
            for c in cs:
                s = snaps[c["snap"]]
                d = c.get("wall_ms") or 0.0
                lab = c.get("label") or S.last_value(s)[0]           # declared fallback
                h = PAIR[info]
                hl = S.HEURISTICS[h](s)[0]
                for name, ref in (("oracle", oracle_label(s)), ("last_value", S.last_value(s)[0]),
                                  ("pred_unc", S.pred_unc(s)[0]), ("oracle_at_d", min(
                                      (x["label"] for x in s["sites"]), key=lambda L: score(s, L, d)["objective"]))):
                    agree[name] += (c.get("label") == ref)
                J_imm = score(s, hl, 0.0)["objective"]
                J_del = score(s, hl, d)["objective"]
                J_llm = score(s, lab, d)["objective"]
                dec["temporal_cost"].append(J_del - J_imm)
                dec["decision_effect"].append(J_llm - J_del)
                dec["net"].append(J_llm - J_imm)
                dec["miss_llm"].append(1.0 if score(s, lab, d)["miss"] else 0.0)
                dec["miss_immediate"].append(1.0 if score(s, hl, 0.0)["miss"] else 0.0)
                per_class[s["klass"]]["net"].append(J_llm - J_imm)
                per_class[s["klass"]]["decision_effect"].append(J_llm - J_del)
            row["agreement"] = {k: v / len(cs) for k, v in agree.items()}
            row["paired_heuristic"] = PAIR[info]
            row["decomposition"] = {k: dict(mean=mean(v), ci95=boot_ci(v)) for k, v in dec.items()}
            row["by_class"] = {k: {m: dict(n=len(v), mean=mean(v), ci95=boot_ci(v)) for m, v in d.items()}
                               for k, d in per_class.items()}
        out["models"].setdefault(model, {})["%s/%s" % (phase, info)] = row
    for model, m in meta["models"].items():
        out["models"].setdefault(model, {})["_session"] = m
    print(json.dumps(out, indent=1, sort_keys=True, default=str))


if __name__ == "__main__":
    main(sys.argv[1])
