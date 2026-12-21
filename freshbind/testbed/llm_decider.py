"""LLM-based binding decider through an Ollama server (stdlib only, Python >= 3.6).

The LLM receives, per node, only causal information available at decision time
(last utilisation, telemetry age and, optionally, the frozen v1 uncertainty and
reconstructed-state estimates plus the expected completion time) and must answer
with JSON {"node": "<name>"}.  It is a *decision-delay generator with real
semantics* for E4: its latency is measured and logged separately from service
execution:
  wall_ms             HTTP round trip seen by the controller
  total/load/prompt_eval/eval_ms, prompt/eval tokens   as reported by Ollama
On timeout, HTTP error or an invalid answer the declared fallback policy decides and
`fallback_used` is logged.  The controller calls slow policies outside its state lock.
"""
import json
import time
import urllib.request

from freshbind.testbed.policies import POLICIES, Policy, node_features

PROMPT = """You choose which computing node should execute the next request.
Lower expected completion time is better. Utilisation values are percentages and may be stale.
Nodes:
{table}
Answer only with JSON: {{"node": "<node name>"}}"""


class LLMDecider(Policy):
    name = "llm"
    slow = True

    def __init__(self, llm_url="http://192.168.10.101:11434", llm_model="qwen2.5:1.5b-instruct-q4_1",
                 llm_timeout=30.0, llm_info="uncertainty", llm_fallback="cpu_unc_te_b", llm_think=False, **kw):
        Policy.__init__(self, **kw)
        self.url, self.model, self.timeout, self.info = llm_url.rstrip("/"), llm_model, llm_timeout, llm_info
        # reasoning models (e.g. qwen3.x) otherwise spend the token budget on a thinking block and return an
        # empty answer (smoke test 21/12/2026); older Ollama servers ignore the field.
        self.think = llm_think
        self.fallback = POLICIES[llm_fallback](**kw)
        self.info_policy = POLICIES["cpu_unc_te_b"](**kw) if llm_info == "uncertainty" else None

    def _table(self, nodes, now, request):
        lines = []
        hint = {}
        if self.info_policy is not None:
            _, hint = self.info_policy.select(nodes, now, request=request)
        for n in nodes:
            if n.last_cpu is None:
                lines.append("- %s: no telemetry yet" % n.name)
                continue
            row = "- %s: last CPU %.0f%%, telemetry age %.1f s, in-flight %d" % (
                n.name, n.last_cpu, now - n.sample_ts, n.inflight)
            if n.name in hint:
                h = hint[n.name]
                row += ", estimated CPU now %.0f%% +/- %.0f, expected completion %.0f ms" % (
                    h["center"], h["r"], h["cost"])
            lines.append(row)
        return "\n".join(lines)

    def ask(self, prompt):
        body = json.dumps(dict(model=self.model, prompt=prompt, stream=False, format="json", keep_alive="30m",
                               think=self.think, options=dict(temperature=0, num_predict=32))).encode()
        req = urllib.request.Request(self.url + "/api/generate", data=body,
                                     headers={"Content-Type": "application/json"})
        t0 = time.time()
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            out = json.loads(resp.read().decode())
        wall = (time.time() - t0) * 1e3
        ms = lambda k: (out.get(k) or 0) / 1e6  # noqa: E731  (Ollama reports nanoseconds)
        return out.get("response", ""), dict(wall_ms=wall, total_ms=ms("total_duration"), load_ms=ms("load_duration"),
                                             prompt_eval_ms=ms("prompt_eval_duration"), eval_ms=ms("eval_duration"),
                                             prompt_tokens=out.get("prompt_eval_count"),
                                             eval_tokens=out.get("eval_count"))

    def select(self, nodes, now, horizon=0.0, request=None):
        by_name = {n.name: n for n in nodes}
        info = dict(model=self.model, llm_info=self.info, fallback_used=False)
        prompt = PROMPT.format(table=self._table(nodes, now + horizon, request))
        try:
            text, timing = self.ask(prompt)
            info.update(timing, raw=text[:200])
            choice = json.loads(text).get("node")
            if choice not in by_name:
                raise ValueError("invalid node %r" % (choice,))
            node = by_name[choice]
        except Exception as exc:  # timeout, HTTP error, invalid JSON or node
            info.update(fallback_used=True, error=repr(exc)[:200])
            node, _ = self.fallback.select(nodes, now, horizon, request)
        return node, dict(_decider=info)
