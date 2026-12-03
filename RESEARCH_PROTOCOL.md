# FreshBind research protocol v0.1 — 2026-12-03

Status: exploratory, subject to revision before confirmatory campaigns. No claim of novelty or positive results yet.

## Research questions and hypotheses
RQ1: How do telemetry age and resource dynamics affect binding decisions? H1: age-related estimation error and decision degradation depend on resource dynamics.
RQ2: Does volatility-aware binding outperform load/network-aware and age-only policies? H2: historical dynamics provide incremental predictive value.
RQ3: Can performance improve under an equal monitoring budget? H3: comparable or better latency/deadline performance at equal control traffic.

## Scope
Binding initially means per-request selection among preinstalled workers, not container migration or DAG placement. Proposed nodes: RPi4, Jetson Nano, desktop/VM; controller RPi3 or separate host. Calibrate heterogeneous service rates, queueing and network costs. Separate application path from telemetry path. E0 uses one Linux node only.

## Evidence and stages
E0: characterize held-last-value estimation error offline; E1: measure binding degradation; E2: fit risk models; E3: compare round robin, load-aware, network-aware, age-aware, FreshBind and privileged current-state reference; E4: compare performance versus monitoring bytes and sampling overhead. E1/E2 may share runs. No oracle claim of true counterfactual optimality.
Candidate risk: conditional expected absolute error given age and past resource dynamics; age times volatility is only a candidate, not assumed correct. Compare age-only, persistence and simple historical-change estimators. Use only observations actually available to decision maker.
Preliminary literature leads (metadata/full text and novelty must be independently verified): 10.1016/j.comnet.2022.108935; 10.1109/NetSoft60951.2024.10588941; 10.1109/TNET.2020.2980061; 10.1109/JSAIT.2023.3344760; 10.1109/JIOT.2026.3676785.

## Controls
Record software/hardware, temperature, clock quality, seeds and actual workload. Match mean load across dynamics; distinguish update period from observed age and sampling window. Randomize run order and update phase, pair traces across policies, separate calibration/evaluation by whole runs. Report effect sizes and run-level uncertainty; do not treat correlated samples as independent replicates. Preserve failures and raw data. Freeze confirmatory settings after pilot. Negative outcomes are valid.
Primary E0 endpoint: absolute error in CPU percentage points at decision grid; secondary: RMSE, signed error, p95 error, empirical age distribution. E1–E4 endpoints: request latency, deadline misses, throughput, failures, controller overhead, monitoring bytes. Final run counts and deadlines depend on pilot.
