"""Continuum v2 (22/12/2026): physical architecture, guards, causal snapshots and decider adapters.

Separates four concerns that the historical testbed mixed:
  service    where agri_ts executes (mist Pi 4, fog Jetson Nano, future cloud VM)
  decision   where the binding intelligence runs (controller CPU, local LLM on the R9700, remote API)
  monitoring telemetry agents and the controller-side store
  transport  the measured network path (no programmed delay, loss or shaping in the physical arm)
Standard library only.  Modules that may run on edge devices stay compatible with Python 3.6.
"""
