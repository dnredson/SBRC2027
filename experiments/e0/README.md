# E0 — Single-node pilot

Linux, Python 3.8+; standard library only. No sudo or network required. Use an otherwise idle Raspberry Pi 4. Run on mains power, with adequate cooling. The load generator uses one process per available CPU and duty cycles; targets are not measured utilization. /proc/stat records aggregate CPU busy fraction (idle+iowait excluded). Each sample represents the preceding measurement window, not instantaneous truth. Offline emulation assumes zero transport delay and holds the latest delivered sample; no claims about real network overhead or binding.

## Procedure
1. Clone repository and inspect system: uname -a; lscpu; free -h; cat /sys/class/thermal/thermal_zone0/temp (if present).
2. Smoke test: python3 experiments/e0/collect.py --seconds 30 --warmup 5 --seed 1 --output results/smoke
3. Pilot: python3 experiments/e0/collect.py --seconds 1200 --warmup 60 --seed 42 --output results/pilot-42
4. Analyze: python3 experiments/e0/analyze.py results/pilot-42
5. Send summary.csv and metadata.json plus raw CSV files for inspection; keep smoke results separate.
Repeat with independent seeds only after checking achieved mean, thermal behavior, sampling gaps and load profile. Collector randomizes order; profiles target 50% mean, but actual means may differ. Random profile is balanced in blocks of four 5-second slots (10, 30, 70, 90%); periodic alternates 20/80 every 5 seconds; burst uses 100% for 5 seconds and 33.33% for 15 seconds. Stable 50%. All cores follow same duty target; this is artificial controlled background load, not a representative application.
Offline analysis uses update periods 1,5,15,30 s and four phases per interval. Phases are sensitivity checks, not independent repetitions. All metrics computed after first update; compare on common support (first 30 seconds omitted). Actual timestamp of selected sample used for AoI. Report per-phase summaries and do not pool as independent runs.
Pilot acceptance: verify no major sampling gaps, matched realized means (initial tolerance 5 percentage points), adequate thermal stability, distinct empirical dynamics. If not, revise and rerun; record deviations. No minimum effect required. Formal replication and holdout design follow pilot.
