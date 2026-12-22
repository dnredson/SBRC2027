"""Decision backends: local Ollama (R9700), remote public APIs (OpenAI, Anthropic) and a mock.

Every call returns a DecisionResult with the chosen label (or None), the reason for an invalid
answer, wall-clock decision time measured by the caller, time to first token when streaming,
provider-reported token counts and timings, and whether the fallback decided.

Remote APIs are OFF by default.  A RemoteBackend refuses to send anything unless all three hold:
  allow_paid=True in code, FRESHBIND_ALLOW_PAID_API=1 in the environment, and a positive budget;
only then may Anthropic read the project key from a private file if its dedicated variable is absent.
Tests use an injected transport and never open a socket.
"""
import json
import os
import math
import socket
import threading
import urllib.error
import time
import urllib.request

from freshbind.continuum.snapshot import parse_choice
from freshbind.continuum import key_store
from freshbind.continuum import ledger as _ledger

SCHEMA = {"type": "object", "properties": {"site": {"type": "string", "enum": ["A", "B", "C"]}},
          "required": ["site"], "additionalProperties": False}


class DecisionResult(dict):
    pass


def _now():
    return time.perf_counter()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_json(url, body, headers, timeout, stream=False):
    """Default transport.  Returns (text_chunks, ttft_s or None, final_obj, wall_s)."""
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=dict(headers, **{
        "Content-Type": "application/json"}))
    t0 = _now()
    ttft, chunks, final, thinking = None, [], None, 0
    # Do not forward provider credentials to redirect destinations.
    opener = (urllib.request.build_opener(_NoRedirect()).open
              if any(h.lower() in ("x-api-key", "authorization") for h in headers)
              else urllib.request.urlopen)
    with opener(req, timeout=timeout) as resp:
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


class PersistentHTTPS(object):
    """Keep-alive transport for one HTTPS host (no redirects, no proxies).  Each call reports whether it
    opened a new connection, so TCP+TLS set-up can be separated from inference latency.
    Same signature as http_json (non-streaming only)."""
    is_mock = False

    def __init__(self, host):
        import http.client
        self._http = http.client
        self.host, self.conn, self.last_new_connection, self.connections = host, None, None, 0
        self.last_request_id = None          # provider request id (for billing reconciliation; not a secret)
        self._lock = threading.Lock()

    def __call__(self, url, body, headers, timeout, stream=False):
        if stream:
            raise ValueError("PersistentHTTPS is non-streaming")
        prefix = "https://" + self.host
        if not url.startswith(prefix + "/"):
            raise ValueError("transport bound to another host")
        data = json.dumps(body).encode()
        with self._lock:                         # one request at a time per connection
            t0 = _now()
            new = self.conn is None
            if new:
                self.conn = self._http.HTTPSConnection(self.host, timeout=timeout)
                self.connections += 1
            try:
                self.conn.request("POST", url[len(prefix):], body=data,
                                  headers=dict(headers, **{"Content-Type": "application/json"}))
                resp = self.conn.getresponse()
                payload = resp.read()
            except Exception:
                self.conn.close()
                self.conn = None
                raise
            self.last_new_connection = new
            self.last_request_id = resp.getheader("request-id")
            wall = _now() - t0
        if resp.status >= 300:
            import io
            err = urllib.error.HTTPError(url, resp.status, resp.reason, resp.headers, io.BytesIO(b""))
            try:                              # provider error type/message only (never echoes credentials)
                e = json.loads(payload.decode()).get("error") or {}
                err.api_error = "%s: %s" % (e.get("type"), str(e.get("message"))[:160])
            except Exception:
                err.api_error = None
            raise err
        return [], None, json.loads(payload.decode()), wall

    def close(self):
        if self.conn is not None:
            self.conn.close()
            self.conn = None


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
                 price_out_per_mtok=None, transport=http_json, max_output_tokens=16, ledger=None, campaign=None,
                 structured=False):
        """ledger/campaign: persistent cross-process account (freshbind.continuum.ledger); when given, it
        is authoritative and the per-instance budget is not used.  structured: provider-side JSON schema."""
        if (ledger is None) != (campaign is None):
            raise ValueError("ledger and campaign go together")
        self.ledger, self.campaign, self.structured = ledger, campaign, structured
        self.model, self.key_env, self.timeout = model, key_env, timeout_s
        self.allow_paid, self.budget = allow_paid, float(budget_usd)
        self.price_in, self.price_out = price_in_per_mtok, price_out_per_mtok
        self.transport, self.max_out = transport, max_output_tokens
        self.spent = 0.0
        self.reserved = 0.0
        self._budget_lock = threading.Lock()

    def _enabled(self):
        # with a persistent ledger the ledger campaign is the budget authority; prices are still required
        budgets = (self.price_in, self.price_out) if self.ledger is not None else (
            self.budget, self.price_in, self.price_out)
        return (self.allow_paid and os.environ.get("FRESHBIND_ALLOW_PAID_API") == "1" and all(
            type(v) in (int, float) and math.isfinite(v) and v > 0 for v in budgets)
            and type(self.max_out) is int and self.max_out > 0)

    def describe(self):
        return dict(kind=self.kind, model=self.model, enabled=self._enabled(), budget_usd=self.budget,
                    price_in_per_mtok=self.price_in, price_out_per_mtok=self.price_out)

    def _key(self):
        if getattr(self.transport, "is_mock", False):
            return "mock-key"           # mock transport (tests): never read the environment
        if not self._enabled():
            raise PaidAPIDisabled("paid API disabled (needs allow_paid, FRESHBIND_ALLOW_PAID_API=1, budget, prices)")
        key = os.environ.get(self.key_env)
        if self.kind == "anthropic" and self.key_env == key_store.ENV:
            try:
                return key_store.load_file() if key is None else key_store.valid(key)
            except (key_store.KeyProblem, OSError):
                raise PaidAPIDisabled("run python3 -m experiments.continuum_v2.claude_access check") from None
        if not key:
            raise PaidAPIDisabled("missing key in %s" % self.key_env)
        return key

    def cost(self, tin, tout):
        if self.price_in is None or tin is None or tout is None:
            return None
        return (tin * self.price_in + tout * self.price_out) / 1e6

    def estimate(self, prompt):
        """Upper bound of the cost of one request: UTF-8 bytes + 512 as input tokens, full output budget."""
        return self.cost(len(prompt.encode("utf8")) + 512, self.max_out)

    def decide(self, prompt, request_key=None):
        key = self._key()
        res = DecisionResult(backend=self.kind, model=self.model, timeout=False, error=None)
        mock = getattr(self.transport, "is_mock", False)
        # Conservative estimate for small ASCII routing prompts, not a billing cap.
        # Failed/ambiguous calls retain their reservation. Never retry or share a key via logs.
        eid = None
        if self.ledger is not None:
            if request_key is None:
                raise ValueError("a ledger campaign needs a request_key per decision")
            eid = self.ledger.reserve(self.campaign, request_key, self.estimate(prompt))   # BudgetStop / AlreadyDone
            reserve = 0.0
        else:
            reserve = 0.0 if mock else self.estimate(prompt)
        with self._budget_lock:
            if eid is None and not mock and self.spent + self.reserved + reserve > self.budget:
                raise PaidAPIDisabled("insufficient estimated budget for next request")
            self.reserved += reserve
        start = _now()
        try:
            url, body, headers = self.request(prompt, key)
            _, _, final, wall = self.transport(url, body, headers, self.timeout, False)
            text, tin, tout = self.parse(final)
            if not all(type(n) is int and n >= 0 for n in (tin, tout)):
                raise ValueError("missing usage")
            c = self.cost(tin, tout)
            with self._budget_lock:
                self.reserved -= reserve
                if c is not None:
                    self.spent += c
            if eid is not None:
                self.ledger.commit(eid, c, tin, tout)
                eid = None
            label, reason = parse_choice(text)
            if self.kind == "anthropic" and final.get("stop_reason") not in (None, "end_turn"):
                label, reason = None, "incomplete_or_refused"
            res.update(label=label, reason=reason, wall_ms=wall * 1e3, ttft_ms=None,
                       prompt_tokens=tin, output_tokens=tout, cost_usd=c,
                       new_connection=getattr(self.transport, "last_new_connection", None),
                       request_id=getattr(self.transport, "last_request_id", None),
                       stop_reason=final.get("stop_reason"), served_model=final.get("model"),
                       usage_raw=final.get("usage"))
            if label is None:
                res["raw"] = (text or "")[:200]          # synthetic routing answer, kept to audit invalid output
        except Exception as exc:
            timed_out = isinstance(getattr(exc, "reason", exc), (TimeoutError, socket.timeout))
            error = "timeout" if timed_out else "transport_or_response_error"
            billed = "unknown"
            if isinstance(exc, urllib.error.HTTPError):
                error = "http_%d" % exc.code
                res["api_error"] = getattr(exc, "api_error", None)
                billed = "no" if exc.code in _ledger.NOT_BILLED_HTTP else "unknown"
                exc.close()
            elif isinstance(getattr(exc, "reason", exc), (ConnectionRefusedError, socket.gaierror)):
                billed = "no"                          # never reached the provider
            if eid is not None:
                (self.ledger.release if billed == "no" else self.ledger.unknown)(eid, error)
            res.update(label=None, reason=error, timeout=timed_out, error=error, billed=billed,
                       wall_ms=(_now() - start) * 1e3)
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
    THINKING = ("auto", "disabled", "adaptive", "omit")
    EFFORT = (None, "low", "medium", "high", "xhigh", "max")

    def __init__(self, model, key_env, thinking="auto", effort=None, api_version="2023-06-01", **kw):
        """thinking: 'auto' keeps the original rule (Haiku 5.5: disabled; others: field omitted), 'disabled',
        'adaptive' or 'omit'.  Sonnet/Opus 5.6 reject 'disabled' (400) and think by default, so they need a
        max_output_tokens large enough for thinking + answer.  effort: output_config.effort (None = default)."""
        if thinking not in self.THINKING or effort not in self.EFFORT:
            raise ValueError("thinking/effort")
        RemoteBackend.__init__(self, model, key_env, **kw)
        self.thinking, self.effort, self.api_version = thinking, effort, api_version

    def describe(self):
        return dict(RemoteBackend.describe(self), thinking=self.thinking, effort=self.effort, api_version=self.api_version,
                    structured=self.structured, max_output_tokens=self.max_out)

    def request(self, prompt, key):
        body = dict(model=self.model, max_tokens=self.max_out,
                    messages=[dict(role="user", content=prompt)])
        mode = self.thinking
        if mode == "auto":
            mode = "disabled" if self.model == "claude-haiku-5-5" else "omit"
        if mode != "omit":
            body["thinking"] = {"type": mode}
        oc = {}
        if self.structured:     # same schema as the local Ollama benchmark (site in {A,B,C})
            oc["format"] = {"type": "json_schema", "schema": SCHEMA}
        if self.effort:
            oc["effort"] = self.effort
        if oc:
            body["output_config"] = oc
        return self.URL, body, {"x-api-key": key, "anthropic-version": self.api_version}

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
