"""E2 orchestration (protocol reports/CONTINUUM_V2_E2_PROTOCOL.md).

  develop   dev seeds 1000-1004 only: per cell, best immediate rule (7 heuristics + 3 constant sites),
            best constant site, AR(1) rho per site; pilot SD of the key contrasts -> seeds per cell.
            Writes configs/continuum_v2/e2_dev.json (frozen before evaluation).
  run       evaluation seeds 2000.. (n per cell from the dev file); compact per-run summaries
            (30-s block sums) in data/continuum_v2/e2/<session>/<cell>/seed<k>.json
Single-threaded BLAS is irrelevant here (pure Python); parallel workers are niced.
"""
import argparse
import hashlib
import json
import math
import multiprocessing as mp
import os
import statistics
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
import experiments.continuum_v2.e2_sim as E  # noqa: E402

DEV_SEEDS = (1000, 1001, 1002, 1003, 1004)
EVAL_SEED0 = 2000
DEV_PATH = os.path.join(ROOT, "configs/continuum_v2/e2_dev.json")
BLOCK = 30.0
OL_RULES = ("LV", "EWMA", "BEST", "CONST", "PQ", "PQ0", "PC", "STALE")
CL_RULES = ("LV", "EWMA", "BEST", "PQ", "PQ0", "PC", "STALE")
AU_DECIDERS = ("EWMA", "PC", "STALE")
AU_INVAL = ("ttl", "ctx", "unc")
AU_LAT = (0.05, 0.35)
TARGET_HALF_WIDTH_MS, N_MIN, N_MAX = 2.0, 8, 60


def mean(x):
    x = list(x)
    return sum(x) / len(x) if x else None


def blocks(recs, key):
    out = {}
    for r in recs:
        v = key(r)
        if v is None:
            continue
        b = int((r["t_req"] - E.WARMUP_S) // BLOCK)
        s, n = out.get(b, (0.0, 0))
        out[b] = (s + v, n + 1)
    return {str(k): v for k, v in sorted(out.items())}


def summarize(recs, calls=None):
    out = dict(n=len(recs), J=mean(r["J"] for r in recs), miss=mean(r["miss"] for r in recs),
               p95=sorted(r["e2e"] for r in recs)[int(0.95 * (len(recs) - 1))],
               valid=mean(r["site"] == r["oracle_site"] for r in recs),
               blocks=blocks(recs, lambda r: r["J"]),
               src={k: sum(r["src"] == k for r in recs) / len(recs) for k in sorted({r["src"] for r in recs})})
    ages = [r["age"] for r in recs if r.get("age") is not None]
    if ages:
        out["age_mean"] = mean(ages)
    if calls is not None:
        win = [c for c in calls if E.WARMUP_S <= c["t_ctx"] < E.WARMUP_S + E.DURATION_S]
        out.update(refresh_per_s=len(win) / E.DURATION_S, refresh_per_request=len(win) / max(1, len(recs)))
    return out


def summarize_open(recs, keys):
    out = {}
    for k in keys:
        out[k] = dict(J=mean(r["open"][k] for r in recs if r["open"][k] is not None),
                      valid=mean(abs(r["open"][k] - r["oracle_J"]) < 1e-9 for r in recs if r["open"][k] is not None),
                      blocks=blocks(recs, lambda r, k=k: r["open"][k]))
    return out


# ------------------------------------------------------------------ development
def develop_cell(cell):
    cid = E.cell_id(cell)
    cands = list(E.HEURS) + ["const:%s" % n for n in E.SITES]
    scores = {c: [] for c in cands}
    rhos = {n: [] for n in E.SITES}
    for s in DEV_SEEDS:
        w = E.World(s, cell)
        for c in cands:
            r = E.Sim(w, "CL", "BEST", best=c).run()
            scores[c].append(mean(x["J"] for x in r))
    best = min(cands, key=lambda c: mean(scores[c]))
    const = min((c for c in cands if c.startswith("const:")), key=lambda c: mean(scores[c]))
    for s in DEV_SEEDS:
        rr = E.ar1_rho(E.World(s, cell), best)
        for n in E.SITES:
            rhos[n].append(rr[n])
    rho = {n: mean(v) for n, v in rhos.items()}
    # pilot: seed-level SD of the key contrasts (PC at 0.5 s vs best immediate), OL and CL
    k_ol, k_cl = [], []
    for s in DEV_SEEDS:
        w = E.World(s, cell)
        rr = E.Sim(w, "OL", "BEST", best=best, const=const[6:], rho=rho,
                   open_rules=[("BEST", 0.0), ("PC", 0.5)]).run()
        k_ol.append(mean(x["open"]["PC@0.5"] for x in rr) - mean(x["open"]["BEST@0"] for x in rr))
        a = mean(x["J"] for x in E.Sim(w, "CL", "PC", age=0.5, best=best, const=const[6:], rho=rho).run())
        b = mean(x["J"] for x in E.Sim(w, "CL", "BEST", best=best, const=const[6:], rho=rho).run())
        k_cl.append(a - b)
    sd = max(statistics.stdev(k_ol), statistics.stdev(k_cl))
    n = int(min(N_MAX, max(N_MIN, math.ceil((1.96 * sd / TARGET_HALF_WIDTH_MS) ** 2))))
    return cid, dict(cell=cell, best=best, const=const[6:], rho=rho, dev_mean_J={c: mean(v) for c, v in scores.items()},
                     pilot=dict(sd_ol=statistics.stdev(k_ol), sd_cl=statistics.stdev(k_cl), k_ol=k_ol, k_cl=k_cl),
                     n_seeds=n)


def develop(procs):
    os.nice(10)
    with mp.Pool(procs) as pool:
        res = dict(pool.map(develop_cell, E.cells()))
    out = dict(dev_seeds=DEV_SEEDS, target_half_width_ms=TARGET_HALF_WIDTH_MS, n_bounds=(N_MIN, N_MAX), cells=res,
               code_sha=hashlib.sha256(open(E.__file__, "rb").read()).hexdigest(), created=time.time())
    with open(DEV_PATH, "w") as f:
        json.dump(out, f, indent=1, sort_keys=True)
    for cid, v in res.items():
        print("%-32s best=%-10s const=%-5s n=%2d sd_ol=%.2f sd_cl=%.2f" % (
            cid, v["best"], v["const"], v["n_seeds"], v["pilot"]["sd_ol"], v["pilot"]["sd_cl"]))


# ------------------------------------------------------------------ evaluation
def run_seed(args):
    session, cid, d, seed = args
    path = os.path.join(ROOT, "data/continuum_v2/e2", session, cid, "seed%d.json" % seed)
    if os.path.exists(path):
        return path
    cell, best, const, rho = d["cell"], d["best"], d["const"], d["rho"]
    w = E.World(seed, cell)
    kw = dict(best=best, const=const, rho=rho)
    out = dict(cell=cid, seed=seed, OL=None, CL={}, AU={}, FS={})
    open_rules = [(r, a) for r in OL_RULES for a in E.AGES if not (r == "CONST" and a > 0)]
    open_rules += [("BAYES", a) for a in E.BAYES_AGES] + [("O_INST", 0.0)]
    rr = E.Sim(w, "OL", "BEST", open_rules=open_rules, **kw).run()
    out["OL"] = dict(ref=summarize(rr), rules=summarize_open(rr, ["%s@%g" % k for k in open_rules]))
    for r in CL_RULES:
        for a in E.AGES:
            out["CL"]["%s@%g" % (r, a)] = summarize(E.Sim(w, "CL", r, age=a, **kw).run())
    out["CL"]["CONST@0"] = summarize(E.Sim(w, "CL", "CONST", **kw).run())
    out["CL"]["O_INST@0"] = summarize(E.Sim(w, "CL", "O_INST", **kw).run())
    for lat in AU_LAT:
        for inv in AU_INVAL:
            sched = None
            for dec in AU_DECIDERS:
                sim = E.Sim(w, "AU", dec, latency=lat, inval=inv, **kw)
                recs = sim.run()
                out["AU"]["%s-%s-L%g" % (dec, inv, lat)] = summarize(recs, sim.calls)
                if dec == "EWMA":
                    sched = dict(calls=sim.calls, use={r["rid"]: (("cache", r["t_avail"]) if r["src"] == "cache"
                                                                   else ("fallback", None)) for r in recs})
            if inv != "ttl":           # ttl schedules are time-driven and already identical across deciders
                for dec in ("PC", "STALE"):
                    sim = E.Sim(w, "AU", dec, latency=lat, inval=inv, imposed=sched, **kw)
                    out["FS"]["%s-%s-L%g" % (dec, inv, lat)] = summarize(sim.run())
                out["FS"]["EWMA-%s-L%g" % (inv, lat)] = out["AU"]["EWMA-%s-L%g" % (inv, lat)]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(out, f, sort_keys=True)
    return path


def run(session, procs, only=None):
    with open(DEV_PATH) as f:
        dev = json.load(f)
    assert dev["code_sha"] == hashlib.sha256(open(E.__file__, "rb").read()).hexdigest(), "simulator changed after dev"
    jobs = []
    for cid, d in sorted(dev["cells"].items()):
        if only and cid not in only:
            continue
        for k in range(d["n_seeds"]):
            jobs.append((session, cid, d, EVAL_SEED0 + k))
    os.nice(10)
    t0 = time.time()
    with mp.Pool(procs) as pool:
        for k, p in enumerate(pool.imap_unordered(run_seed, jobs), 1):
            if k % 20 == 0 or k == len(jobs):
                print("%d/%d  %.0f s" % (k, len(jobs), time.time() - t0), flush=True)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("develop")
    d.add_argument("--procs", type=int, default=6)
    r = sub.add_parser("run")
    r.add_argument("--session", required=True)
    r.add_argument("--procs", type=int, default=6)
    r.add_argument("--only", default="")
    a = ap.parse_args()
    if a.cmd == "develop":
        develop(a.procs)
    else:
        run(a.session, a.procs, a.only.split(",") if a.only else None)


if __name__ == "__main__":
    main()
