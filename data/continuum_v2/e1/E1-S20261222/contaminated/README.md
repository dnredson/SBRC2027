Runs executed while a CPU-heavy analysis process of mine (dstar_counterexamples.py, multithreaded BLAS)
ran concurrently on the controller, ~13:28-13:38:25 on 22/12/2026. Evidence: LLM wall p50 rose from
310 ms (clean LLM_sync-seed201) to 365-402 ms. Protocol deviation: these runs (and the controls that
reuse their latency traces) were repeated after the interference stopped. Kept here unaltered;
the analysis uses the repeated runs. A secondary analysis reports both.
