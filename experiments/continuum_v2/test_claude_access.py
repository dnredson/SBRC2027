"""Local tests only. No credentials or provider traffic required."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from freshbind.continuum import deciders, key_store as store


DUMMY = "sk-ant-fake-test-placeholder"
OPT = "FRESHBIND_ALLOW_PAID_API"


def backend(transport, budget=0.01):
    return deciders.AnthropicBackend("claude-haiku-5-5", key_env=store.ENV,
                                     transport=transport, allow_paid=True, budget_usd=budget,
                                     price_in_per_mtok=0.1, price_out_per_mtok=0.5, max_output_tokens=64)


class TestAccess(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = patch.dict(os.environ, {"HOME":home.name, OPT:"1"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(store.ENV, None)

    def cli(self, *args):
        r = subprocess.run([sys.executable, "-m", "experiments.continuum_v2.claude_access"] + list(args),
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertNotIn(DUMMY.encode(), r.stdout + r.stderr)
        return r.returncode

    def test_persist_across_processes(self):
        self.assertEqual(self.cli("check"), 2)
        os.environ[store.ENV] = DUMMY
        self.assertEqual(self.cli("save"), 0)
        os.environ.pop(store.ENV)
        self.assertEqual(self.cli("check"), 0)
        self.assertEqual(store.load_file(), DUMMY)
        path = store.location()
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)

    def test_rotation(self):
        store.save(DUMMY)
        with self.assertRaises(store.KeyProblem):
            store.save(DUMMY+"2")
        self.assertEqual(store.load_file(), DUMMY)
        store.save(DUMMY+"2", replace=True)
        self.assertEqual(store.load_file(), DUMMY+"2")

    def test_refuse_insecure_permissions(self):
        store.save(DUMMY)
        path = store.location()
        path.chmod(0o644)
        self.assertRaises(store.KeyProblem, store.load_file)
        path.chmod(0o600)
        path.parent.chmod(0o755)
        self.assertRaises(store.KeyProblem, store.load_file)

    def test_refuse_links(self):
        store.save(DUMMY)
        p = store.location()
        other = p.with_name("other")
        os.link(str(p), str(other))
        self.assertRaises(store.KeyProblem, store.load_file)
        p.unlink()
        p.symlink_to(other)
        self.assertRaises(OSError, store.load_file)

    def test_credential_format(self):
        for token in ("", DUMMY+"\nexport A=B", "export KEY="+DUMMY, DUMMY+" ", "x"*5000):
            self.assertRaises(store.KeyProblem, store.save, token)

    def test_mock_never_needs_a_key(self):
        self.assertEqual(self.cli("mock"), 0)

    def test_gates_before_read(self):
        os.environ.pop(OPT)
        with patch.object(store, "load_file", side_effect=AssertionError("unexpected key read")):
            self.assertRaises(deciders.PaidAPIDisabled, backend(None).decide, "test")
        self.assertEqual(self.cli("probe", "--live"), 2)

    def test_adapter(self):
        store.save(DUMMY)
        seen = []
        def transport(url, body, headers, timeout, stream):
            seen.append((url,body,headers))
            return [],None,dict(content=[dict(type="text",text='{"site":"B"}')],
                                usage=dict(input_tokens=5,output_tokens=7)),0.1
        be = backend(transport)
        result = be.decide("abc")
        self.assertEqual(result["label"], "B")
        self.assertEqual(seen[0][2]["x-api-key"], DUMMY)
        self.assertNotIn("temperature", seen[0][1])
        self.assertEqual(seen[0][1]["thinking"]["type"], "disabled")
        self.assertNotIn(DUMMY, json.dumps([be.describe(), result]))
        os.environ[store.ENV] = DUMMY+"2"
        be.decide("abc")
        self.assertEqual(seen[1][2]["x-api-key"], DUMMY+"2")

    def test_reservation_failure_redacted(self):
        store.save(DUMMY)
        def fail(*args):
            raise TimeoutError(DUMMY)
        be = backend(fail, budget=0.0001)
        result = be.decide("x")
        self.assertTrue(result["timeout"])
        self.assertNotIn(DUMMY,json.dumps(result))
        self.assertRaises(deciders.PaidAPIDisabled, be.decide, "x")
        self.assertRaises(deciders.PaidAPIDisabled, backend(fail, budget=0.000001).decide, "x")

    def test_redirect_blocked(self):
        self.assertIsNone(deciders._NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.org"))


if __name__ == "__main__":
    unittest.main()
