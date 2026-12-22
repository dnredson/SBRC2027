"""Check the task seeds of the earlier low-demand fixed-route diagnostic, read only."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from freshbind.testbed.reqgen import make_trace

def main():
    archive = ROOT/'data/fixed-routes/freshbind-fixed-routes-raw.tar.gz'
    if sha256(archive.read_bytes()).hexdigest() != '3b7cad877f0dc4878051cafac2ba0bd13afe0a7e76591c999ef8e14a5ac090ef':
        raise ValueError('Archive mismatch')
    with tarfile.open(archive, 'r:gz') as tf:
        data = {f.name:tf.extractfile(f).read() for f in tf if f.isfile() and
                f.name.startswith('fixed-routes/campaign/') and f.name.endswith(('/run.json','/requests.jsonl'))}
    counts = Counter()
    paired = {}
    for name in sorted(data):
        if not name.endswith('/run.json'):
            continue
        r = json.loads(data[name])['run']
        seed = r['exo_seed']
        path = ROOT/'analysis/fixed-routes/registered'/('seed-%d' % seed)/'arrivals.json'
        reg = json.loads(path.read_bytes())
        actual = [json.loads(line) for line in data[name[:-8]+'requests.jsonl'].splitlines() if line.strip()]
        observed = {q['req_id']:q for q in actual}
        args = dict(deadlines={'low':130},arrivals='periodic')
        from_int = make_trace(1.0,300,'low',seed,**args)
        from_float = make_trace(1.0,300.0,'low',seed,**args)
        if reg != from_int or len(actual) != 299 or len(observed) != 299 or len(from_float) != 299:
            raise ValueError('Unexpected registration or request count')
        for planned, regenerated in zip(reg,from_float):
            key = (seed,planned['req_id'])
            q = observed[key[1]]
            payload = {k:q[k] for k in planned}
            counts['requests'] += 1
            counts['different_task_seed'] += int(payload['params']['seed'] != planned['params']['seed'])
            counts['matches_float'] += int(payload == regenerated)
            patched = dict(planned, params=dict(planned['params'],seed=payload['params']['seed']))
            counts['other_fields_match'] += int(payload == patched)
            if paired.setdefault(key,payload) != payload:
                raise ValueError('Within-block mismatch')
        counts['runs'] += 1
    if counts['runs'] != 16 or len(paired) != 1196:
        raise ValueError('Missing runs')
    print(json.dumps(dict(counts,matched_ids=len(paired)),sort_keys=True))


if __name__ == '__main__':
    main()
