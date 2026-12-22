"""Decision backends: local Ollama (R9700), remote public APIs (OpenAI, Anthropic) and a mock.

Every call returns a DecisionResult with the chosen label (or None), the reason for an invalid
answer, wall-clock decision time measured by the caller, time to first token when streaming,
provider-reported token counts and timings, and whether the fallback decided.

Remote APIs are OFF by default.  A RemoteBackend refuses to send anything unless all three hold:
  allow_paid=True in code, FRESHBIND_ALLOW_PAID_API=1 in the environment, and a positive budget;
the API key is read from the named environment variable only at that point and is never logged.
Tests use an injected transport and never open a socket.
"""
import json
import os
import time
import urllib.request

from freshbind.continuum.snapshot import parse_choice

SCHEMA = {"type": "object", "properties": {"site": {"type": "string", "enum": ["A", "B", "C"]}},
          "required": ["site"], "additionalProperties": False}


class DecisionResult(dict):
    pass


def _now():
    return time.perf_counter()


def http_json(url, body, headers, timeout, stream=False):
    """Default transport.  Returns (text_chunks, ttft_s or None, final_obj, wall_s)."""
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=dict(headers, **{
        "Content-Type": "application/json"}))
    t0 = _now()
    ttft, chunks, final, thinking = None, [], None, 0
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if not stream:
            final = json.loads(resp.read().decode())
        else:
            for line in resp:
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line.decode())
                piece = obj.get("response") or (obj.get("message") or {}).get("content") or ""
                thinking += len(obj.get("thinking") or "")
                if piece and ttft is None:
                    ttft = _now() - t0
                chunks.append(piece)
                if obj.get("done"):
                    final = dict(obj, _streamed_thinking_chars=thinking)
    return chunks, ttft, final, _now() - t0


class OllamaBackend(object):
    kind, site = "ollama", "controller-gpu"

    def __init__(self, model, url=None, timeout_s=10.0, think=False, num_predict=32, keep_alive="30m",
                 stream=True, transport=http_json, use_schema=True):
        self.url = (url or os.environ.get("FRESHBIND_OLLAMA_URL") or "http://127.0.0.1:11434").rstrip("/")
        self.model, self.timeout, self.think, self.stream = model, timeout_s, think, stream
        self.options = dict(temperature=0, seed=0, num_predict=num_predict)
        self.keep_alive, self.transport, self.use_schema = keep_alive, transport, use_schema

    def describe(self):
        return dict(kind=self.kind, model=self.model, think=self.think, options=self.options,
                    keep_alive=self.keep_alive, structured_output=self.use_schema, stream=self.stream)

    def decide(self, prompt):
        body = dict(model=self.model, prompt=prompt, stream=self.stream, keep_alive=self.keep_alive,
                    think=self.think, options=self.options, format=SCHEMA if self.use_schema else "json")
        res = DecisionResult(backend=self.kind, model=self.model, timeout=False, error=None)
        try:
            chunks, ttft, final, wall = self.transport(self.url + "/api/generate", body, {}, self.timeout, self.stream)
        except Exception as exc:  # timeout, refused, HTTP error
            res.update(label=None, reason="timeout" if "timed out" in repr(exc).lower() else "transport_error",
                       timeout="timed out" in repr(exc).lower(), error=repr(exc)[:200])
            return res
        final = final or {}
        text = "".join(chunks) if self.stream else final.get("response", "")
        ns = lambda k: (final.get(k) or 0) / 1e6  # noqa: E731
        label, reason = parse_choice(text)
        res.update(label=label, reason=reason, raw=text[:200], wall_ms=wall * 1e3,
                   ttft_ms=None if ttft is None else ttft * 1e3, total_ms=ns("total_duration"),
                   load_ms=ns("load_duration"), prompt_eval_ms=ns("prompt_eval_duration"), eval_ms=ns("eval_duration"),
                   prompt_tokens=final.get("prompt_eval_count"), output_tokens=final.get("eval_count"),
                   thinking_chars=final.get("_streamed_thinking_chars", len(final.get("thinking") or "")))
        return res

    def unload(self):
        """Release this model from VRAM (only ever called for the model this backend owns)."""
        body = dict(model=self.model, prompt="", keep_alive=0, stream=False)
        self.transport(self.url + "/api/generate", body, {}, 60, False)


class PaidAPIDisabled(RuntimeError):
    pass


class RemoteBackend(object):
    """Base for public APIs.  Network use requires explicit, triple opt-in (see module doc)."""
    kind = "remote"
    site = "public-api"

    def __init__(self, model, key_env, timeout_s=10.0, allow_paid=False, budget_usd=0.0, price_in_per_mtok=None,
                 price_out_per_mtok=None, transport=http_json, max_output_tokens=16):
        self.model, self.key_env, self.timeout = model, key_env, timeout_s
        self.allow_paid, self.budget = allow_paid, float(budget_usd)
        self.price_in, self.price_out = price_in_per_mtok, price_out_per_mtok
        self.transport, self.max_out = transport, max_output_tokens
        self.spent = 0.0

    def _enabled(self):
        return (self.allow_paid and os.environ.get("FRESHBIND_ALLOW_PAID_API") == "1" and self.budget > 0
                and self.price_in is not None and self.price_out is not None)

    def describe(self):
        return dict(kind=self.kind, model=self.model, enabled=self._enabled(), budget_usd=self.budget,
                    price_in_per_mtok=self.price_in, price_out_per_mtok=self.price_out)

    def _key(self):
        if getattr(self.transport, "is_mock", False):
            return "mock-key"           # mock transport (tests): never read the environment
        if not self._enabled():
            raise PaidAPIDisabled("paid API disabled (needs allow_paid, FRESHBIND_ALLOW_PAID_API=1, budget, prices)")
        key = os.environ.get(self.key_env)
        if not key:
            raise PaidAPIDisabled("missing key in %s" % self.key_env)
        return key

    def cost(self, tin, tout):
        if self.price_in is None or tin is None or tout is None:
            return None
        return (tin * self.price_in + tout * self.price_out) / 1e6

    def decide(self, prompt):
        res = DecisionResult(backend=self.kind, model=self.model, timeout=False, error=None)
        try:
            key = self._key()
            if not getattr(self.transport, "is_mock", False) and self.spent >= self.budget:
                raise PaidAPIDisabled("budget exhausted")
            url, body, headers = self.request(prompt, key)
            _, _, final, wall = self.transport(url, body, headers, self.timeout, False)
        except PaidAPIDisabled:
            raise
        except Exception as exc:
            res.update(label=None, reason="timeout" if "timed out" in repr(exc).lower() else "transport_error",
                       timeout="timed out" in repr(exc).lower(), error=repr(exc)[:200])
            return res
        text, tin, tout = self.parse(final)
        label, reason = parse_choice(text)
        c = self.cost(tin, tout)
        if c is not None:
            self.spent += c
        res.update(label=label, reason=reason, raw=(text or "")[:200], wall_ms=wall * 1e3, ttft_ms=None,
                   prompt_tokens=tin, output_tokens=tout, cost_usd=c)
        return res


class OpenAIBackend(RemoteBackend):
    kind = "openai"
    URL = "https://api.openai.com/v1/chat/completions"

    def request(self, prompt, key):
        body = dict(model=self.model, messages=[dict(role="user", content=prompt)], temperature=0,
                    max_completion_tokens=self.max_out,
                    response_format=dict(type="json_schema", json_schema=dict(name="route", schema=SCHEMA, strict=True)))
        return self.URL, body, {"Authorization": "Bearer " + key}

    @staticmethod
    def parse(final):
        msg = ((final.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        u = final.get("usage") or {}
        return msg, u.get("prompt_tokens"), u.get("completion_tokens")


class AnthropicBackend(RemoteBackend):
    kind = "anthropic"
    URL = "https://api.anthropic.com/v1/messages"

    def request(self, prompt, key):
        body = dict(model=self.model, max_tokens=self.max_out, temperature=0,
                    messages=[dict(role="user", content=prompt)])
        return self.URL, body, {"x-api-key": key, "anthropic-version": "2023-06-01"}

    @staticmethod
    def parse(final):
        text = "".join(b.get("text", "") for b in (final.get("content") or []) if b.get("type") == "text")
        u = final.get("usage") or {}
        return text, u.get("input_tokens"), u.get("output_tokens")


class MockBackend(object):
    """Deterministic stand-in: answers with a policy's label after a fixed or sampled latency."""
    kind, site = "mock", "none"

    def __init__(self, chooser, latency_ms=0.0, invalid_every=0, sleep=False):
        self.chooser, self.latency, self.invalid_every, self.sleep, self.n = chooser, latency_ms, invalid_every, sleep, 0

    def describe(self):
        return dict(kind=self.kind, latency_ms=self.latency, invalid_every=self.invalid_every)

    def decide(self, prompt, snap=None):
        self.n += 1
        if self.sleep and self.latency:
            time.sleep(self.latency / 1e3)
        if self.invalid_every and self.n % self.invalid_every == 0:
            return DecisionResult(backend="mock", label=None, reason="invalid_json", wall_ms=self.latency, timeout=False)
        return DecisionResult(backend="mock", label=self.chooser(snap), reason="ok", wall_ms=self.latency, timeout=False)
