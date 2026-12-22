"""Paired LLM decisions. Running this module uses a synthetic offline test by default."""
import argparse
import hashlib
import http.client
import json
import os
import re
import socket
import threading
import time

from freshbind.testbed.policies import NodeView, Policy, POLICIES, node_features
from freshbind.testbed.llm_decider import LLMDecider

KEY = "FRESHBIND_ANTHROPIC_API_KEY"
MODEL = "claude-haiku-5-5"
VERSION = "2023-06-01"
MAX_OUT = 64
PROMPT = (
    'Choose one node for the next request to minimize end-to-end latency. '
    'CPU is in percent and may be stale. Missing data are unknown. '
    'The error estimate is absolute CPU error in percentage points. '
    'Return ONLY a JSON object with one key "node" and a listed ID, e.g. {"node":"N1"}.\n'
)


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def read_key():
    key = os.environ.get(KEY, "").strip()
    if not key or not all(ord(c) < 128 for c in key) or any(c.isspace() or not c.isprintable() for c in key):
        raise ValueError("Set " + KEY + " in the experiment shell")
    return key


def post(body, timeout):
    """Fixed HTTPS destination. No redirects, proxy configuration or automatic retry."""
    conn = http.client.HTTPSConnection("api.anthropic.com", timeout=timeout)
    try:
        conn.request("POST", "/v1/messages", json.dumps(body).encode(), headers={
            "Content-Type": "application/json", "anthropic-version": VERSION, "x-api-key": read_key()})
        response = conn.getresponse()
        if response.status != 200:
            return response.status, {}
        return 200, json.loads(response.read(65536))
    finally:
        conn.close()


class Paired(Policy):
    slow = True

    def __init__(self, llm_info="temporal", llm_timeout=15, llm_fallback="round_robin",
                 v1_dir="models/freshbind-v1", seed=0, **kw):
        super().__init__(seed=seed, **kw)
        self.seed = seed
        self.timeout = float(llm_timeout)
        self.info = "conventional" if llm_info == "last" else llm_info
        if self.info not in ("conventional", "temporal", "uncertainty"):
            raise ValueError("invalid information set")
        if not 0 < self.timeout <= 120:
            raise ValueError("timeout must be in (0,120]")
        if llm_fallback != "round_robin":
            raise ValueError("paired policies use round_robin fallback")
        self.fallback = POLICIES[llm_fallback](seed=seed)
        self.lock = threading.Lock()
        self.risk = None
        if self.info == "uncertainty":
            from freshbind.uncertainty import load_v1
            self.risk = load_v1(v1_dir)["te_b"]

    def provenance(self):
        return dict(provider=self.name, model=self.model, llm_info=self.info, timeout_s=self.timeout,
                    fallback="round_robin", prompt_template_sha256=digest(PROMPT),
                    order="seed/req_id permutation of inventory indices", seed=self.seed)

    def render(self, nodes, now, request):
        # Stable matching across policies given the same inventory order, seed and request IDs.
        req_id = request.get("req_id", 0)
        order = sorted(range(len(nodes)), key=lambda i: digest("%s/%s/%s" % (self.seed, req_id, i)))
        choices, rows = {}, []
        for j, i in enumerate(order, 1):
            n = nodes[i]
            alias = "N%d" % j
            choices[alias] = n
            row = dict(id=alias, cpu_pct=None if n.last_cpu is None else float(n.last_cpu), in_flight=int(n.inflight),
                       slots=int(n.slots), rtt_ms=round(float(n.rtt_ms), 2))
            if self.info != "conventional" and n.last_cpu is not None:
                row.update(age_s=round(now - n.sample_ts, 3), interval_s=None if n.interval is None else float(n.interval),
                           recent_cpu_pct=[float(x) for x in n.hist8[-3:]])
                if self.risk is not None:
                    if not n.local or not any(v is not None for v in n.local.get("d120") or []):
                        raise ValueError("missing descriptor")
                    row["estimated_error_pp"] = round(self.risk.risk(node_features(n, now)), 2)
            rows.append(row)
        points = (request.get("params") or {}).get("points")
        data = dict(nodes=rows, points=points if type(points) is int else None)
        return PROMPT + json.dumps(data, allow_nan=False, separators=(",", ":")), choices

    def select(self, nodes, now, horizon=0.0, request=None):
        info = dict(provider=self.name, model=self.model, llm_info=self.info, fallback_used=False,
                    attempted=False, fallback="round_robin")
        start = time.monotonic()
        try:
            prompt, choices = self.render(nodes, now + horizon, request or {})
            info["prompt_sha256"] = digest(prompt)
            raw = self.ask(prompt, info)
            if time.monotonic() - start > self.timeout:
                raise TimeoutError()
            answer = json.loads(raw, object_pairs_hook=lambda pairs: pairs)
            if not (isinstance(answer, list) and len(answer) == 1 and isinstance(answer[0], tuple)
                    and answer[0][0] == "node" and isinstance(answer[0][1], str)
                    and answer[0][1] in choices):
                raise ValueError("invalid choice")
            info["choice_id"] = answer[0][1]
            chosen = choices[info["choice_id"]]
        except Exception as exc:
            # Never log exception messages, headers, prompts, raw answers or error bodies.
            code = "timeout" if isinstance(exc, (socket.timeout, TimeoutError)) else (
                "transport" if isinstance(exc, (OSError, http.client.HTTPException)) else
                ("invalid_response" if info["attempted"] else "invalid_snapshot"))
            info.setdefault("error", code)
            info["fallback_used"] = True
            with self.lock:
                chosen, _ = self.fallback.select(nodes, now, horizon, request)
        info["wall_ms"] = (time.monotonic() - start) * 1000
        return chosen, dict(_decider=info)


class ClaudeDecider(Paired):
    name = "claude"

    def __init__(self, llm_model=MODEL, claude_max_calls=0, llm_url=None, **kw):
        if llm_url or not re.fullmatch(r"claude-[a-z0-9-]{1,80}", llm_model):
            raise ValueError("use an Anthropic model ID and no URL override")
        if type(claude_max_calls) is not int or claude_max_calls <= 0:
            raise ValueError("explicit positive --claude-max-calls required")
        read_key()
        super().__init__(**kw)
        self.model = llm_model
        self.limit, self.used = claude_max_calls, 0

    def provenance(self):
        return dict(super().provenance(), api_version=VERSION, max_tokens=MAX_OUT,
                    max_calls=self.limit, thinking="disabled", retries=0)

    def ask(self, prompt, info):
        with self.lock:
            if self.used >= self.limit:
                info["error"] = "call_limit"
                raise ValueError()
            self.used += 1
            info.update(attempted=True, call_number=self.used)
        body = dict(model=self.model, max_tokens=MAX_OUT, thinking={"type": "disabled"},
                    messages=[dict(role="user", content=prompt)])
        status, out = post(body, self.timeout)
        info["http_status"] = status
        if status != 200:
            info["error"] = "http_%d" % status
            raise ValueError()
        usage = out.get("usage", {})
        for source, dest in (("input_tokens", "prompt_tokens"), ("output_tokens", "eval_tokens"),
                             ("cache_read_input_tokens", "cache_read_input_tokens"),
                             ("cache_creation_input_tokens", "cache_creation_input_tokens")):
            if type(usage.get(source)) is int:
                info[dest] = usage[source]
        if re.fullmatch(r"claude-[a-z0-9-]{1,80}", out.get("model", "")):
            info["served_model"] = out["model"]
        if out.get("stop_reason") != "end_turn":
            info["error"] = "incomplete_or_refused"
            raise ValueError()
        return "".join(b["text"] for b in out["content"] if b.get("type") == "text")


class PairedOllama(Paired):
    name = "ollama_paired"

    def __init__(self, llm_model="qwen3.6:35b", llm_url=None, **kw):
        super().__init__(**kw)
        self.model = llm_model
        self.local = LLMDecider(llm_model=llm_model, llm_url=llm_url, llm_timeout=self.timeout,
                                llm_info="temporal", llm_fallback="round_robin", llm_think=False)
        self.local.options["num_predict"] = MAX_OUT

    def provenance(self):
        out = self.local.provenance()
        return dict(super().provenance(), **{k:out[k] for k in (
            "model_digest","ollama_version","options","think","format","keep_alive") if k in out})

    def ask(self, prompt, info):
        info["attempted"] = True
        text, timing = self.local.ask(prompt)
        timing["ollama_wall_ms"] = timing.pop("wall_ms")
        info.update(timing)
        return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="one billable synthetic API request")
    parser.add_argument("--model", default=MODEL)
    args = parser.parse_args()
    nodes = [NodeView("worker-a", rtt_ms=3), NodeView("worker-b", rtt_ms=20)]
    for n, cpu in zip(nodes, (15, 92)):
        n.last_cpu, n.sample_ts, n.interval, n.hist8 = cpu, 99, 5, [cpu]
    if args.live:
        try:
            policy = ClaudeDecider(llm_model=args.model, claude_max_calls=1)
        except ValueError as exc:
            parser.error(str(exc))
        _, result = policy.select(nodes, 100, request={"params":{"points":1300}})
    else:
        from unittest.mock import patch
        with patch.dict(os.environ, {KEY:"offline-placeholder"}), patch(
                __name__ + ".post", return_value=(200, {"content":[{"type":"text","text":'{"node":"N1"}'}],
                                                        "stop_reason":"end_turn"})):
            policy = ClaudeDecider(llm_model=args.model, claude_max_calls=1)
            _, result = policy.select(nodes, 100, request={"params":{"points":1300}})
    info = result["_decider"]
    print(json.dumps({"mode":"live" if args.live else "offline_mock", "decision":info}, sort_keys=True))
    return int(info["fallback_used"])


if __name__ == "__main__":
    raise SystemExit(main())
