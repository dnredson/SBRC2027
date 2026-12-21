"""Selective telemetry refresh for the binding controller (REFRESH_PILOT_PROPOSAL.md).

Modes (the binding rule itself is unchanged; only the information it sees differs):
  none              no probes (Last Value on periodic telemetry)
  periodic_discard  probe the probe-able nodes (edges) in parallel on arrivals 4, 8, 12, ...;
                    the replies are used for THIS request only and then discarded
  periodic_reuse    same probe calendar; replies enter the observation store and are reused by
                    later requests until a more recent measurement (push or probe) replaces them
  age               reuse; probe when the oldest edge observation is >= age_frac * T, limited by a
                    token bucket (+1/every per arrival, capacity 1, starts empty)

Observation store rule (both push and probe): a value replaces the stored one only if its
measurement timestamp (sample_ts) is strictly newer; older or repeated replies never regress it.
A reply is usable only after it is received.  Each stored observation counts its uses.
"""
import itertools
import json
import socket

from freshbind.testbed.common import wall

MODES = ("none", "periodic_discard", "periodic_reuse", "age")
IPV4_UDP = 28


class Refresh(object):
    def __init__(self, mode="none", every=4, age_frac=0.5, interval_s=5.0, timeout_ms=100.0, obs_log=None):
        if mode not in MODES:
            raise ValueError(mode)
        self.mode, self.every, self.age_frac, self.interval_s = mode, int(every), float(age_frac), float(interval_s)
        self.timeout_s = float(timeout_ms) / 1000.0
        self.tokens = 0.0
        self.arrivals = 0
        self.obs_ids = itertools.count(1)
        self.obs_log = obs_log
        self.reuse = mode in ("periodic_reuse", "age")

    # -- called under the state lock ------------------------------------------------------------
    def on_arrival(self, nodes, now):
        """Returns (arrival_index, ask, trigger_info).  Deterministic given arrival order and store."""
        idx = self.arrivals
        self.arrivals += 1
        info = dict(arrival_index=idx)
        if self.mode == "none":
            return idx, False, info
        if self.mode in ("periodic_discard", "periodic_reuse"):
            return idx, (idx + 1) % self.every == 0, info
        self.tokens = min(1.0, self.tokens + 1.0 / self.every)
        edges = [n for n in nodes if n.probe_addr]
        oldest = max((now - n.sample_ts) if n.sample_ts is not None else float("inf") for n in edges)
        due = oldest >= self.age_frac * self.interval_s
        ask = due and self.tokens >= 1.0
        info.update(tokens_before=round(self.tokens, 4), oldest_edge_age_s=round(oldest, 4), due=due)
        if ask:
            self.tokens -= 1.0
        return idx, ask, info

    def store(self, node, cpu, sample_ts, sample_seq, source, recv_ts, now):
        """Store rule shared by push and probe.  Returns True if the observation was replaced."""
        if node.sample_ts is not None and sample_ts <= node.sample_ts:
            return False
        if self.obs_log is not None and node.obs_id is not None:
            self.obs_log.write(dict(event="replaced", node=node.name, obs_id=node.obs_id, source=node.obs_source,
                                    sample_ts=node.sample_ts, sample_seq=node.sample_seq, uses=node.obs_uses,
                                    replaced_at=now, replaced_by=source))
        node.last_cpu, node.sample_ts, node.recv_ts = float(cpu), float(sample_ts), recv_ts
        node.sample_seq, node.obs_source, node.obs_id, node.obs_uses = sample_seq, source, next(self.obs_ids), 0
        return True

    # -- called WITHOUT the state lock -----------------------------------------------------------
    def probe(self, targets, tag):
        """Parallel UDP probes; waits for all replies or the fixed timeout.  Returns {node: result}."""
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        out, sent = {}, {}
        try:
            for name, addr in targets:
                payload = json.dumps(dict(probe_id="%s:%s" % (tag, name), node=name),
                                     separators=(",", ":")).encode()
                t_send = wall()
                s.sendto(payload, addr)
                sent[name] = t_send
                out[name] = dict(ok=False, t_send=t_send, bytes_up=len(payload), wire_up=len(payload) + IPV4_UDP)
            deadline = min(sent.values()) + self.timeout_s
            pending = set(sent)
            while pending:
                left = deadline - wall()
                if left <= 0:
                    break
                s.settimeout(left)
                try:
                    data, _ = s.recvfrom(4096)
                except socket.timeout:
                    break
                t_recv = wall()
                try:
                    r = json.loads(data.decode())
                except ValueError:
                    continue
                name = r.get("node")
                if name not in pending or r.get("probe_id") != "%s:%s" % (tag, name):
                    continue                     # late reply of another probe: never used
                pending.discard(name)
                out[name].update(ok="sample_ts" in r, t_recv=t_recv, rtt_ms=(t_recv - sent[name]) * 1000.0,
                                 bytes_down=len(data), wire_down=len(data) + IPV4_UDP,
                                 cpu=r.get("cpu"), sample_ts=r.get("sample_ts"), sample_seq=r.get("sample_seq"),
                                 t_agent_recv=r.get("t_agent_recv"), t_agent_send=r.get("t_agent_send"),
                                 probe_delay_ms=r.get("probe_delay_ms"))
            for name in pending:
                out[name]["timeout"] = True
        finally:
            s.close()
        return out

