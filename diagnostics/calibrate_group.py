#!/usr/bin/env python3
"""Fit on all v3 observations, freeze candidate, then validate on untouched-in-calibration 60350/51."""
import argparse,csv,json,math,sys
from pathlib import Path
import numpy as np
from scipy.optimize import linprog,minimize
import calibrate as c
ROOT=c.ROOT; OUT=ROOT/'results'/'calibration_v4'; OUT.mkdir(exist_ok=True)
KEYS=c.WEIGHT_KINDS; B=.18; TEST=(60350,60351)
def fit():
    rows=[json.loads(l) for l in (ROOT/'results/calibration/samples.jsonl').read_text().splitlines()]
    X=np.array([[r[k]*500/r['cpu_ns'] for k in KEYS] for r in rows]); kinds=sorted({r['kind'] for r in rows}); G=np.array([X[[r['kind']==g for r in rows]].mean(axis=0) for g in kinds])
    start=linprog(np.zeros(3),A_ub=np.vstack([G,-G]),b_ub=np.r_[np.full(len(G),1+B),np.full(len(G),B-1)],bounds=[(.002,None)]*3,method='highs')
    if not start.success:raise RuntimeError('group constraints infeasible')
    opt=minimize(lambda w:np.mean((X@w-1)**2),start.x,jac=lambda w:2*X.T@(X@w-1)/len(X),constraints=[{'type':'ineq','fun':lambda w:1+B-G@w},{'type':'ineq','fun':lambda w:G@w-(1-B)}],bounds=[(.002,None)]*3,method='SLSQP',options={'ftol':1e-12})
    if not opt.success:raise RuntimeError(opt.message)
    w=[max(1,round(float(x)*500)) for x in opt.x]; report=dict(version=c.VERSION,fit='group mean ratio constrained relative-error least squares, no intercept; training target ±18% before integer rounding',weights=dict(zip(KEYS,w)),train_seeds=list(range(60344,60350)),validation_seeds=TEST,thresholds=c.THRESHOLDS,train=c.score(rows,w));(OUT/'candidate.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
def validate():
    report=json.loads((OUT/'candidate.json').read_text());w=[report['weights'][k] for k in KEYS];rows=[]
    # Use exact v3 workloads, swapping only the frozen input-state file.
    old=c.workloads
    # The v3 loader gets its state file from ROOT; provide equivalent workload function via source parameter in v3.
    c.STATE_FILE=ROOT/'results/calibration_states_v4.json'
    with (OUT/'samples.jsonl').open('w') as f:
        for seed in TEST:
            for kind,name,fn in old(seed):
                r=c.sample(kind,'validation',seed,name,fn);rows.append(r);print(seed,kind,name,r['cpu_ns'],flush=True);f.write(json.dumps(r)+'\n');f.flush()
    if len(rows)!=34:raise RuntimeError(f'expected 34 samples, got {len(rows)}')
    report['validation']=c.score(rows,w);report['passed']=all(report['validation'][k]<=v for k,v in c.THRESHOLDS.items());(OUT/'calibration.json').write_text(json.dumps(report,indent=2))
    with (OUT/'samples.csv').open('w') as f:
        wr=csv.DictWriter(f,fieldnames=list(rows[0]));wr.writeheader();wr.writerows(rows)
    print(json.dumps(report,indent=2),flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('stage',choices=['fit','validate']);a=p.parse_args();(fit if a.stage=='fit' else validate)()
