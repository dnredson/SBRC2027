"""EXPLORATORY characterisation of the local LLM decider on the R9700 (continuum-v2, Phase 5).

Not confirmatory: no model, prompt or threshold is tuned here for later confirmatory use, and
agreement with a cost function is NOT a binding benefit.

Per call it records wall time (controller view), time to first token (streaming), Ollama load /
prompt-eval / eval durations, token counts, validity and timeouts.  A sampler thread records, at
20 Hz, R9700 busy %, VRAM used, package power and the CPU time of the Ollama processes, so each
call can be matched to effective accelerator use.  /api/ps reports size_vram/size (full offload).

Safety: aborts before each block if another model is loaded in Ollama or the GPU is busy
(> 10 % over 3 s) - no inference concurrent with other projects.  Only models this script loaded
are unloaded (keep_alive=0) for cold-start measurements.

python3 experiments/continuum_v2/bench_local_llm.py --models qwen3.6:35b qwen2.5:1.5b-instruct-q4_1 \
    --out data/continuum_v2/llm_bench/<session>
"""
import argparse
import glob
import json
import os
import random
import sys
import threading
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from freshbind.continuum import strategies as S  # noqa: E402
from freshbind.continuum.deciders import OllamaBackend  # noqa: E402
from freshbind.continuum.snapshot import INFO_LEVELS, oracle_label, regret, render, score  # noqa: E402

R9700_DEVICE = "0x7551"


def gpu_card():
    for c in sorted(glob.glob("/sys/class/drm/card[0-9]")):
        try:
            if open(c + "/device/device").read().strip() == R9700_DEVICE:
                return c + "/device"
        except OSError:
            pass
    raise SystemExit("R9700 not found in sysfs")


def _int(path):
    try:
        return int(open(path).read().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def ollama_pids():
    out = []
    for p in glob.glob("/proc/[0-9]*"):
        try:
            cmd = open(p + "/cmdline", "rb").read().split(b"\0")[0]
        except OSError:
            continue
        if cmd.endswith(b"ollama"):
            out.append(int(p.rsplit("/", 1)[1]))
    return out


def proc_cpu_s(pids):
    tot = 0
    for pid in pids:
        try:
            f = open("/proc/%d/stat" % pid).read()
            parts = f[f.rindex(")") + 2:].split()
            tot += int(parts[11]) + int(parts[12])
        except (OSError, ValueError):
            pass
    return tot / os.sysconf("SC_CLK_TCK")


class Sampler(threading.Thread):
    def __init__(self, dev, hz=20):
        threading.Thread.__init__(self, daemon=True)
        self.dev, self.dt, self.rows, self.stop_ev = dev, 1.0 / hz, [], threading.Event()
        self.power = (glob.glob(dev + "/hwmon/*/power1_average") or [None])[0]

    def run(self):
        while not self.stop_ev.is_set():
            pids = ollama_pids()
            self.rows.append((time.perf_counter(), _int(self.dev + "/gpu_busy_percent"),
                              _int(self.dev + "/mem_info_vram_used"),
                              _int(self.power) if self.power else None, proc_cpu_s(pids)))
            time.sleep(self.dt)

    def window(self, t0, t1):
        sel = [r for r in self.rows if t0 <= r[0] <= t1]
        if not sel:
            return {}
        busy = [r[1] for r in sel if r[1] is not None]
        vram = [r[2] for r in sel if r[2] is not None]
        pw = [r[3] for r in sel if r[3] is not None]
        before = [r for r in self.rows if r[0] < t0]
        cpu0 = before[-1][4] if before else sel[0][4]
        return dict(samples=len(sel), gpu_busy_mean=sum(busy) / len(busy) if busy else None,
                    gpu_busy_max=max(busy) if busy else None, vram_used_mib_max=max(vram) / 2 ** 20 if vram else None,
                    power_w_mean=sum(pw) / len(pw) / 1e6 if pw else None,
                    ollama_cpu_s=sel[-1][4] - cpu0, cpu_window_s=sel[-1][0] - (before[-1][0] if before else sel[0][0]))


def api(url, path, body=None, timeout=10):
    req = urllib.request.Request(url + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def gate(url, dev, own):
    """Refuse to run if a foreign model is loaded or the GPU is busy."""
    loaded = [m["name"] for m in api(url, "/api/ps").get("models", [])]
    foreign = [m for m in loaded if m not in own]
    if foreign:
        raise SystemExit("ABORT: other model(s) loaded in Ollama: %s" % foreign)
    if not loaded:
        # re-sample up to 10 windows of 3 s: transients right after our own unload are tolerated,
        # sustained use by someone else aborts
        for _ in range(10):
            busy = []
            for _ in range(30):
                busy.append(_int(dev + "/gpu_busy_percent") or 0)
                time.sleep(0.1)
            if sum(busy) / len(busy) <= 10:
                break
        else:
            raise SystemExit("ABORT: GPU busy (%.0f %%) with no FreshBind model loaded" % (sum(busy) / len(busy)))
    return loaded


def ps_entry(url, model):
    for m in api(url, "/api/ps").get("models", []):
        if m["name"] == model:
            return dict(size=m.get("size"), size_vram=m.get("size_vram"), context_length=m.get("context_length"))
    return None


def wait_unloaded(url, model, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if ps_entry(url, model) is None:
            return True
        time.sleep(0.5)
    return False


def run_call(backend, sampler, prompt, meta, log):
    t0 = time.perf_counter()
    res = backend.decide(prompt)
    t1 = time.perf_counter()
    rec = dict(meta, **res)
    rec["window"] = sampler.window(t0, t1)
    rec["t_rel_s"] = t0
    log.write(json.dumps(rec, sort_keys=True) + "\n")
    log.flush()
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", required=True)
    ap.add_argument("--snapshots", default="data/continuum_v2/snapshots/bench.json")
    ap.add_argument("--n", type=int, default=120)
    ap.add_argument("--cold", type=int, default=3)
    ap.add_argument("--think-n", type=int, default=20, help="reasoning-mode subset (0 = skip)")
    ap.add_argument("--concurrency", nargs="*", type=int, default=[2, 4])
    ap.add_argument("--conc-n", type=int, default=24)
    ap.add_argument("--timeout", type=float, default=10.0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    url = (os.environ.get("FRESHBIND_OLLAMA_URL") or json.load(open("configs/testbed/inventory.json"))["ollama_url"]).rstrip("/")
    dev = gpu_card()
    data = json.load(open(a.snapshots))
    snaps = data["snapshots"][:a.n]
    os.makedirs(a.out, exist_ok=True)
    log = open(os.path.join(a.out, "calls.jsonl"), "a")
    sampler = Sampler(dev)
    sampler.start()
    session = dict(started=time.time(), ollama_version=api(url, "/api/version")["version"], snapshots=a.snapshots,
                   snapshot_set_seed=data["seed"], n=len(snaps), models={}, exploratory=True)
    tags = {m["name"]: m for m in api(url, "/api/tags")["models"]}
    rnd = random.Random("bench-order")
    for model in a.models:
        if model not in tags:
            print("skip %s: not installed" % model, flush=True)
            continue
        session["models"][model] = dict(digest=tags[model]["digest"], details=tags[model].get("details"),
                                        size=tags[model]["size"])
        be = OllamaBackend(model, url=url, timeout_s=a.timeout)
        gate(url, dev, [model])
        # ---- cold starts: unload (only this model), then one decision
        for k in range(a.cold):
            gate(url, dev, [model])
            be.unload()
            wait_unloaded(url, model)
            time.sleep(2)
            s = snaps[k]
            rec = run_call(OllamaBackend(model, url=url, timeout_s=180), sampler, render(s, "conventional"),
                           dict(model=model, phase="cold", rep=k, snap=s["id"], info="conventional"), log)
            rec_ps = ps_entry(url, model)
            session["models"][model].setdefault("ps_after_cold", []).append(rec_ps)
            print("%s cold %d: wall %.0f ms load %.0f ms vram=%s" % (model, k, rec.get("wall_ms") or -1,
                                                                    rec.get("load_ms") or -1, rec_ps), flush=True)
        # ---- warm: every (snapshot, info level), randomised order
        for _ in range(3):   # discarded warm-up calls
            be.decide(render(snaps[-1], "conventional"))
        jobs = [(s, info) for s in snaps for info in INFO_LEVELS]
        rnd.shuffle(jobs)
        gate(url, dev, [model])
        for i, (s, info) in enumerate(jobs):
            hints = S.uncertainty_hints(s) if info == "uncertainty" else None
            run_call(be, sampler, render(s, info, hints), dict(model=model, phase="warm", snap=s["id"], info=info), log)
            if i % 60 == 59:
                gate(url, dev, [model])
                print("%s warm %d/%d" % (model, i + 1, len(jobs)), flush=True)
        # ---- reasoning mode subset (cost of 'thinking')
        if a.think_n:
            bt = OllamaBackend(model, url=url, timeout_s=120, think=True, num_predict=2048)
            for s in snaps[:a.think_n]:
                run_call(bt, sampler, render(s, "temporal"), dict(model=model, phase="think", snap=s["id"], info="temporal"),
                         log)
            print("%s think done" % model, flush=True)
        # ---- concurrency: c simultaneous decisions (queueing in the decider)
        for c in a.concurrency:
            gate(url, dev, [model])
            subset = snaps[:a.conc_n]
            t_start = time.perf_counter()
            for j in range(0, len(subset), c):
                batch = subset[j:j + c]
                th = [threading.Thread(target=run_call, args=(be, sampler, render(s, "temporal"),
                                                              dict(model=model, phase="conc%d" % c, snap=s["id"],
                                                                   info="temporal"), log)) for s in batch]
                for t in th:
                    t.start()
                for t in th:
                    t.join()
            session["models"][model]["conc%d_wall_s" % c] = time.perf_counter() - t_start
            print("%s concurrency %d done" % (model, c), flush=True)
        session["models"][model]["ps_end"] = ps_entry(url, model)
        be.unload()
        wait_unloaded(url, model)
    sampler.stop_ev.set()
    session["finished"] = time.time()
    with open(os.path.join(a.out, "session.json"), "w") as f:
        json.dump(session, f, indent=1, sort_keys=True)
    log.close()


if __name__ == "__main__":
    main()
