"""Offline held-last-value analysis; no third-party dependencies."""
import argparse
import bisect
import csv
import math
import statistics
from pathlib import Path

def quantile(values,p):
    v=sorted(values)
    return v[math.ceil(p*len(v))-1]

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('directory',type=Path)
    a=parser.parse_args()
    fields=['profile','period_s','phase_s','n','mean_cpu_pct','mean_abs_step_pp',
            'max_window_s','mean_age_s','mae_pp','rmse_pp','bias_pp','p95_abs_pp']
    with (a.directory/'summary.csv').open('w',newline='') as out:
        writer=csv.DictWriter(out,fieldnames=fields)
        writer.writeheader()
        for profile in ['stable','periodic','burst','random']:
            with (a.directory/(profile+'.csv')).open() as f:
                rows=list(csv.DictReader(f))
            t=[float(r['elapsed_s']) for r in rows]
            u=[float(r['cpu_pct']) for r in rows]
            if not all(math.isfinite(x) for x in u):
                raise ValueError('Nonfinite CPU sample: '+profile)
            for period in [1,5,15,30]:
                for phase in [0,period/4,period/2,3*period/4]:
                    ages=[]; errors=[]
                    for j,now in enumerate(t):
                        if now<30: continue
                        scheduled=phase+math.floor((now-phase)/period)*period
                        i=bisect.bisect_right(t,scheduled)-1
                        if i<0: continue
                        ages.append(now-t[i])
                        errors.append(u[j]-u[i])
                    if not errors: continue
                    absolute=list(map(abs,errors))
                    writer.writerow(dict(profile=profile,period_s=period,phase_s=phase,n=len(errors),
                        mean_cpu_pct=statistics.mean(u),
                        mean_abs_step_pp=statistics.mean(abs(x-y) for x,y in zip(u,u[1:])),
                        max_window_s=max(float(r['window_s']) for r in rows),
                        mean_age_s=statistics.mean(ages),mae_pp=statistics.mean(absolute),
                        rmse_pp=math.sqrt(statistics.mean(x*x for x in errors)),
                        bias_pp=statistics.mean(errors),p95_abs_pp=quantile(absolute,.95)))
    print(a.directory/'summary.csv')

if __name__=='__main__':
    main()
