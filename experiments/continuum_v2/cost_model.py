"""Cost estimates for continuum-v2 (no API call, no provisioning).  Prices as of 22/12/2026, see
reports/CONTINUUM_V2_COSTS.md for sources; VM prices from secondary trackers must be confirmed in the
provider calculator before any procurement.

python3 experiments/continuum_v2/cost_model.py > analysis/continuum_v2/costs.json
"""
import json

# measured locally (qwen tokenizer): conventional/temporal/uncertainty prompt tokens 210/352/420, output ~10
TOKENS_IN = {"temporal": round(352 * 1.3), "uncertainty": round(420 * 1.3)}   # +30% tokenizer margin
TOKENS_OUT = 15
REASONING_OUT = 300            # extra billed output tokens if a reasoning model cannot be set to zero effort
API = {  # USD per million tokens (input, output, reasoning model?)
    "anthropic/claude-haiku-5.5": (0.10, 0.50, False),
    "anthropic/claude-sonnet-5.5": (2.00, 10.00, False),
    "anthropic/claude-opus-5.5": (4.00, 20.00, False),
    "openai/gpt-5-nano": (0.05, 0.40, True),
    "openai/gpt-5-mini": (0.25, 2.00, True),
    "openai/gpt-5.4-nano": (0.20, 1.25, True),
    "openai/gpt-5.4-mini": (0.75, 4.50, True),
}
DECISIONS = {"smoke_1k": 1000, "pilot_10k": 10000, "B_optional_api_arms_21k": 21000, "A_api_arm_82k": 82149,
             "A_x3_info_levels_250k": 250000}
VM = {  # USD/h on demand, Linux; storage USD/GB-month; egress USD/GB; public IPv4 USD/h
    "aws/sa-east-1/c7g.large (2 vCPU Graviton3, 4 GiB)": dict(h=0.1111, gb_month=0.152, egress=0.15, ipv4=0.005),
    "aws/sa-east-1/t3.medium (2 vCPU burstable, 4 GiB)": dict(h=0.0672, gb_month=0.152, egress=0.15, ipv4=0.005),
    "aws/us-east-1/c7g.large (WAN-distance level)": dict(h=0.0725, gb_month=0.080, egress=0.09, ipv4=0.005),
    "gcp/southamerica-east1/e2-standard-2 (2 vCPU, 8 GiB)": dict(h=0.1064, gb_month=0.10, egress=0.12, ipv4=0.005),
    "azure/brazilsouth/D2as_v5 (2 vCPU, 8 GiB; range 0.138-0.23)": dict(h=0.23, gb_month=0.15, egress=0.181, ipv4=0.005),
}
DISK_GB, EGRESS_GB = 30, 5     # system + traces; ~1.5 M requests x ~2 KB + telemetry, generous
HOURS = {"10h": 10, "30h": 30, "60h": 60, "matrix_B_16h": 16, "matrix_A_130h": 130}


def api_costs():
    out = {}
    for name, (pin, pout, reasoning) in API.items():
        row = {}
        for info, tin in TOKENS_IN.items():
            per = (tin * pin + TOKENS_OUT * pout) / 1e6
            per_r = (tin * pin + (TOKENS_OUT + REASONING_OUT) * pout) / 1e6 if reasoning else per
            row[info] = dict(per_decision_usd=per, per_decision_with_reasoning_usd=per_r,
                             totals={k: dict(usd=per * n, usd_with_reasoning=per_r * n) for k, n in DECISIONS.items()})
        out[name] = row
    return out


def vm_costs():
    out = {}
    for name, p in VM.items():
        out[name] = {k: dict(compute=p["h"] * h, disk=DISK_GB * p["gb_month"] * h / 730.0, ipv4=p["ipv4"] * h,
                             egress=EGRESS_GB * p["egress"],
                             total=p["h"] * h + DISK_GB * p["gb_month"] * h / 730.0 + p["ipv4"] * h + EGRESS_GB * p["egress"])
                     for k, h in HOURS.items()}
    return out


if __name__ == "__main__":
    print(json.dumps(dict(tokens_in=TOKENS_IN, tokens_out=TOKENS_OUT, reasoning_out=REASONING_OUT, api=api_costs(),
                          vm=vm_costs(), disk_gb=DISK_GB, egress_gb=EGRESS_GB), indent=1, sort_keys=True))
