"""Persistent ledger: cross-process budget, resumption, orphan recovery, auto-stop, billing classes.
No network, no credentials.  python3 -m unittest experiments.continuum_v2.test_ledger
"""
import io
import json
import multiprocessing as mp
import os
import stat
import tempfile
import unittest
import urllib.error

from freshbind.continuum import deciders
from freshbind.continuum.ledger import AlreadyDone, BudgetStop, Ledger


def _worker(path, name, prefix, n, q):
    led = Ledger(path)
    ok = stopped = 0
    for i in range(n):
        try:
            eid = led.reserve(name, "%s-%d" % (prefix, i), 0.01)
        except BudgetStop:
            stopped += 1
            continue
        led.commit(eid, 0.01, 10, 1)
        ok += 1
    q.put((ok, stopped))


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "sub", "ledger.sqlite3")
        self.led = Ledger(self.path)
        self.addCleanup(self.led.close)

    def test_private_file(self):
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.path)).st_mode), 0o700)

    def test_budget_shared_between_processes(self):
        self.led.open("c", budget_usd=0.50, max_calls=10000)
        q = mp.get_context("fork").Queue()
        procs = [mp.get_context("fork").Process(target=_worker, args=(self.path, "c", "p%d" % k, 30, q))
                 for k in range(4)]
        for p in procs:
            p.start()
        for p in procs:
            p.join(60)
        ok = sum(q.get()[0] for _ in procs)
        st = self.led.status("c")
        self.assertEqual(ok, 50)                          # exactly budget / estimate, never more
        self.assertLessEqual(st["spent_usd"], 0.50 + 1e-9)
        self.assertEqual(st["status"], "stopped")
        self.assertEqual(st["stop_reason"], "budget")

    def test_budget_shared_between_threads_of_one_instance(self):
        import threading
        self.led.open("t", budget_usd=0.30, max_calls=10000)
        ok = []

        def run(k):
            for i in range(20):
                try:
                    self.led.commit(self.led.reserve("t", "t%d-%d" % (k, i), 0.01), 0.01)
                    ok.append(1)
                except BudgetStop:
                    pass
        th = [threading.Thread(target=run, args=(k,)) for k in range(6)]
        for t in th:
            t.start()
        for t in th:
            t.join()
        self.assertEqual(len(ok), 30)
        self.assertEqual(self.led.status("t")["stop_reason"], "budget")

    def test_stop_persists_and_resume_is_explicit(self):
        self.led.open("c", 0.02, 100)
        self.led.commit(self.led.reserve("c", "a", 0.01), 0.01)
        self.led.commit(self.led.reserve("c", "b", 0.01), 0.01)
        self.assertRaises(BudgetStop, self.led.reserve, "c", "x", 0.001)
        other = Ledger(self.path)                          # a new process sees the stop
        self.assertRaises(BudgetStop, other.reserve, "c", "y", 0.001)
        self.assertRaises(ValueError, self.led.resume, "c", 0.01, 100, "lower")
        self.led.resume("c", 0.05, 100, "approved extension")
        self.led.reserve("c", "x", 0.001)

    def test_idempotent_resumption(self):
        self.led.open("c", 1.0, 100)
        self.led.commit(self.led.reserve("c", "snap-1/temporal", 0.01), 0.004)
        self.assertTrue(self.led.done("c", "snap-1/temporal"))
        self.assertRaises(AlreadyDone, self.led.reserve, "c", "snap-1/temporal", 0.01)
        self.assertRaises(ValueError, self.led.open, "c", 2.0, 100)   # limits cannot drift silently
        self.led.open("c", 1.0, 100)                                 # same limits: resumes

    def test_orphan_becomes_unknown_and_stays_counted(self):
        self.led.open("c", 1.0, 100)
        eid = self.led.reserve("c", "k", 0.3)
        self.led.db.execute("UPDATE entry SET pid=999999999 WHERE id=?", (eid,))
        self.assertEqual(Ledger(self.path).recover("c"), 1)
        st = self.led.status("c")
        self.assertEqual(st["states"], {"unknown": 1})
        self.assertAlmostEqual(st["outstanding_usd"], 0.3)
        self.assertRaises(BudgetStop, self.led.reserve, "c", "k", 0.1)   # ambiguous: reconcile first

    def test_call_cap_and_rate(self):
        self.led.open("c", 1.0, 2, max_calls_per_min=100)
        for k in "ab":
            self.led.commit(self.led.reserve("c", k, 0.001), 0.001)
        self.assertRaises(BudgetStop, self.led.reserve, "c", "z", 0.001)
        self.assertEqual(self.led.status("c")["stop_reason"], "max_calls")
        self.led.open("r", 1.0, 100, max_calls_per_min=2)
        for k in "ab":
            self.led.commit(self.led.reserve("r", k, 0.001), 0.001)
        self.assertRaises(BudgetStop, self.led.reserve, "r", "c", 0.001)
        self.assertEqual(self.led.status("r")["status"], "active")       # rate limit is transient

    def test_release_reuses_key(self):
        self.led.open("c", 1.0, 100)
        self.led.release(self.led.reserve("c", "k", 0.5), "http_400")
        self.assertEqual(self.led.status("c")["outstanding_usd"], 0)
        self.led.commit(self.led.reserve("c", "k", 0.5), 0.001)


class Mock(object):
    is_mock = True

    def __init__(self, exc=None):
        self.exc, self.calls = exc, 0

    def __call__(self, url, body, headers, timeout, stream=False):
        self.calls += 1
        if self.exc:
            raise self.exc
        return [], None, dict(content=[dict(type="text", text='{"site":"C"}')], stop_reason="end_turn",
                              usage=dict(input_tokens=500, output_tokens=8)), 0.2


class BackendWithLedger(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.led = Ledger(os.path.join(self.dir.name, "l.sqlite3"))
        self.led.open("api", 0.001, 100)

    def be(self, transport):
        return deciders.AnthropicBackend("claude-haiku-5-5", key_env="UNUSED", transport=transport,
                                         price_in_per_mtok=0.10, price_out_per_mtok=0.50, max_output_tokens=64,
                                         ledger=self.led, campaign="api", structured=True)

    def test_commit_and_structured(self):
        t = Mock()
        r = self.be(t).decide("p" * 300, request_key="s1")
        self.assertEqual(r["label"], "C")
        st = self.led.status("api")
        self.assertAlmostEqual(st["spent_usd"], (500 * 0.10 + 8 * 0.50) / 1e6)
        self.assertRaises(AlreadyDone, self.be(t).decide, "p", request_key="s1")
        self.assertRaises(ValueError, self.be(t).decide, "p")

    def test_billing_classes(self):
        cases = [(urllib.error.HTTPError("u", 400, "bad", {}, io.BytesIO()), "released"),
                 (urllib.error.HTTPError("u", 529, "overloaded", {}, io.BytesIO()), "unknown"),
                 (urllib.error.URLError(ConnectionRefusedError()), "released"),
                 (TimeoutError(), "unknown")]
        for i, (exc, state) in enumerate(cases):
            with self.subTest(state=state, exc=repr(exc)):
                r = self.be(Mock(exc)).decide("p", request_key="k%d" % i)
                self.assertIsNone(r["label"])
                got = self.led.db.execute("SELECT state FROM entry WHERE request_key=?", ("k%d" % i,)).fetchone()[0]
                self.assertEqual(got, state)

    def test_budget_stops_backend(self):
        b = self.be(Mock())
        n = 0
        with self.assertRaises(BudgetStop):
            for i in range(1000):
                b.decide("p" * 300, request_key="b%d" % i)
                n += 1
        self.assertLessEqual(self.led.status("api")["spent_usd"], 0.001)
        self.assertGreater(n, 0)


class LedgerGates(unittest.TestCase):
    def test_ledger_replaces_instance_budget_but_not_opt_in(self):
        d = tempfile.mkdtemp()
        led = Ledger(os.path.join(d, "g.sqlite3"))
        led.open("g", 1.0, 10)
        be = deciders.AnthropicBackend("claude-haiku-5-5", key_env="X", allow_paid=True, price_in_per_mtok=0.1,
                                       price_out_per_mtok=0.5, max_output_tokens=32, ledger=led, campaign="g")
        old = os.environ.pop("FRESHBIND_ALLOW_PAID_API", None)
        try:
            self.assertFalse(be._enabled())                      # no process opt-in: still refused
            os.environ["FRESHBIND_ALLOW_PAID_API"] = "1"
            self.assertTrue(be._enabled())                       # no instance budget needed with a ledger
            be.price_in = None
            self.assertFalse(be._enabled())                      # prices remain mandatory
        finally:
            os.environ.pop("FRESHBIND_ALLOW_PAID_API", None)
            if old is not None:
                os.environ["FRESHBIND_ALLOW_PAID_API"] = old


class PersistentTransport(unittest.TestCase):
    def test_refuses_other_host(self):
        t = deciders.PersistentHTTPS("api.anthropic.com")
        self.assertRaises(ValueError, t, "https://example.org/v1/messages", {}, {}, 1)
        self.assertRaises(ValueError, t, "https://api.anthropic.com.evil/v1", {}, {}, 1)


if __name__ == "__main__":
    unittest.main()
