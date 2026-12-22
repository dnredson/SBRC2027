"""No real credentials, external servers or paid calls."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from freshbind.testbed import campaign
from freshbind.testbed import claude_decider as api

FAKE = "fake-not-a-secret-xy"
GOOD = dict(content=[dict(type="thinking", thinking="ignored"),
                     dict(type="text", text='{"node":"N1"}')],
            usage=dict(input_tokens=32, output_tokens=4), stop_reason="end_turn", model=api.MODEL)


class TestClaude(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {api.KEY:FAKE})
        env.start()
        self.addCleanup(env.stop)
        self.nodes = [api.NodeView("local-pi"),api.NodeView("private-host")]
        for n in self.nodes:
            n.last_cpu, n.interval, n.sample_ts, n.hist8 = 42, 5, 90, [41,42]
            n.local = {"d120":[1,2,3,4,5,6,7]}
        self.policy = api.ClaudeDecider(claude_max_calls=1)

    def choose(self, policy=None):
        return (policy or self.policy).select(self.nodes, 100, request={
            "req_id":"sensitive-id", "unused":"private-payload", "params":{"points":1300}})[1]["_decider"]

    def test_key_and_limits_required(self):
        with self.assertRaises(ValueError):
            api.ClaudeDecider()
        with self.assertRaises(ValueError):
            api.ClaudeDecider(claude_max_calls=1,llm_url="https://example.test")
        with patch.dict(os.environ, {api.KEY:"", "ANTHROPIC_API_KEY":FAKE}):
            with self.assertRaises(ValueError):
                api.ClaudeDecider(claude_max_calls=1)

    def test_fixed_https_contract(self):
        with patch.object(api.http.client,"HTTPSConnection") as client:
            conn = client.return_value
            conn.getresponse.return_value.status = 200
            conn.getresponse.return_value.read.return_value = json.dumps(GOOD).encode()
            info = self.choose()
            client.assert_called_once_with("api.anthropic.com",timeout=15)
            args, kwargs = conn.request.call_args
            self.assertEqual(args[:2],("POST","/v1/messages"))
            self.assertEqual(kwargs["headers"]["x-api-key"], FAKE)
            for value in (FAKE, "sensitive-id", "private-payload", "local-pi", "private-host"):
                self.assertNotIn(value, args[2].decode())
            self.assertNotIn(FAKE, json.dumps([info,self.policy.provenance()]))
            self.assertEqual(info["choice_id"],"N1")
            self.assertEqual(info["eval_tokens"],4)
            self.assertFalse(info["fallback_used"])

    def test_same_prompt(self):
        for mode in ("conventional","temporal","uncertainty"):
            local = api.PairedOllama(llm_info=mode)
            cloud = api.ClaudeDecider(llm_info=mode,claude_max_calls=1)
            with patch.object(local.local,"ask",return_value=('{"node":"N1"}',dict(wall_ms=2))), \
                 patch.object(api,"post",return_value=(200,GOOD)):
                left, right = self.choose(local), self.choose(cloud)
            self.assertFalse(left["fallback_used"] or right["fallback_used"])
            self.assertEqual(left["prompt_sha256"],right["prompt_sha256"])

    def test_failures_no_retry_or_disclosure(self):
        for status in (301,401,403,429,529):
            with patch.object(api,"post",return_value=(status,{"message":FAKE})) as send:
                info = self.choose(api.ClaudeDecider(claude_max_calls=1))
                self.assertTrue(info["fallback_used"])
                self.assertEqual(info["http_status"],status)
                self.assertNotIn(FAKE, json.dumps(info))
                self.assertEqual(send.call_count,1)

    def test_timeout_and_limit(self):
        with patch.object(api,"post",side_effect=TimeoutError(FAKE)) as send:
            first, second = self.choose(), self.choose()
            self.assertNotIn(FAKE, json.dumps(first))
            self.assertEqual(first["error"],"timeout")
            self.assertEqual(second["error"],"call_limit")
            self.assertEqual(send.call_count,1)

    def test_concurrent_calls(self):
        with patch.object(api,"post",return_value=(200,GOOD)) as send, ThreadPoolExecutor(8) as pool:
            results = list(pool.map(lambda _:self.choose(),range(20)))
            self.assertEqual(send.call_count,1)
            self.assertEqual(sum(r["fallback_used"] for r in results),19)

    def test_invalid_output(self):
        for ans in ('bad', '{"node":"N0"}', '{"node":"N1","node":"N2"}',
                    '{"node":"N1","extra":0}', '[["node","N1"]]'):
            with patch.object(api,"post",return_value=(200,dict(GOOD,content=[dict(type="text",text=ans)]))):
                self.assertTrue(self.choose(api.ClaudeDecider(claude_max_calls=1))["fallback_used"])
        with patch.object(api,"post",return_value=(200,dict(GOOD,stop_reason="max_tokens"))):
            self.assertTrue(self.choose()["fallback_used"])

    def test_controller_dispatch(self):
        import socket
        from types import SimpleNamespace
        from unittest.mock import Mock
        from freshbind.testbed import controller as ctl
        state = ctl.State([dict(name=n.name,host="localhost",port=12345) for n in self.nodes],0.5)
        server = SimpleNamespace(state=state, policy=self.policy, compensate_delay=False, decision_delay=0,
                                 task_timeout=1, decisions=Mock())
        left, right = socket.socketpair()
        with left, right, patch.object(api,"post",return_value=(200,GOOD)), \
             patch.object(ctl,"send_request",return_value={"ok":True}) as dispatch:
            left.sendall(ctl.encode(dict(req_id=1,task="agri_ts",params={"points":1300})))
            ctl.RequestHandler(right, ("localhost", 1), server)
            response = ctl.read_request(left)
            self.assertTrue(response["ok"])
            self.assertEqual(dispatch.call_count,1)
            record = server.decisions.write.call_args[0][0]
            self.assertGreaterEqual(record["decision_compute_mono_ms"],0)
            self.assertFalse(record["decider"]["fallback_used"])
            self.assertNotIn(FAKE,json.dumps(record))
            self.assertTrue(all(n.inflight == 0 for n in state.nodes))

    def test_matrix_approval(self):
        run = dict(policy="claude",claude_max_calls=1)
        for limit, key in [(1,FAKE),(2,"")]:
            with self.assertRaises(ValueError):
                campaign.check_claude([run,run],dict(nodes=[]),limit,key,False)
        campaign.check_claude([run,run],dict(nodes=[]),2,FAKE,False)
        with self.assertRaises(ValueError):
            campaign.check_claude([run],dict(nodes=[dict(telemetry_delay_ms=40)]),2,FAKE,False)

    def test_dry_run(self):
        run = dict(policy="claude",claude_max_calls=1,run_id="test",interval_s=30,duration_s=1,
                   rate=1,demand="low",replicate=0,llm_info="temporal")
        inv = dict(controller_host="localhost",nodes=[dict(name="edge",host="localhost",port=12345)])
        with tempfile.TemporaryDirectory() as out:
            campaign.execute(run,inv,out,dry=True,claude_key=FAKE)
            for path in Path(out).glob("*.json"):
                self.assertNotIn(FAKE,path.read_text())
            cmd = dict(json.loads((Path(out)/"plan.json").read_text())["plan"])["controller"]
            self.assertIn("--claude-max-calls",cmd)

    def test_subprocess_isolation(self):
        with tempfile.TemporaryDirectory() as out, patch.object(campaign.subprocess,"Popen") as popen:
            proc = campaign.Proc(["worker"],os.path.join(out,"worker"))
            proc.log.close()
            self.assertNotIn(api.KEY,popen.call_args[1]["env"])
            proc = campaign.Proc(["controller"],os.path.join(out,"controller"),claude_key=FAKE)
            proc.log.close()
            self.assertEqual(popen.call_args[1]["env"][api.KEY],FAKE)
            self.assertNotIn(FAKE,repr(proc.cmd))


if __name__ == "__main__":
    unittest.main()
