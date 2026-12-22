"""Simulated fixtures only. No network, SSH or hardware."""
import json
from pathlib import Path
import tempfile
import unittest
from experiments.medium_routes import screen as sc


def dump(path, data):
    path.write_text(json.dumps(data))


def lines(path, rows):
    path.write_text(''.join(json.dumps(x)+'\n' for x in rows))


def simulate(folder, order, blocks):
    dump(folder/'order.json',[r['run_id'] for r in order])
    inv = dict(controller_host='127.0.0.1', nodes=[
        dict(name=n,host='127.0.0.1',port=7100+i,emulated_rtt_ms=80 if i==2 else 0)
        for i,n in enumerate(sc.NODES)])
    for idx,r in enumerate(order):
        d = folder/r['run_id']
        d.mkdir()
        dump(d/'run.json',dict(run=r, order_index=idx))
        sc.campaign.execute(r, inv, str(d), dry=True)
        plan = sc.read(d/'plan.json')
        plan['t0'] += 600*idx
        dump(d/'plan.json',plan)
        req,dec = [],[]
        for a in blocks[r['block']][1]:
            n = r['fixed_node']
            t = plan['t0']+r['warmup_s']+a['offset_s']
            ms = [80,210,100][sc.NODES.index(n)]
            req.append(dict(a,ok=True,node=n,t_gen=t,t_reply=t+ms/1000,e2e_mono_ms=ms))
            dec.append(dict(req_id=a['req_id'],ok=True,node=n,refresh={'asked':False},
                            exec_mono_ms=ms-5,t_exec_start=t+.002,t_worker_recv=t+.001))
        lines(d/'requests.jsonl',req)
        lines(d/'decisions.jsonl',dec)
        sc.campaign.write_manifest(str(d))
        (d/'DONE').touch()


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.order,cls.blocks,cls.digests = sc.traces(True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        simulate(self.folder, self.order,self.blocks)
        self.first = self.folder/self.order[0]['run_id']

    def result(self):
        return sc.analyze(self.folder,self.order,self.blocks)

    def edit(self, key, val):
        path = self.first/'requests.jsonl'
        rows = list(sc.keyed(path).values())
        rows[0][key] = val
        lines(path,rows)
        sc.campaign.write_manifest(str(self.first))

    def test_design_and_full_dominance(self):
        order,blocks,d = sc.traces(False)
        self.assertEqual(d,sc.read(sc.HERE/'expected.json')['main'])
        self.assertEqual(self.digests,sc.read(sc.HERE/'expected.json')['smoke'])
        with tempfile.TemporaryDirectory() as tmp:
            simulate(Path(tmp),order,blocks)
            r = sc.analyze(Path(tmp),order,blocks)
            self.assertEqual(r['blocks'],6)
            self.assertEqual(r['G_equal_weight_ms'],0)
            self.assertEqual(sum(g['all']['wins'][sc.PI] for g in r['paired'].values()),1794)

    def test_crossover_and_ties(self):
        r = sc.metrics([dict(zip(sc.NODES,row)) for row in [(1,2,4),(4,2,1),(2,2,2)]])
        self.assertAlmostEqual(r['G_ms'],2/3)
        self.assertEqual(r['ties'],1)

    def test_task_seed_drift(self):
        self.edit('params',dict(points=5100,window=48,seed=-1))
        with self.assertRaisesRegex(ValueError,'Plan mismatch'):
            self.result()

    def test_unavailable(self):
        self.edit('ok',False)
        r = self.result()
        self.assertIsNone(r['G_equal_weight_ms'])
        self.assertEqual(r['paired']['S85190']['all']['n'],58)
        self.assertEqual(r['routes']['S85190']['fog-jetson']['deadline_misses'],1)

    def test_wrong_worker(self):
        self.edit('node','wrong')
        with self.assertRaisesRegex(ValueError,'Reply mismatch'):
            self.result()

    def test_bad_manifest(self):
        (self.first/'requests.jsonl').write_text('')
        with self.assertRaisesRegex(ValueError,'manifest'):
            self.result()

    def test_missing_run(self):
        (self.first/'run.json').unlink()
        with self.assertRaisesRegex(ValueError,'Run set'):
            self.result()

    def test_probe(self):
        path = self.first/'decisions.jsonl'
        rows = list(sc.keyed(path).values())
        rows[0]['refresh']['asked'] = True
        lines(path,rows)
        sc.campaign.write_manifest(str(self.first))
        with self.assertRaisesRegex(ValueError,'Route or probe'):
            self.result()


if __name__ == '__main__':
    unittest.main()
