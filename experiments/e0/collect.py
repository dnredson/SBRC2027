"""Controlled single-node Linux telemetry pilot."""
import argparse
import csv
import json
import multiprocessing as mp
import os
import platform
import random
import time
from pathlib import Path

def cpu():
    with open('/proc/stat') as f:
        v = list(map(int, f.readline().split()[1:9]))
    return sum(v), v[3]+v[4]

def temp():
    try:
        return int(Path('/sys/class/thermal/thermal_zone0/temp').read_text())/1000
    except (OSError, ValueError):
        return None

def burn(core, duty, stop):
    if hasattr(os, 'sched_setaffinity'):
        os.sched_setaffinity(0, {core})
    while not stop.is_set():
        start = time.monotonic()
        end = start + 0.05*duty.value
        while time.monotonic() < end:
            pass
        stop.wait(max(0, start+0.05-time.monotonic()))

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--seconds', type=int, default=1200)
    p.add_argument('--warmup', type=int, default=60)
    p.add_argument('--seed', type=int, default=42)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    if a.seconds < 1 or a.warmup < 0:
        p.error('invalid duration')
    a.output.mkdir(parents=True, exist_ok=False)
    rng = random.Random(a.seed)
    profiles = ['stable','periodic','burst','random']
    rng.shuffle(profiles)
    cores = sorted(os.sched_getaffinity(0))
    meta = dict(seed=a.seed, seconds=a.seconds, warmup=a.warmup, order=profiles,
                cores=cores, platform=platform.platform(), host=platform.node(),
                python=platform.python_version(), sample_period_s=0.25,
                started_unix=time.time(), cpuinfo=Path('/proc/cpuinfo').read_text())
    (a.output/'metadata.json').write_text(json.dumps(meta, indent=2))
    duty = mp.Value('d', 0.0)
    stop = mp.Event()
    workers = [mp.Process(target=burn,args=(c,duty,stop)) for c in cores]
    try:
        for w in workers: w.start()
        for profile in profiles:
            print(profile, flush=True)
            duty.value = 0.5
            time.sleep(a.warmup)
            slots=[]
            for _ in range((a.seconds+19)//20):
                block=[.1,.3,.7,.9]
                rng.shuffle(block)
                slots.extend(block)
            def target(t):
                if profile=='stable': return .5
                if profile=='periodic': return .2 if int(t/5)%2==0 else .8
                if profile=='burst': return 1.0 if t%20<5 else 1/3
                return slots[min(int(t/5),len(slots)-1)]
            with (a.output/(profile+'.csv')).open('w',newline='') as f:
                writer=csv.writer(f)
                writer.writerow(['elapsed_s','unix_s','cpu_pct','target_pct','window_s','temperature_c'])
                duty.value=target(0)
                previous=cpu()
                start=time.monotonic()
                last=start
                for k in range(1,a.seconds*4+1):
                    time.sleep(max(0,start+k*.25-time.monotonic()))
                    now=time.monotonic()
                    current=cpu()
                    delta=current[0]-previous[0]
                    value=100*(1-(current[1]-previous[1])/delta) if delta>0 else float('nan')
                    writer.writerow([now-start,time.time(),value,100*duty.value,now-last,temp()])
                    previous,last=current,now
                    duty.value=target(now-start)
                f.flush()
            duty.value=0
    finally:
        stop.set()
        for w in workers:
            if w.pid is not None:
                w.join(2)
                if w.is_alive(): w.terminate(); w.join()

if __name__=='__main__':
    main()
