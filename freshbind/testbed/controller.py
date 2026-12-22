"""Central binding controller (runs on the desktop / Cloud node).

Channels (separate sockets):
  telemetry  UDP  --telemetry-port   messages from monitoring agents
  oracle     UDP  --oracle-port      privileged ground-truth forward (Oracle only)
  requests   TCP  --request-port     from the request generator
  dispatch   TCP  to each worker's application port

Per request it logs: t_gen (generator), t_arrival, t_decision_start,
t_decision_end (after the emulated extra decision delay), t_dispatch, worker
timestamps, t_complete, the snapshot used for the decision and the effective
telemetry age at the instant the decision is applied.
"""
import argparse
import copy
import json
import os
import socket
import socketserver
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from freshbind.testbed.common import JsonlLog, encode, mono, read_request, send_request, wall  # noqa: E402
from freshbind.testbed.policies import POLICIES, NodeView  # noqa: E402
from freshbind.testbed.refresh import MODES as REFRESH_MODES, Refresh  # noqa: E402

K_HISTORY = 3


class State(object):
    def __init__(self, nodes, ewma_alpha, refresh=None):
        self.nodes = [NodeView(n["name"], n.get("speed", 1.0), n.get("slots", 1), n.get("rtt_ms", 0.0),
                               n.get("us_per_point")) for n in nodes]
        for view, n in zip(self.nodes, nodes):
            if n.get("probe") and n.get("probe_port"):
                view.probe_addr = (n["host"], int(n["probe_port"]))
        self.refresh = refresh or Refresh("none")
        # emulated extra application-path RTT (e.g. distant Cloud), applied half before dispatch, half after
        self.wan_rtt_s = {n["name"]: float(n.get("emulated_rtt_ms", 0.0)) / 1000.0 for n in nodes}
        self.by_name = {n.name: n for n in self.nodes}
        self.addr = {n["name"]: (n["host"], int(n["port"])) for n in nodes}
        self.lock = threading.Lock()
        self.alpha = ewma_alpha

    def telemetry(self, msg, recv_ts):
        with self.lock:
            n = self.by_name.get(msg.get("node"))
            if n is None or msg["seq"] <= n.seq:  # unknown node or reordered/stale message
                return False
            cpu, sample_ts = float(msg["cpu"]), float(msg["sample_ts"])
            n.seq = msg["seq"]
            # observation store: the push value replaces the stored one only if it was measured later
            # (without probes, push sample_ts grows with seq, so this equals the previous behaviour)
            msg["stored"] = self.refresh.store(n, cpu, sample_ts, msg.get("sample_seq"), "push", recv_ts, recv_ts)
            n.history = (n.history + [cpu])[-(K_HISTORY + 1):]       # push-only histories (EWMA, v1 features)
            n.hist8 = (n.hist8 + [cpu])[-8:]                         # v1 scenario-A features
            n.hist8_t = (n.hist8_t + [sample_ts])[-8:]
            n.interval = float(msg.get("interval_s") or 0.0) or None
            n.local = msg.get("local")                               # v1 scenario-B descriptor
            n.ewma = cpu if n.ewma is None else self.alpha * cpu + (1 - self.alpha) * n.ewma
            if msg.get("q_n") is not None:                           # continuum-v2 queue telemetry
                n.queue, n.queue_ts = int(msg["q_n"]), float(msg.get("q_ts") or sample_ts)
                n.hist_queue = (n.hist_queue + [n.queue])[-8:]
                n.hist_queue_t = (n.hist_queue_t + [n.queue_ts])[-8:]
                n.qtel = {k: msg.get(k) for k in ("q_wait", "q_slots", "q_mean", "q_peak", "q_arr", "q_done",
                                                  "q_svc_ms", "q_err")}
            return True

    def truth(self, rec):
        with self.lock:
            n = self.by_name.get(rec.get("node"))
            if n is not None and (n.truth_ts is None or rec["ts"] > n.truth_ts):
                n.truth_cpu, n.truth_ts = float(rec["cpu"]), float(rec["ts"])


_LAST_PROBE_SEQ = {}


def ref_last_probe(node, reply):
    """sample_seq of the previous probe reply from this node (called under the state lock)."""
    prev = _LAST_PROBE_SEQ.get(node.name)
    _LAST_PROBE_SEQ[node.name] = reply["sample_seq"]
    return prev


def udp_loop(port, handler, stop):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("0.0.0.0", port))
    s.settimeout(0.5)
    while not stop.is_set():
        try:
            data, _ = s.recvfrom(65536)
        except socket.timeout:
            continue
        msg = json.loads(data.decode())
        if isinstance(msg, dict):
            msg["_payload_bytes"] = len(data)
            msg["_wire_bytes_ipv4_udp"] = len(data) + 28
        handler(msg, wall())


class RequestHandler(socketserver.BaseRequestHandler):
    def handle(self):
        srv = self.server
        t_arrival = wall()
        m_arrival = mono()
        req = read_request(self.request)
        if req is None:
            return
        st, policy = srv.state, srv.policy
        horizon = srv.decision_delay if srv.compensate_delay else 0.0
        if getattr(policy, "slow", False):
            # slow deciders (LLM): decide on a consistent snapshot WITHOUT holding the state lock,
            # so telemetry keeps flowing and other requests are not serialised behind the model.
            with st.lock:
                t_dec_start = wall()
                snap = [copy.copy(n) for n in st.nodes]
            chosen, detail = policy.select(snap, t_dec_start, horizon=horizon, request=req)
            with st.lock:
                node = st.by_name[chosen.name]
                snapshot_sample_ts = chosen.sample_ts
                node.inflight += 1
                t_dec_compute = wall()
        else:
            refresh_rec = None
            ref = st.refresh
            with st.lock:
                t_trigger = wall()
                idx, ask, trig = ref.on_arrival(st.nodes, t_trigger)
                targets = [(n.name, n.probe_addr) for n in st.nodes if n.probe_addr] if ask else []
            probes = ref.probe(targets, req.get("req_id")) if targets else {}
            t_probe_done = wall()
            with st.lock:
                t_dec_start = wall()
                m_dec_start = mono()
                own = {}
                for name, r in probes.items():
                    n = st.by_name[name]
                    if not r["ok"]:
                        continue
                    r["repeated"] = r["sample_seq"] is not None and r["sample_seq"] == ref_last_probe(n, r)
                    r["newer_than_store"] = n.sample_ts is None or r["sample_ts"] > n.sample_ts
                    if ref.reuse:
                        r["stored"] = ref.store(n, r["cpu"], r["sample_ts"], r["sample_seq"], "probe", r["t_recv"],
                                                t_dec_start)
                        if r["stored"]:
                            own[name] = n.obs_id
                    elif r["newer_than_store"]:
                        own[name] = None                                  # discard: overlay for this request only
                view = st.nodes
                if probes and not ref.reuse:
                    view = []
                    for n in st.nodes:
                        v = copy.copy(n)
                        if n.name in own:
                            r = probes[n.name]
                            v.last_cpu, v.sample_ts, v.sample_seq = float(r["cpu"]), float(r["sample_ts"]), r["sample_seq"]
                            v.obs_source, v.obs_id = "probe", None
                        view.append(v)
                chosen, detail = policy.select(view, t_dec_start, horizon=horizon, request=req)
                node = st.by_name[chosen.name]
                used = {}
                for v in view:
                    real = st.by_name[v.name]
                    if v.name in own:
                        src = "probe_own"
                    elif v.obs_source == "probe":
                        src = "probe_cached"
                    else:
                        src = v.obs_source
                    used[v.name] = dict(source=src, age_s=None if v.sample_ts is None else round(t_dec_start - v.sample_ts, 4),
                                        sample_seq=v.sample_seq, obs_id=v.obs_id,
                                        uses_before=real.obs_uses if v.obs_id == real.obs_id else None)
                    if v.obs_id is not None and v.obs_id == real.obs_id:
                        real.obs_uses += 1
                snapshot_sample_ts = chosen.sample_ts
                node.inflight += 1
                t_dec_compute = wall()
                m_dec_compute = mono()
            refresh_rec = dict(mode=ref.mode, asked=bool(ask), probe_wait_ms=(t_probe_done - t_trigger) * 1000.0,
                               probes=probes, used=used, **trig)
        decider = detail.pop("_decider", None) if isinstance(detail, dict) else None
        shadow = detail.pop("_shadow", None) if isinstance(detail, dict) else None
        if srv.decision_delay > 0:
            time.sleep(srv.decision_delay)
        t_dec_end = wall()
        rec = dict(req_id=req.get("req_id"), demand=req.get("demand"), deadline_ms=req.get("deadline_ms"),
                   policy=policy.name, node=node.name,
                   t_gen=req.get("t_gen"), t_arrival=t_arrival, t_decision_start=t_dec_start,
                   t_decision_computed=t_dec_compute, t_decision_end=t_dec_end,
                   extra_decision_delay_s=srv.decision_delay, delay_compensated=srv.compensate_delay,
                   age_at_decision_start_s=None if snapshot_sample_ts is None else t_dec_start - snapshot_sample_ts,
                   age_at_application_s=None if snapshot_sample_ts is None else t_dec_end - snapshot_sample_ts,
                   snapshot=detail, decider=decider,
                   shadow_node=shadow if shadow is not None else node.name)
        if not getattr(policy, "slow", False):
            rec["decision_compute_mono_ms"] = (m_dec_compute - m_dec_start) * 1000.0
        if not getattr(policy, "slow", False):
            rec["refresh"] = refresh_rec
        try:
            rec["t_dispatch"] = wall()
            m_dispatch = mono()
            wan = st.wan_rtt_s.get(node.name, 0.0)
            if wan > 0:
                time.sleep(wan / 2)
                rec["emulated_rtt_ms"] = wan * 1000
            reply = send_request(*st.addr[node.name], obj=dict(req_id=req.get("req_id"), task=req["task"],
                                                               params=req.get("params")), timeout=srv.task_timeout)
            if wan > 0:
                time.sleep(wan / 2)
            rec["t_complete"] = wall()
            m_complete = mono()
            rec["dispatch_mono_ms"] = (m_complete - m_dispatch) * 1000.0
            rec["handler_mono_ms"] = (m_complete - m_arrival) * 1000.0
            rec["ok"] = bool(reply and reply.get("ok"))
            for k in ("t_worker_recv", "t_exec_start", "t_exec_end", "t_worker_send", "inflight_at_arrival", "error",
                      "exec_mono_ms", "worker_mono_ms", "exec_cpu_ms", "queue_mono_ms", "pool_submit_mono_ms",
                      "return_mono_ms", "cpu_at_start", "cpu_at_end", "child_pid", "child_allowed",
                      "child_mono_start", "child_mono_end"):
                if reply and k in reply:
                    rec[k] = reply[k]
        except Exception as exc:
            rec.update(t_complete=wall(), ok=False, error=repr(exc))
        finally:
            with st.lock:
                node.inflight -= 1
        srv.decisions.write(rec)
        self.request.sendall(encode(dict(req_id=rec["req_id"], ok=rec["ok"], node=node.name,
                                         t_complete=rec["t_complete"])))


class Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 1024


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--nodes", required=True, help="JSON file: [{name, host, port, speed}]")
    parser.add_argument("--policy", choices=sorted(POLICIES), required=True)
    parser.add_argument("--outdir", required=True)
    parser.add_argument("--telemetry-port", type=int, default=7200)
    parser.add_argument("--oracle-port", type=int, default=7201)
    parser.add_argument("--request-port", type=int, default=7000)
    parser.add_argument("--decision-delay", type=float, default=0.0, help="extra decision delay (s)")
    parser.add_argument("--risk-lambda", type=float, default=1.0)
    parser.add_argument("--inflight-weight", "--inflight-pp", dest="inflight_weight", type=float, default=0.0,
                        help="add weight*inflight*100/slots pp to u_hat (0 = off)")
    parser.add_argument("--compensate-delay", action="store_true",
                        help="evaluate telemetry age at the expected application instant")
    parser.add_argument("--ewma-alpha", type=float, default=0.3)
    parser.add_argument("--model-dir", default="models/freshbind-v0")
    parser.add_argument("--v1-dir", default="models/freshbind-v1")
    parser.add_argument("--llm-url", default=None)
    parser.add_argument("--llm-model", default=None)
    parser.add_argument("--llm-timeout", type=float, default=None)
    parser.add_argument("--llm-info", choices=("uncertainty", "last"), default=None)
    parser.add_argument("--llm-fallback", default=None)
    parser.add_argument("--fixed-node", default=None, help="destination of policy 'fixed' (diagnostic)")
    parser.add_argument("--policy-args", default=None, help="JSON object of extra policy arguments (continuum-v2)")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--task-timeout", type=float, default=300.0)
    parser.add_argument("--duration", type=float, default=0.0)
    parser.add_argument("--refresh", choices=REFRESH_MODES, default="none", help="selective telemetry refresh mode")
    parser.add_argument("--refresh-every", type=int, default=4, help="probe calendar / token rate (arrivals)")
    parser.add_argument("--refresh-age-frac", type=float, default=0.5, help="age trigger: oldest edge age >= frac*T")
    parser.add_argument("--interval", type=float, default=5.0, help="periodic telemetry interval T (age trigger)")
    parser.add_argument("--probe-timeout-ms", type=float, default=100.0)
    args = parser.parse_args()
    with open(args.nodes) as f:
        nodes = json.load(f)
    os.makedirs(args.outdir, exist_ok=True)
    obs_log = JsonlLog(os.path.join(args.outdir, "observations.jsonl"), flush_every=100)
    refresh = Refresh(args.refresh, every=args.refresh_every, age_frac=args.refresh_age_frac,
                      interval_s=args.interval, timeout_ms=args.probe_timeout_ms, obs_log=obs_log)
    state = State(nodes, args.ewma_alpha, refresh)
    extra = dict(v1_dir=args.v1_dir, llm_url=args.llm_url, llm_model=args.llm_model, llm_timeout=args.llm_timeout,
                 llm_info=args.llm_info, llm_fallback=args.llm_fallback, fixed_node=args.fixed_node)
    extra = {k: v for k, v in extra.items() if v is not None}
    if args.policy_args:
        extra.update(json.loads(args.policy_args))
    if args.policy in ("paired_delay", "llm_v2"):
        extra.setdefault("run_dir", args.outdir)
    if args.refresh != "none" and getattr(POLICIES[args.policy], "slow", False):
        raise SystemExit("selective refresh is not implemented for slow (LLM) deciders")
    policy = POLICIES[args.policy](seed=args.seed, risk_lambda=args.risk_lambda, model_dir=args.model_dir, **extra,
                                   inflight_weight=args.inflight_weight)
    tlog = JsonlLog(os.path.join(args.outdir, "telemetry.jsonl"))
    stop = threading.Event()

    def on_telemetry(msg, recv_ts):
        accepted = state.telemetry(msg, recv_ts)
        msg.update(recv_ts=recv_ts, accepted=accepted)
        tlog.write(msg)

    threading.Thread(target=udp_loop, args=(args.telemetry_port, on_telemetry, stop), daemon=True).start()
    if policy.needs_truth:
        threading.Thread(target=udp_loop, args=(args.oracle_port, lambda r, _: state.truth(r), stop),
                         daemon=True).start()
    srv = Server(("0.0.0.0", args.request_port), RequestHandler)
    srv.state, srv.policy, srv.decision_delay, srv.task_timeout = state, policy, args.decision_delay, args.task_timeout
    srv.compensate_delay = args.compensate_delay
    srv.decisions = JsonlLog(os.path.join(args.outdir, "decisions.jsonl"), flush_every=20)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    provenance = policy.provenance() if hasattr(policy, "provenance") else None
    with open(os.path.join(args.outdir, "controller.json"), "w") as f:
        json.dump(dict(vars(args), nodes=nodes, started=wall(), decider_provenance=provenance), f, indent=1)
    print("controller policy=%s requests:%d telemetry:%d" % (args.policy, args.request_port, args.telemetry_port),
          flush=True)
    start = wall()
    try:
        while not args.duration or wall() - start < args.duration:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()
        stop.set()
        srv.decisions.close()
        tlog.close()
        obs_log.close()


if __name__ == "__main__":
    main()
