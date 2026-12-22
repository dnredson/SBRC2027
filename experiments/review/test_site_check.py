"""Synthetic validation fixtures only. No network or benchmark."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from experiments.review import site_check as guard


class Check(unittest.TestCase):
    def setUp(self):
        self.names = ['mist-ros','fog-jetson','site-c']
        self.inv = dict(controller_host='control', nodes=[
            dict(name=n, ssh=n, host=n, slots=1, rtt_ms=2.0) for n in self.names])
        self.matrix = dict(fixed=dict(policy='fixed', rate=1, exo_seed=99, interval_s=30),
                           blocks=[dict(name='test', factors=dict(fixed_node=self.names[:],
                                                                  demand=['low','medium']))])
        c = dict(kernel_tag='0'*64, nonce='example', outputs=dict(x=1), apps_sha256='test')
        self.records = {'controller':c}
        for i, name in enumerate(self.names, 1):
            self.records[name] = dict(c, kernel_tag=str(i)*64)
        stub = patch.object(guard, 'receipt', return_value=deepcopy(c))
        stub.start()
        self.addCleanup(stub.stop)

    def verify(self):
        return guard.validate(self.inv, self.matrix, self.records)

    def test_paired(self):
        self.assertEqual(self.verify(), 6)

    def test_edges(self):
        self.inv['nodes'].pop()
        self.matrix['blocks'][0]['factors']['fixed_node'].pop()
        del self.records['site-c']
        self.assertEqual(self.verify(), 4)

    def test_injection(self):
        for key in ('emulated_rtt_ms','telemetry_delay_ms','extra_delay_ms',
                    'probe_delay_ms','decision_delay_s','loss'):
            with self.subTest(key=key), patch.dict(self.matrix['fixed'], {key:1}):
                self.assertRaises(ValueError,self.verify)
        self.inv['nodes'][2]['emulated_rtt_ms'] = 80
        self.assertRaises(ValueError,self.verify)

    def test_fallback(self):
        self.inv['nodes'][2]['ssh'] = None
        self.assertRaises(ValueError,self.verify)

    def test_shared_kernel(self):
        self.records['site-c']['kernel_tag'] = '0'*64
        self.assertRaises(ValueError,self.verify)

    def test_output(self):
        self.records['site-c']['outputs'] = dict(x=0)
        self.assertRaises(ValueError,self.verify)

    def test_missing_route(self):
        self.matrix['blocks'][0]['factors']['fixed_node'].pop()
        self.assertRaises(ValueError,self.verify)

    def test_old_name(self):
        self.inv['nodes'][2]['name'] = 'cloud-luffyub'
        self.assertRaises(ValueError,self.verify)

    def test_unpaired(self):
        self.matrix['blocks'][0]['factors'] = dict(arm=self.names[:], demand=['medium'])
        self.matrix['arms'] = {n:dict(fixed_node=n,exo_seed=i) for i,n in enumerate(self.names)}
        self.assertRaises(ValueError,self.verify)


if __name__ == '__main__':
    unittest.main()
