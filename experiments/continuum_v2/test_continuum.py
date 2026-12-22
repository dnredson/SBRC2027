"""Unit and integration tests for continuum-v2 (no network, no GPU, no paid API).

python3 -m unittest experiments.continuum_v2.test_continuum
"""
import copy
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from freshbind.continuum import deciders, guards, roles, strategies as S
from freshbind.continuum.snapshot import (LABELS, digest, generate, oracle_label, parse_choice, regret, render,
                                          score)
from freshbind.testbed.policies import NodeView, POLICIES


def receipt(boot, machine, outputs=None, tc=None, nonce="n" * 16, model="Raspberry Pi 4 Model B"):
    return dict(nonce=nonce, role="x", apps_sha256="abc", outputs=outputs or {"low-1": {"a": 1}},
                tc_shaping=tc or [], tc_available=True,
                identity=dict(boot_sha=boot, machine_sha=machine, model=model))


class Injection(unittest.TestCase):
    def test_detects_nested_and_commands(self):
        cfg = dict(nodes=[dict(name="a", rtt_ms=5.0, emulated_rtt_ms=80)], fixed=dict(decision_delay_s=0.2),
                   plan=["agent.py --extra-delay-ms 40"])
        bad = guards.scan_injection(cfg)
        self.assertIn("$.nodes[0].emulated_rtt_ms", bad)
        self.assertIn("$.fixed.decision_delay_s", bad)
        self.assertIn("$.plan[0]", bad)
        self.assertRaises(guards.GuardError, guards.no_injection, cfg)

    def test_measurements_and_zeros_pass(self):
        guards.no_injection(dict(rtt_ms=6.5, measured_rtt_ms=7, extra_delay_ms=0, loss=0.0,
                                 plan=["agent.py --extra-delay-ms 0.0"], deadline_ms=130))

    def test_qdisc(self):
        out = ("qdisc noqueue 0: dev lo root refcnt 2\nqdisc fq_codel 0: dev eth0 root\n"
               "qdisc netem 8001: dev eth0 root refcnt 2 limit 1000 delay 40ms\n")
        self.assertEqual(len(guards.shaping_qdiscs(out)), 1)
        self.assertEqual(guards.shaping_qdiscs("qdisc mq 0: dev eth0 root\n"), [])


class Receipts(unittest.TestCase):
    def setUp(self):
        self.r = dict(controller=receipt("b0", "m0", model="AMD Ryzen"), mist=receipt("b1", "m1"),
                      fog=receipt("b2", "m2", model="NVIDIA Jetson Nano Developer Kit"))

    def test_ok(self):
        self.assertTrue(guards.validate_receipts(self.r, ["mist", "fog"]))
        guards.check_expected_model(self.r["fog"], "Jetson Nano", "fog")

    def test_failures(self):
        cases = [("fog", dict(identity=dict(boot_sha="b0", machine_sha="m2", model="x"))),
                 ("fog", dict(identity=dict(boot_sha="b2", machine_sha="m0", model="x"))),
                 ("fog", dict(outputs={"low-1": {"a": 2}})), ("fog", dict(tc_shaping=["qdisc netem"])),
                 ("fog", dict(nonce="other-nonce-123456")), ("fog", dict(tc_available=False))]
        for site, patch in cases:
            with self.subTest(patch=patch):
                r = copy.deepcopy(self.r)
                r[site].update(patch)
                self.assertRaises(guards.GuardError, guards.validate_receipts, r, ["mist", "fog"])
        self.assertRaises(guards.GuardError, guards.check_expected_model, self.r["mist"], "Jetson", "mist")

    def test_live_identity(self):
        guards.check_live_identity(dict(identity=dict(boot_sha="b1", machine_sha="m1")), self.r["mist"], "mist")
        self.assertRaises(guards.GuardError, guards.check_live_identity,
                          dict(identity=dict(boot_sha="b0", machine_sha="m0")), self.r["mist"], "mist")
        self.assertRaises(guards.GuardError, guards.check_live_identity, dict(), self.r["mist"], "mist")

    def test_real_receipt_shape(self):
        rec = guards.receipt("x" * 16, "controller")
        self.assertEqual(set(rec["outputs"]), {"low-90521", "low-90522", "medium-90521", "medium-90522"})
        self.assertEqual(len(rec["identity"]["boot_sha"]), 64)
        self.assertNotIn(open("/proc/sys/kernel/random/boot_id").read().strip(), json.dumps(rec))


def inventory():
    return dict(schema="continuum-v2", controller=dict(host="ctl"),
                service_sites=[dict(name="mist", tier="mist", hardware_pattern="Raspberry Pi 4", transport="wifi",
                                    host="h1", ssh="s1", port=7100),
                               dict(name="fog", tier="fog", hardware_pattern="Jetson Nano", transport="ethernet",
                                    host="h2", ssh="s2", port=7100)],
                deciders=[dict(name="ctl", kind="heuristic", site="controller"),
                          dict(name="llm", kind="ollama", site="controller-gpu", model="qwen3.6:35b")],
                transport=dict(physical=True, emulation=None))


class Roles(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(roles.validate_inventory(inventory())["service"], ["mist", "fog"])
        legacy = roles.to_legacy_nodes(inventory())
        self.assertFalse(guards.scan_injection(legacy))

    def test_refusals(self):
        def bad(fn):
            inv = inventory()
            fn(inv)
            self.assertRaises(guards.GuardError, roles.validate_inventory, inv)
        bad(lambda i: i["service_sites"][0].update(host="ctl"))
        bad(lambda i: i["service_sites"][0].update(host="127.0.0.1"))
        bad(lambda i: i["service_sites"][0].update(name="cloud-luffyub"))
        bad(lambda i: i["service_sites"][0].update(ssh=None))
        bad(lambda i: i["service_sites"].append(dict(name="c", tier="cloud", hardware_pattern="x", transport="wan",
                                                     host="h3", ssh="s3")))
        bad(lambda i: i["service_sites"][1].update(emulated_rtt_ms=80))
        bad(lambda i: i.update(transport=dict(physical=True, emulation="netem")))
        bad(lambda i: i["deciders"].append(dict(name="r", kind="openai", site="api", api_key="sk-x")))


class Snapshots(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = generate(60, 7)
        cls.snaps = cls.data["snapshots"]

    def test_deterministic(self):
        self.assertEqual(digest(generate(60, 7)), digest(self.data))

    def test_balanced(self):
        wins = {}
        pos = {}
        for s in self.snaps:
            wins[score(s, oracle_label(s))["site"]] = wins.get(score(s, oracle_label(s))["site"], 0) + 1
            for x in s["sites"]:
                pos[(x["site"], x["label"])] = pos.get((x["site"], x["label"]), 0) + 1
        self.assertEqual(sorted(wins.values()), [20, 20, 20])
        self.assertEqual(set(pos.values()), {20})

    def test_prompt_has_no_tier_or_hidden_state(self):
        for s in self.snaps:
            for info in ("conventional", "temporal", "uncertainty"):
                text = render(s, info, S.uncertainty_hints(s)).lower()
                for word in ("mist", "fog", "cloud", "jetson", "raspberry", "hidden", "regime", "bursty", "calm"):
                    self.assertNotIn(word, text)
        self.assertNotIn("report age", render(self.snaps[0], "conventional"))
        self.assertIn("estimated queue now", render(self.snaps[0], "uncertainty", S.uncertainty_hints(self.snaps[0])))

    def test_parse(self):
        self.assertEqual(parse_choice('{"site": "b"}'), ("B", "ok"))
        self.assertEqual(parse_choice('{"site": "D"}')[1], "unknown_label")
        self.assertEqual(parse_choice('site B')[1], "invalid_json")
        self.assertEqual(parse_choice('{"node": "B"}')[1], "missing_site")

    def test_delay_costs(self):
        s = self.snaps[0]
        lab = oracle_label(s)
        self.assertEqual(regret(s, lab), 0.0)
        self.assertGreaterEqual(score(s, lab, 300)["end_to_end_ms"], 300)
        self.assertGreater(regret(s, lab, 300), 0)


class Strategies(unittest.TestCase):
    def test_causal(self):
        snaps = generate(30, 3)["snapshots"]
        for name, f in S.HEURISTICS.items():
            if name == "oracle":
                continue
            for s in snaps:
                t = copy.deepcopy(s)
                for x in t["sites"]:
                    x["hidden"] = dict(cpu_now=99.0, queue_now=50, traj=[(0.0, 99.0, 50)], regime="?")
                self.assertEqual(f(s)[0], f(t)[0], name)

    def test_fixed_fitted_on_train(self):
        table = S.fit_best_fixed(generate(30, 4)["snapshots"], per_class=True)
        self.assertTrue(set(table) <= {"low", "medium"})


class Transport(object):
    is_mock = True

    def __init__(self, reply=None, exc=None, chunks=None):
        self.reply, self.exc, self.chunks, self.calls = reply, exc, chunks, []

    def __call__(self, url, body, headers, timeout, stream=False):
        self.calls.append((url, body, headers))
        if self.exc:
            raise self.exc
        return (self.chunks or []), 0.01, self.reply, 0.02


class Deciders(unittest.TestCase):
    def test_ollama(self):
        t = Transport(dict(done=True, prompt_eval_count=300, eval_count=7, total_duration=9e7, load_duration=1e6),
                      chunks=['{"site"', ': "C"}'])
        r = deciders.OllamaBackend("m", url="http://x", transport=t).decide("p")
        self.assertEqual((r["label"], r["reason"], r["prompt_tokens"]), ("C", "ok", 300))
        self.assertEqual(t.calls[0][1]["format"]["properties"]["site"]["enum"], ["A", "B", "C"])
        r = deciders.OllamaBackend("m", url="http://x", transport=Transport(exc=OSError("timed out"))).decide("p")
        self.assertTrue(r["timeout"])
        self.assertIsNone(r["label"])

    def test_paid_api_refused_without_opt_in(self):
        for cls in (deciders.OpenAIBackend, deciders.AnthropicBackend):
            with mock.patch.dict(os.environ, {"K": "secret"}, clear=False):
                os.environ.pop("FRESHBIND_ALLOW_PAID_API", None)
                be = cls("m", key_env="K", allow_paid=True, budget_usd=1, price_in_per_mtok=1, price_out_per_mtok=1)
                self.assertRaises(deciders.PaidAPIDisabled, be.decide, "p")
                be = cls("m", key_env="K")
                with mock.patch.dict(os.environ, {"FRESHBIND_ALLOW_PAID_API": "1"}):
                    self.assertRaises(deciders.PaidAPIDisabled, be.decide, "p")

    def test_paid_api_mocks(self):
        t = Transport(dict(choices=[dict(message=dict(content='{"site":"A"}'))],
                           usage=dict(prompt_tokens=400, completion_tokens=6)))
        r = deciders.OpenAIBackend("m", key_env="NONE", transport=t, price_in_per_mtok=2.0,
                                   price_out_per_mtok=8.0).decide("p")
        self.assertEqual(r["label"], "A")
        self.assertAlmostEqual(r["cost_usd"], (400 * 2 + 6 * 8) / 1e6)
        self.assertEqual(t.calls[0][2]["Authorization"], "Bearer mock-key")
        t = Transport(dict(content=[dict(type="text", text='{"site":"B"}')], usage=dict(input_tokens=420, output_tokens=8)))
        r = deciders.AnthropicBackend("m", key_env="NONE", transport=t).decide("p")
        self.assertEqual((r["label"], r["prompt_tokens"]), ("B", 420))
        self.assertEqual(t.calls[0][2]["x-api-key"], "mock-key")


def nodes():
    out = []
    for name, cpu in (("mist", 30.0), ("fog", 10.0)):
        n = NodeView(name, rtt_ms=1.0, us_per_point=10.0)
        n.last_cpu, n.sample_ts, n.hist8 = cpu, time.time() - 1, [cpu]
        out.append(n)
    return out


class Live(unittest.TestCase):
    def test_paired_delay_same_choice_and_delay(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "decisions.jsonl")
            with open(p, "w") as f:
                f.write(json.dumps(dict(req_id="r1", decider=dict(wall_ms=120.0))) + "\n")
            pol = POLICIES["paired_delay"](paired_latency_file=p)
            base = POLICIES["last_value"]()
            req = dict(req_id="r1", params=dict(points=1300))
            t0 = time.perf_counter()
            node, det = pol.select(nodes(), time.time(), request=req)
            self.assertGreaterEqual((time.perf_counter() - t0) * 1e3, 115)
            self.assertEqual(node.name, base.select(nodes(), time.time(), request=req)[0].name)
            self.assertEqual(det["_decider"]["source"], "paired")
            self.assertEqual(pol.select(nodes(), time.time(), request=dict(req_id="zz"))[1]["_decider"]["source"],
                             "median_fallback")

    def test_resolve_paired(self):
        from freshbind.continuum.live import resolve_paired
        with tempfile.TemporaryDirectory() as d:
            for rid, arm, done in (("a1", "llm_t", True), ("a2", "pd", False), ("a3", "llm_t", False)):
                os.makedirs(os.path.join(d, rid))
                json.dump(dict(run=dict(arm=arm, block="B1", replicate=0)), open(os.path.join(d, rid, "run.json"), "w"))
                if done:
                    open(os.path.join(d, rid, "DONE"), "w").close()
            self.assertTrue(resolve_paired(os.path.join(d, "a2"), "llm_t").endswith("a1/decisions.jsonl"))

    def test_llm_v2_anonymised_and_fallback(self):
        pol = POLICIES["llm_v2"](backend=dict(kind="ollama", model="m", url="http://x"))
        seen = []

        def decide(prompt):
            seen.append(prompt)
            return deciders.DecisionResult(label="B" if len(seen) == 1 else None, reason="ok")
        pol.backend.decide = decide
        node1, det1 = pol.select(nodes(), time.time(), request=dict(req_id="r", deadline_ms=130, params=dict(points=1300)))
        node2, det2 = pol.select(nodes(), time.time(), request=dict(req_id="s", deadline_ms=130, params=dict(points=1300)))
        self.assertNotIn("mist", seen[0])
        self.assertNotIn("fog", seen[0])
        self.assertEqual(det1["_decider"]["perm"], [0, 1])
        self.assertEqual(node1.name, "fog")
        self.assertTrue(det2["_decider"]["fallback_used"])
        self.assertEqual(det2["_decider"]["perm"], [1, 0])


class Runner(unittest.TestCase):
    def test_order_and_injection(self):
        from experiments.continuum_v2 import runner
        m = dict(arms=dict(llm=dict(policy="llm_v2"), pd=dict(policy="paired_delay", policy_args=dict(paired_arm="llm"))),
                 explicit_order=[["B1", "llm"], ["B1", "pd"], ["B2", "pd"], ["B2", "llm"]])
        self.assertRaises(guards.GuardError, runner.order_paired, m)
        m["explicit_order"][2:] = [["B2", "llm"], ["B2", "pd"]]
        runner.order_paired(m)
        self.assertRaises(guards.GuardError, runner.check_matrix, dict(fixed=dict(extra_delay_ms=40)),
                          [dict(extra_delay_ms=40)])
        leak = dict(arms=dict(llm=dict(policy="llm_v2", policy_args=dict(backend=dict(kind="ollama", url="http://x")))))
        self.assertRaises(guards.GuardError, runner.check_matrix, leak, [])

    def test_collect_receipts_with_fake_ssh(self):
        from experiments.continuum_v2 import runner
        inv = inventory()

        def fake(cmd, **kw):
            site = cmd[-1].split("--role ")[1]
            return json.dumps(receipt("b-" + site, "m-" + site, model=dict(mist="Raspberry Pi 4 Model B",
                                                                            fog="Jetson Nano")[site],
                                      outputs=guards.reference_outputs(), nonce="n" * 16))
        recs = runner.collect_receipts(inv, "n" * 16, run=fake)
        recs["controller"]["apps_sha256"] = "abc"
        recs["controller"]["tc_shaping"], recs["controller"]["tc_available"] = [], True
        runner.check_receipts(inv, recs)


if __name__ == "__main__":
    unittest.main()
