#!/usr/bin/env python3
"""E0.6b decision function, version 2 (post-hoc correction; see reports/E06B_PROTOCOL_ERRATUM.md).

NOT part of the frozen E0.6b analysis.  experiments/e06b/analyze.py (sha256 2903f6a4...) and
experiments/e06b/PROTOCOL.md (sha256 55f08c5a...) are preserved unchanged, and so are their outputs.
This module (i) re-derives every criterion from the *published* confirmatory_summary.json without
recomputing any statistic, and (ii) maps the criteria to consequences with two corrections:

  C1  the protocol's exception "only (b) passes" is handled explicitly (analyze.py ignored it);
  C2  no estimator is promoted on the strength of another estimator's result: each strategy is
      classified only from the contrasts that involve its own estimator (TE-B vs TE-A).

Ambiguities that the frozen protocol does not resolve are resolved conservatively and flagged
in the output (`resolution_notes`).  Written AFTER the confirmatory result was known; it must not be
used to change the conclusion of the 2026-12-21 campaign (it does not: see the erratum).
"""
import argparse
import itertools
import json
from pathlib import Path

ALPHA = 0.05
P2_DIFF_PP = -1.5
P2_MIN_BLOCKS = 10
INTERVALS = ("15", "30")          # primary; 5 s is secondary
VERSION = "e06b-decision-v2"

CRITERIA = ("P1a", "P1b_te_b", "P1b_te_a", "P2_te_b", "P2_te_a")


# ------------------------------------------------------------------ criteria from the published summary
def p1_component(comp, margin, p_key):
    """Point estimate >= margin at 15 and 30 s, and the (IU or Holm-adjusted) p < alpha."""
    by = comp["by_interval"]
    points = all(by[T]["point"] >= margin for T in INTERVALS)
    return bool(points and comp[p_key] < ALPHA)


def p2_component(est):
    return bool(est["mean_diff_pp"] <= P2_DIFF_PP and est["blocks_better"] >= P2_MIN_BLOCKS and est["holm_p"] < ALPHA)


def criteria_from_summary(s):
    p1, p2 = s["P1"], s["P2"]
    a = p1["a_cpu_unc_te_b_vs_cpu_gb"]
    return dict(
        P1a=p1_component(a, a["margin"], "p_iu_15_30"),
        P1b_te_b=p1_component(p1["b_unc_te_b_vs_last_value"], p1["b_unc_te_b_vs_last_value"]["margin"], "holm_p"),
        P1b_te_a=p1_component(p1["b_unc_te_a_vs_last_value"], p1["b_unc_te_a_vs_last_value"]["margin"], "holm_p"),
        P2_te_b=p2_component(p2["te_b"]),
        P2_te_a=p2_component(p2["te_a"]),
    )


# ------------------------------------------------------------------ frozen (literal) aggregate, for comparison
def literal_protocol(c):
    """Aggregates exactly as written in PROTOCOL.md section 4 (including the cross-estimator (b) rule)."""
    p1b = c["P1b_te_b"] or c["P1b_te_a"]
    p1 = c["P1a"] and p1b
    p2 = c["P2_te_b"]
    return dict(P1a=c["P1a"], P1b=p1b, P1=p1, P2=p2, only_b_exception=bool(p1b and not c["P1a"]))


# ------------------------------------------------------------------ v2 consequences
def decide(c):
    """c: dict with the five booleans in CRITERIA.  Returns strategy roles and permitted claims.

    Roles: "primary", "secondary", "excluded".  Claims are per estimator.
    """
    assert set(c) == set(CRITERIA), c
    c = {k: bool(v) for k, v in c.items()}
    notes = []
    lit = literal_protocol(c)

    # Claims: only from each estimator's own evidence (C2).
    claims = {
        "te_b": dict(decision_utility_vs_last_value=c["P1b_te_b"],
                     decision_utility_on_top_of_state_reconstruction=c["P1a"],
                     estimation_vs_age_only=c["P2_te_b"]),
        "te_a": dict(decision_utility_vs_last_value=c["P1b_te_a"],
                     decision_utility_on_top_of_state_reconstruction=None,   # not tested in E0.6b
                     estimation_vs_age_only=c["P2_te_a"]),
    }

    any_decision = c["P1a"] or c["P1b_te_b"] or c["P1b_te_a"]

    roles = {"last_value": "primary", "ewma": "primary", "cpu_gb": "primary"}

    # unc_te_b: primary only with TE-B's own decisional evidence vs Last Value.
    if c["P1b_te_b"]:
        roles["unc_te_b"] = "primary"
    elif c["P1a"] or c["P2_te_b"]:
        roles["unc_te_b"] = "secondary"
    else:
        roles["unc_te_b"] = "excluded"

    # cpu_unc_te_b: primary only if (a) passes AND TE-B's own (b) passes (literal P1 restricted to TE-B).
    if c["P1a"] and c["P1b_te_b"]:
        roles["cpu_unc_te_b"] = "primary"
    elif c["P1a"] or c["P1b_te_b"] or c["P2_te_b"]:
        roles["cpu_unc_te_b"] = "secondary"
        if c["P1a"] and not c["P1b_te_b"]:
            notes.append("P1a passes without TE-B's own (b): cpu_unc_te_b kept secondary "
                         "(literal protocol would require P1b, here not satisfied by TE-B)")
    else:
        roles["cpu_unc_te_b"] = "excluded"

    # unc_te_a: primary only with TE-A's own decisional evidence (never inferred from TE-B, and vice-versa).
    if c["P1b_te_a"]:
        roles["unc_te_a"] = "primary"
    elif c["P2_te_a"]:
        roles["unc_te_a"] = "secondary"
    else:
        roles["unc_te_a"] = "excluded"

    if c["P1b_te_a"] and not c["P1b_te_b"]:
        notes.append("P1b satisfied only by TE-A: TE-B policies are NOT promoted (correction C2); "
                     "the literal protocol would have promoted unc_te_b")
    if lit["only_b_exception"]:
        notes.append("only-(b) exception of PROTOCOL.md applies (handled explicitly; correction C1)")
    if any_decision and not lit["P2"]:
        notes.append("decision evidence without TE-B estimation pass: claims restricted to decisional "
                     "utility of the estimator(s) that passed; r_hat treated as an ordinal risk score")

    # Stop as in the literal "P1 fail, P2 fail" row: no (b) contrast and no TE-B estimation pass.
    # P1a alone (without TE-B's P2) and TE-A's P2 alone do not keep the integration alive.
    stop = not (c["P1b_te_b"] or c["P1b_te_a"]) and not c["P2_te_b"]
    if c["P1b_te_b"] and not c["P1a"] and not c["P2_te_b"]:
        notes.append("ambiguity: only-(b) exception vs 'P1 fail, P2 fail' row; resolved by the exception "
                     "(decisional endpoint is primary), with decisional-only claims for TE-B")
    if stop:
        for k in ("unc_te_b", "cpu_unc_te_b", "unc_te_a"):
            roles[k] = "excluded"
    # Literal-table row, reported for traceability.
    row = ("P1 pass, P2 pass" if lit["P1"] and lit["P2"] else "P1 pass, P2 fail" if lit["P1"]
           else "P1 fail, P2 pass" if lit["P2"] else "P1 fail, P2 fail")
    return dict(version=VERSION, criteria=c, literal=lit, literal_table_row=row, roles=roles, claims=claims,
                stop_estimator_integration=stop, resolution_notes=notes)


def all_combinations():
    for bits in itertools.product((False, True), repeat=len(CRITERIA)):
        yield dict(zip(CRITERIA, bits))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--summary", type=Path, default=Path("analysis/e06b/confirmatory_summary.json"))
    ap.add_argument("--out", type=Path, default=Path("analysis/e06b-decision-v2"))
    a = ap.parse_args()
    import hashlib
    raw = a.summary.read_bytes()
    s = json.loads(raw)
    c = criteria_from_summary(s)
    res = decide(c)
    res["input_summary_sha256"] = hashlib.sha256(raw).hexdigest()
    res["frozen_analyze_decision_text"] = s["decision"]
    res["frozen_flags"] = dict(P1a_pass=s["P1"]["P1a_pass"], P1b_pass=s["P1"]["P1b_pass"],
                               P1_pass=s["P1"]["P1_pass"], P2_pass=s["P2"]["P2_pass"])
    res["consistent_with_frozen_flags"] = (res["literal"]["P1a"] == s["P1"]["P1a_pass"]
                                           and res["literal"]["P1b"] == s["P1"]["P1b_pass"]
                                           and res["literal"]["P1"] == s["P1"]["P1_pass"]
                                           and res["literal"]["P2"] == s["P2"]["P2_pass"])
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "decision_v2.json").write_text(json.dumps(res, indent=1))
    table = [dict(criteria=k, **{x: v for x, v in decide(k).items() if x in ("literal_table_row", "roles",
                                                                              "stop_estimator_integration")})
             for k in all_combinations()]
    (a.out / "decision_v2_all_combinations.json").write_text(json.dumps(table, indent=1))
    print(json.dumps({k: res[k] for k in ("criteria", "literal_table_row", "roles", "resolution_notes",
                                          "consistent_with_frozen_flags")}, indent=1))


if __name__ == "__main__":
    main()
