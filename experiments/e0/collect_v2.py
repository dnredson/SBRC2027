"""E0.2 replication collector; Linux, standard library."""
import argparse, csv, json, multiprocessing as mp, random, time, os, platform, subprocess
from pathlib import Path
from collect import cpu, temp, burn

def schedule(profile, seconds, rng):
    out=[]
    remaining=seconds
    while remaining:
        if profile=='stable': block=[(.5,remaining)]
        elif profile=='periodic':
            # Fixed half-period for this run, initialized outside loop
            block=[(.2,half),(.8,half)]
        elif profile=='burst':
            d=rng.randint(2,7); block=[(1.,d),(1/3,3*d)]
        else:
            d=rng.randint(2,9); levels=[.1,.3,.7,.9]; rng.shuffle(levels)
            block=[(v,d) for v in levels]
        length=sum(d for _,d in block)
        if length>remaining: block=[(.5,remaining)]; length=remaining
        for v,d in block: out.extend([v]*d)
        remaining-=length
    shift=rng.randrange(seconds)
    return out[shift:]+out[:shift]

def freq(cores):
    values=[]
    for c in cores:
        try: values.append(int(Path(f'/sys/devices/system/cpu/cpu{c}/cpufreq/scaling_cur_freq').read_text()))
        except (OSError,ValueError): values.append(None)
    return values

def throttled():
    try:
        return subprocess.check_output(['vcgencmd','get_throttled'],text=True,timeout=1).strip()
    except (OSError,subprocess.SubprocessError): return None

def main():
    global half
    p=argparse.ArgumentParser()
    p.add_argument('--seconds',type=int,default=600)
    p.add_argument('--warmup',type=int,default=60)
    p.add_argument('--seed',type=int,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    if a.seconds<1 or a.warmup<0: p.error('invalid duration')
    a.output.mkdir(parents=True,exist_ok=False)
    rng=random.Random(a.seed)
    half=rng.choice([3,7,11,13,17])
    profiles=['stable','periodic','burst','random']; rng.shuffle(profiles)
    schedules={x:schedule(x,a.seconds,rng) for x in profiles}
    cores=sorted(os.sched_getaffinity(0))
    meta=dict(seed=a.seed,seconds=a.seconds,warmup=a.warmup,order=profiles,cores=cores,
              platform=platform.platform(),host=platform.node(),python=platform.python_version(),
              sample_period_s=.25,periodic_half_period_s=half,schedules=schedules,
              started_unix=time.time(),throttled_initial=throttled())
    (a.output/'metadata.json').write_text(json.dumps(meta,indent=2))
    duty=mp.Value('d',0.); stop=mp.Event()
    workers=[mp.Process(target=burn,args=(c,duty,stop)) for c in cores]
    try:
        for w in workers: w.start()
        for profile in profiles:
            print(profile,flush=True)
            duty.value=.5; time.sleep(a.warmup)
            with (a.output/(profile+'.csv')).open('w',newline='') as f:
                writer=csv.writer(f)
                writer.writerow(['elapsed_s','unix_s','cpu_pct','target_pct','window_s','temperature_c','freq_khz_json'])
                duty.value=schedules[profile][0]
                previous=cpu(); start=last=time.monotonic()
                for k in range(1,a.seconds*4+1):
                    time.sleep(max(0,start+k*.25-time.monotonic()))
                    now=time.monotonic(); current=cpu()
                    delta=current[0]-previous[0]
                    value=100*(1-(current[1]-previous[1])/delta) if delta>0 else float('nan')
                    writer.writerow([now-start,time.time(),value,100*duty.value,now-last,temp(),json.dumps(freq(cores))])
                    previous,last=current,now
                    duty.value=schedules[profile][min(int(now-start),a.seconds-1)]
            duty.value=0
            meta.setdefault('throttled_after_profile',{})[profile]=throttled()
            (a.output/'metadata.json').write_text(json.dumps(meta,indent=2))
    finally:
        stop.set()
        for w in workers:
            if w.pid is not None:
                w.join(2)
                if w.is_alive(): w.terminate(); w.join()
if __name__=='__main__': main()
