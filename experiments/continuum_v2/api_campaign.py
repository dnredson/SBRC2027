"""Anthropic API characterisation campaign -- PREPARED, NOT RUN (exploratory, not confirmatory).

Mirrors the local R9700 benchmark (bench_local_llm.py): the SAME 120 synthetic snapshots
(data/continuum_v2/snapshots/bench.json, seed 1, sha verified against MANIFEST.json), the SAME
snapshot.render() text at the three information levels, the SAME output schema ({"site": A|B|C}), and
log records that analyze_bench.py reads unchanged.  Nothing from the testbed is sent: prompts are
synthetic.  The remote-side cloud RTT in the snapshots is hypothetical, as in the local benchmark.

Cells (see CELLS): cold connections, warm keep-alive at the three information levels, free-text output
(no schema), adaptive thinking, 4-way concurrency, repeated warm sessions at other times of day, and an
optional Sonnet comparison.  The latency measured is controller -> provider wall time (TCP/TLS set-up
separated by `new_connection`), the quantity that the decision delay d in the d* analysis stands for.

Commands
  plan        offline: build jobs, verify snapshots, estimate cost (upper bound and expected); write the
              DRAFT plan configs/continuum_v2/api_campaign.draft.json (status "draft").
  open-ledger create the persistent ledger campaign with the plan's limits (needs status "approved").
  run         execute cells of one session.  Needs: plan status "approved", --confirm,
              FRESHBIND_ALLOW_PAID_API=1, an opened ledger campaign.  Resumable: committed keys are skipped.
              No automatic retries.  Stops at the first BudgetStop (budget, call cap) of the ledger.
  status      ledger status of the campaign (spent, outstanding, calls, states, stop reason).  Offline.
  stop        stop the campaign in the ledger now (every process sees it at its next reservation).
  run --mock  the whole pipeline with a local fake transport: no key, no network, no approval; ledger
              and outputs in the directories given (use the scratchpad).
"""
import argparse
import hashlib
import json
import math
import os
import random
import sys
import threading
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from freshbind.continuum import deciders, snapshot as S, strategies as ST  # noqa: E402
from freshbind.continuum.ledger import AlreadyDone, BudgetStop, Ledger  # noqa: E402

PLAN = os.path.join(ROOT, "configs", "continuum_v2", "api_campaign.draft.json")
SNAPS = "data/continuum_v2/snapshots/bench.json"
QWEN_SESSION = "data/continuum_v2/llm_bench/S20261222a/calls.jsonl"
CAMPAIGN = "api-char-v1"
HOST = "api.anthropic.com"
TOKENIZER_MARGIN = 1.30          # Claude 4.7+ tokenizer vs. Qwen counts: documented ~30 % more tokens
EXPECTED_THINK_OUT = 400          # assumption for the expected (not bound) cost of thinking cells
# USD per MTok, standard API, prompts < 100k tokens, checked 22/12/2026 on the official pricing page.
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-6": (2.00, 10.00)}

API_VERSION = "2026-10-21"        # current API version; no sampling parameters are sent (removed in it)
BUDGET_CAP_USD = 0.50             # researcher's cap for the whole campaign INCLUDING the integration probe
PROBE_CALLS = 1
HAIKU = dict(model="claude-haiku-5-5", thinking="disabled", effort="low", structured=True, max_out=32)
CELLS = [
    dict(HAIKU, cell="H-cold", phase="cold", infos=["conventional"], n=10, conn="new", pace_s=20.0,
         note="new TCP+TLS connection per call; the first call also pays schema-grammar compilation"),
    dict(HAIKU, cell="H-warm", phase="warm", infos=list(S.INFO_LEVELS), n=120, conn="keepalive", pace_s=1.0,
         note="main cell: 120 snapshots x 3 levels, randomised order, one connection"),
    dict(HAIKU, cell="H-free", phase="warm_free", infos=["temporal"], n=120, conn="keepalive", pace_s=1.0,
         structured=False, note="no output schema: validity of free-text JSON (Aira's probe configuration)"),
    dict(HAIKU, cell="H-conc4", phase="conc4", infos=["temporal"], n=40, conn="keepalive", pace_s=1.0,
         concurrency=4, note="4 simultaneous calls on 4 connections (local benchmark: limited batching)"),
    dict(HAIKU, cell="H-think", phase="think", infos=["temporal"], n=30, conn="keepalive", pace_s=1.0,
         thinking="adaptive", max_out=1024, note="adaptive thinking at low effort (local: think on)"),
    dict(HAIKU, cell="H-slot", phase="warm_slot", infos=["temporal"], n=60, conn="keepalive", pace_s=1.0,
         sessions=["S2", "S3"], note="repeat in sessions >= 4 h apart: time-of-day variability of d"),
    dict(cell="S-warm", phase="warm", model="claude-sonnet-5-6", thinking="omit", effort="low", structured=True,
         max_out=1024, infos=["temporal"], n=60, conn="keepalive", pace_s=1.0, optional=True,
         note="optional: larger model; Sonnet 5.6 rejects thinking=disabled, so room for thinking is left"),
]


def load_snapshots():
    path = os.path.join(ROOT, SNAPS)
    with open(os.path.join(ROOT, "data/continuum_v2/snapshots/MANIFEST.json")) as f:
        want = json.load(f)["bench"]["sha256"]
    with open(path) as f:
        data = json.load(f)
    if S.digest(data) != want:                  # canonical-JSON digest, as written by make_snapshots.py
        raise SystemExit("bench.json does not match MANIFEST.json")
    return data, want


def prompt_for(snap, info):
    return S.render(snap, info, ST.uncertainty_hints(snap) if info == "uncertainty" else None)


def jobs_for(cell, snaps, session):
    """Deterministic job list (order randomised per session and cell, seeded)."""
    jobs = [dict(snap=s["id"], info=info, rep=0) for s in snaps[:cell["n"]] for info in cell["infos"]]
    if cell["phase"] != "cold":
        random.Random("api-order/%s/%s" % (session, cell["cell"])).shuffle(jobs)
    for j in jobs:
        j["key"] = "%s/%s/%s/%s/%d" % (session, cell["cell"], j["snap"], j["info"], j["rep"])
    return jobs


def backend_for(cell, transport=None, ledger=None, campaign=None, allow_paid=False):
    pin, pout = PRICES[cell["model"]]
    return deciders.AnthropicBackend(
        cell["model"], key_env="FRESHBIND_ANTHROPIC_API_KEY", thinking=cell["thinking"], effort=cell["effort"],
        api_version=API_VERSION,
        structured=cell["structured"], max_output_tokens=cell["max_out"], price_in_per_mtok=pin,
        price_out_per_mtok=pout, timeout_s=30.0, allow_paid=allow_paid,
        transport=transport, ledger=ledger, campaign=campaign)


def qwen_tokens():
    out = {}
    path = os.path.join(ROOT, QWEN_SESSION)
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                c = json.loads(line)
                if c.get("prompt_tokens") and c.get("phase") == "warm":
                    out[(c["snap"], c["info"])] = c["prompt_tokens"]
    return out


def sessions_of(cell):
    return cell.get("sessions") or ["S1"]


def build_plan():
    data, digest = load_snapshots()
    snaps = data["snapshots"]
    by_id = {s["id"]: s for s in snaps}
    qt = qwen_tokens()
    per_info = {}
    for (sid, info), n in qt.items():
        per_info.setdefault(info, []).append(n)
    cells, total_bound, total_exp, total_calls = [], 0.0, 0.0, 0
    for cell in CELLS:
        be = backend_for(cell)
        pin, pout = PRICES[cell["model"]]
        bound = exp = 0.0
        n = 0
        for sess in sessions_of(cell):
            for j in jobs_for(cell, snaps, sess):
                p = prompt_for(by_id[j["snap"]], j["info"])
                bound += be.estimate(p)
                tin = qt.get((j["snap"], j["info"])) or sum(per_info.get(j["info"], [400])) / max(
                    1, len(per_info.get(j["info"], [1])))
                tout = EXPECTED_THINK_OUT if cell["max_out"] > 64 else 8
                exp += (tin * TOKENIZER_MARGIN * pin + tout * pout) / 1e6
                n += 1
        row = {k: v for k, v in cell.items()}
        row.update(calls=n, sessions=sessions_of(cell), bound_usd=round(bound, 4), expected_usd=round(exp, 4))
        cells.append(row)
        if not cell.get("optional"):
            total_bound += bound
            total_exp += exp
            total_calls += n
    opt = [c for c in cells if c.get("optional")]
    budget = BUDGET_CAP_USD                                       # set by the researcher (22/12/2026)
    assert total_bound <= budget
    return dict(
        name=CAMPAIGN, status="draft", exploratory=True, confirmatory=False,
        created="2026-12-22", snapshots=SNAPS, snapshots_sha256=digest, snapshot_seed=data["seed"],
        prompt_levels=list(S.INFO_LEVELS), schema=deciders.SCHEMA, endpoint="https://%s/v1/messages" % HOST,
        anthropic_version=API_VERSION, prices_usd_per_mtok=PRICES,
        prices_checked="2026-12-22 https://platform.claude.com/docs/en/about-claude/pricing",
        cells=cells,
        totals=dict(calls_required=total_calls, bound_usd_required=round(total_bound, 4),
                    expected_usd_required=round(total_exp, 4),
                    calls_optional=sum(c["calls"] for c in opt),
                    bound_usd_optional=round(sum(c["bound_usd"] for c in opt), 4)),
        ledger=dict(campaign=CAMPAIGN, budget_usd=budget, max_calls=total_calls + PROBE_CALLS, max_calls_per_min=60,
                    probe_calls=PROBE_CALLS, no_auto_recharge=True,
                    note="optional cells need ledger.resume() with a higher, separately approved limit"),
        estimate_method=("bound: UTF-8 bytes + 512 input tokens and the full max_tokens output per call "
                         "(RemoteBackend.estimate, what the ledger reserves); expected: Qwen token counts "
                         "x %.2f, 8 output tokens (%d for thinking cells)" % (TOKENIZER_MARGIN, EXPECTED_THINK_OUT)),
        approval=dict(required=["researcher approval of this plan (status -> approved)",
                                "Console workspace spend limit set at or below the ledger budget",
                                "one probe (claude_access probe --live) answered mode=live, reason=ok"],
                      approved_by=None, approved_at=None),
        schedule=dict(
            note="proposed 22/12/2026; times in America/Sao_Paulo (UTC-3); S1/S2/S3 on distinct days, >= 4 h apart",
            S1=dict(when="first business day after the gates pass, 20:00-21:00 BRT (23:00 UTC: US afternoon)",
                    cells=["H-cold", "H-warm", "H-free", "H-conc4", "H-think", "H-slot"]),
            S2=dict(when="next business day, 11:00-12:00 BRT (14:00 UTC: US-East morning + EU afternoon, likely peak)",
                    cells=["H-slot"]),
            S3=dict(when="following day, 03:00-04:00 BRT (06:00 UTC: US night, likely off-peak)", cells=["H-slot"]),
            avoid="24-26/12 and 31/12-01/01 (holiday traffic is atypical); if unavoidable, record it as a covariate",
            analysis="H-slot latency by session: median and p95 with bootstrap CI; Kruskal-Wallis across S1-S3 "
                     "is descriptive only (3 slots, 1 day each: no claim about daily periodicity)"),
        analysis_plan="reports/CONTINUUM_V2_API_CHARACTERIZATION.md (sections 'Análise' and 'Pré-registro')",
        free_preflight=("optional and also gated: /v1/messages/count_tokens (free, rate-limited) on every prompt "
                        "to replace the bound by exact input counts; it still sends the synthetic prompts out"))


# ---------------------------------------------------------------------------------------------- execution
class MockTransport(object):
    """Local stand-in for PersistentHTTPS: answers with the last_value label, fake usage and latency."""
    is_mock = True

    def __init__(self, by_prompt, fail_every=0, latency_s=0.0):
        self.by_prompt, self.fail_every, self.latency, self.n = by_prompt, fail_every, latency_s, 0
        self.last_new_connection, self.connections = None, 0

    def __call__(self, url, body, headers, timeout, stream=False):
        self.n += 1
        self.last_new_connection = self.connections == 0
        self.connections = max(1, self.connections)
        if self.latency:
            time.sleep(self.latency)
        if self.fail_every and self.n % self.fail_every == 0:
            raise TimeoutError("mock timeout")
        prompt = body["messages"][0]["content"]
        label = self.by_prompt(prompt)
        text = json.dumps({"site": label}) if "output_config" in body else 'Site: {"site": "%s"}' % label
        return [], None, dict(content=[dict(type="text", text=text)], stop_reason="end_turn",
                              usage=dict(input_tokens=len(prompt) // 3, output_tokens=7)), 0.01

    def close(self):
        pass


def _record(cell, job, res, session, t0, conn_index):
    rec = dict(res, model=cell["model"], phase=cell["phase"], info=job["info"], snap=job["snap"], rep=job["rep"],
               cell=cell["cell"], session=session, key=job["key"], window={}, t_rel_s=t0, conn_index=conn_index,
               provider="anthropic")
    rec.setdefault("ttft_ms", None)
    return rec


def run(plan, session, cells, out, ledger, mock=False, mock_fail_every=0, log=print):
    data, _ = load_snapshots()
    by_id = {s["id"]: s for s in data["snapshots"]}
    label_of = {}
    os.makedirs(out, exist_ok=True)
    calls_path = os.path.join(out, "calls.jsonl")
    lock = threading.Lock()
    fh = open(calls_path, "a")
    sess_meta = dict(started=time.time(), provider="anthropic", ollama_version=None, snapshots=SNAPS,
                     snapshot_set_seed=data["seed"], plan_status=plan["status"], plan_sha256=hashlib.sha256(
                         json.dumps(plan, sort_keys=True).encode()).hexdigest(), mock=mock, exploratory=True,
                     session=session, models={}, stop=None, skipped_done=0)

    def write(rec):
        with lock:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
            fh.flush()

    def transport_factory():
        if mock:
            return MockTransport(lambda p: label_of[p], fail_every=mock_fail_every)
        return deciders.PersistentHTTPS(HOST)

    try:
        for cell in [c for c in plan["cells"] if c["cell"] in cells]:
            if session not in cell["sessions"]:
                continue
            jobs = [j for j in jobs_for(cell, data["snapshots"], session)
                    if not ledger.done(plan["ledger"]["campaign"], j["key"])]
            sess_meta["skipped_done"] += cell["calls"] // len(cell["sessions"]) - len(jobs)
            for j in jobs:
                p = prompt_for(by_id[j["snap"]], j["info"])
                label_of[p] = ST.last_value(by_id[j["snap"]])[0]
                j["prompt"] = p
            conc = cell.get("concurrency", 1)
            transports = [transport_factory() for _ in range(conc)]
            bes = [backend_for(cell, t, ledger, plan["ledger"]["campaign"], allow_paid=not mock) for t in transports]
            sess_meta["models"].setdefault(cell["model"], {})[cell["cell"]] = bes[0].describe()
            log("%s %s: %d calls" % (session, cell["cell"], len(jobs)))
            for start in range(0, len(jobs), conc):
                group = jobs[start:start + conc]
                if cell["conn"] == "new":            # cold: a fresh connection for every call
                    for t in transports:
                        t.close()
                    transports[:] = [transport_factory() for _ in transports]
                    for b, t in zip(bes, transports):
                        b.transport = t
                errs = []

                def one(k, job):
                    t0 = time.perf_counter()
                    try:
                        res = bes[k].decide(job["prompt"], request_key=job["key"])
                    except AlreadyDone:
                        return
                    except BudgetStop as exc:
                        errs.append(str(exc))
                        return
                    write(_record(cell, job, res, session, t0, k))
                if conc == 1:
                    one(0, group[0])
                else:
                    th = [threading.Thread(target=one, args=(k, job)) for k, job in enumerate(group)]
                    for t in th:
                        t.start()
                    for t in th:
                        t.join()
                if errs:
                    raise BudgetStop(errs[0])
                if cell["pace_s"] and not mock:
                    time.sleep(cell["pace_s"])
            for t in transports:
                t.close()
    except BudgetStop as exc:
        sess_meta["stop"] = str(exc)
        log("STOP: %s" % exc)
    finally:
        fh.close()
        sess_meta["finished"] = time.time()
        sess_meta["ledger"] = ledger.status(plan["ledger"]["campaign"])
        with open(os.path.join(out, "session.json"), "w") as f:
            json.dump(sess_meta, f, indent=1, sort_keys=True)
    return sess_meta


def probe(plan, a):
    """One real call (authorised 22/12/2026): Haiku 5.5, bench snapshot s0000 at the temporal level, the
    H-warm request shape, current API version, through the persistent ledger (counts toward the cap)."""
    if os.environ.get("FRESHBIND_ALLOW_PAID_API") != "1":
        raise SystemExit("BLOCKED: FRESHBIND_ALLOW_PAID_API=1 not set in this process")
    L = plan["ledger"]
    led = Ledger(a.ledger) if a.ledger else Ledger()
    led.open(L["campaign"], L["budget_usd"], L["max_calls"], L["max_calls_per_min"], meta=dict(plan=PLAN))
    led.recover(L["campaign"])
    data, _ = load_snapshots()
    snap = data["snapshots"][0]
    prompt = prompt_for(snap, "temporal")
    cell = dict(CELLS[1])
    t = deciders.PersistentHTTPS(HOST)
    be = backend_for(cell, t, led, L["campaign"], allow_paid=True)
    t0 = time.perf_counter()
    res = be.decide(prompt, request_key="probe/integration-1")
    total_ms = (time.perf_counter() - t0) * 1e3
    t.close()
    rec = dict(res, model=cell["model"], phase="probe", info="temporal", snap=snap["id"], rep=0, cell="probe",
               session="probe", key="probe/integration-1", window={}, provider="anthropic", total_call_ms=total_ms,
               expected_label_lv=ST.last_value(snap)[0], oracle_label=S.oracle_label(snap),
               prompt_chars=len(prompt), api_version=API_VERSION)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "calls.jsonl"), "a") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")
    st = led.status(L["campaign"])
    with open(os.path.join(a.out, "session.json"), "w") as f:
        json.dump(dict(provider="anthropic", ollama_version=None, snapshots=SNAPS, models={cell["model"]: be.describe()},
                       session="probe", exploratory=True, mock=False, ledger=st, finished=time.time()), f, indent=1,
                  sort_keys=True)
    print(json.dumps(dict(result=rec, ledger=st), indent=1, sort_keys=True))
    return 0 if res.get("label") and res.get("cost_usd") is not None else 4


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("plan")
    ol = sub.add_parser("open-ledger")
    ol.add_argument("--ledger", default=None)
    pr = sub.add_parser("probe", help="ONE authorised integration call through the persistent ledger")
    pr.add_argument("--live", action="store_true", required=True)
    pr.add_argument("--ledger", default=None)
    pr.add_argument("--out", default=os.path.join(ROOT, "data/continuum_v2/api_char/probe"))
    for name in ("status", "stop"):
        sp = sub.add_parser(name)
        sp.add_argument("--ledger", default=None)
        sp.add_argument("--campaign", default=CAMPAIGN)
    r = sub.add_parser("run")
    r.add_argument("--session", required=True)
    r.add_argument("--cells", default="H-cold,H-warm,H-free,H-conc4,H-think")
    r.add_argument("--out", required=True)
    r.add_argument("--ledger", default=None)
    r.add_argument("--mock", action="store_true")
    r.add_argument("--confirm", action="store_true")
    a = ap.parse_args()
    if a.cmd == "plan":
        plan = build_plan()
        if os.path.exists(PLAN):
            with open(PLAN) as f:
                old = json.load(f)
            if old.get("status") != "draft":
                raise SystemExit("refusing to overwrite a non-draft plan")
        with open(PLAN, "w") as f:
            json.dump(plan, f, indent=1, sort_keys=True)
        print(json.dumps(plan["totals"], indent=1), "\nledger:", json.dumps(plan["ledger"]))
        return 0
    if a.cmd in ("status", "stop"):
        led = Ledger(a.ledger) if a.ledger else Ledger()
        if a.cmd == "stop":
            led.stop(a.campaign, "manual")
        print(json.dumps(led.status(a.campaign), indent=1))
        return 0
    with open(PLAN) as f:
        plan = json.load(f)
    if a.cmd == "probe":
        return probe(plan, a)
    if a.cmd == "open-ledger":
        if plan["status"] != "approved":
            raise SystemExit("plan is %s: approval required" % plan["status"])
        led = Ledger(a.ledger) if a.ledger else Ledger()
        L = plan["ledger"]
        led.open(L["campaign"], L["budget_usd"], L["max_calls"], L["max_calls_per_min"], meta=dict(plan=PLAN))
        print(json.dumps(led.status(L["campaign"]), indent=1))
        return 0
    if a.cmd == "run":
        if a.mock:
            if not a.ledger:
                raise SystemExit("--mock needs an explicit scratch --ledger path")
            led = Ledger(a.ledger)
            L = plan["ledger"]
            led.open(L["campaign"], L["budget_usd"], L["max_calls"])
        else:
            if plan["status"] != "approved" or not a.confirm:
                raise SystemExit("BLOCKED: plan status %s, --confirm %s" % (plan["status"], a.confirm))
            if os.environ.get("FRESHBIND_ALLOW_PAID_API") != "1":
                raise SystemExit("BLOCKED: FRESHBIND_ALLOW_PAID_API=1 not set in this process")
            led = Ledger(a.ledger) if a.ledger else Ledger()
            led.recover(plan["ledger"]["campaign"])
        meta = run(plan, a.session, a.cells.split(","), a.out, led, mock=a.mock)
        print(json.dumps(dict(stop=meta["stop"], ledger=meta["ledger"]), indent=1))
        return 0 if meta["stop"] is None else 3
    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
