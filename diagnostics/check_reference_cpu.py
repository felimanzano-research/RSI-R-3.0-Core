#!/usr/bin/env python3
"""Reexecute the two frozen w=4 calibration workloads, without refitting."""
import json,sys,time,os,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'rsi_r_2'))
from resource_meter import Ledger,scope,WEIGHT_KINDS
from task_families import make_bank
from policy import ANCESTOR,OCCAM_SEMANTIC_POLICY
from tasks import evaluate
cal=json.loads((ROOT/'results/calibration_v4/calibration.json').read_text());weights=[cal['weights'][k] for k in WEIGHT_KINDS]
old=[json.loads(l) for l in (ROOT/'results/calibration_v4/samples.jsonl').read_text().splitlines()];out=[]
b=make_bank('F0-cal:60350',count=6,width=4)
for name,policy in [('ancestor',ANCESTOR),('occam',OCCAM_SEMANTIC_POLICY)]:
    prev=next(r for r in old if r['seed']==60350 and r['name']==f'bank-w4-{name}')
    with scope(Ledger(weights)) as ledger:
        t=time.process_time_ns();evaluate(policy,b,budget=500,anytime_refine_budget=80,record_traces=False);dt=time.process_time_ns()-t
    s=ledger.snapshot();row=dict(name=name,old_cpu_ns=prev['cpu_ns'],cpu_ns=dt,**s,counter_parity=all(s[k]==prev[k] for k in WEIGHT_KINDS),old_ratio=sum(prev[k]*w for k,w in zip(WEIGHT_KINDS,weights))/prev['cpu_ns'],new_ratio=s['U']/dt);out.append(row)
report=dict(affinity=sorted(os.sched_getaffinity(0)),cpu_model=next(l.split(':',1)[1].strip() for l in Path('/proc/cpuinfo').read_text().splitlines() if l.startswith('model name')),python=sys.version,rows=out)
(ROOT/'results_F1_checks/reference_cpu.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
