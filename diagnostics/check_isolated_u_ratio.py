#!/usr/bin/env python3
"""Isolated diagnostic only; not a new evolutionary campaign."""
import argparse,gzip,hashlib,json,os,statistics,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'rsi_r_2'))
from resource_meter import Ledger,scope,WEIGHT_KINDS,VERSION
from core import tuples
from policy import Policy,ANCESTOR
from stitch import DualLibrary
from rsi import RSIConfig,evolve_generation
from task_families import banks,make_bank
from tasks import evaluate
JOBS=(('A_R21_no_stitch',60332,1),('A_R21_no_stitch',60332,10),('H_E1_no_stitch',60332,2),('H_E1_no_stitch',60332,10),('H_E1_no_stitch',60342,19))
def load(arm,seed):
    with gzip.open(ROOT/'results_AH_metered'/arm/str(seed)/'campaign.json.gz','rt') as f:return json.load(f)
def replay(arm,seed,g,weights):
    r=load(arm,seed);cfg=RSIConfig.from_record(r['config']);i=g-1;old=r['generations'][i]
    if i:
        prev=r['generations'][i-1];policy=Policy.from_record(prev['policy']);lib=DualLibrary.from_record(prev['dual_library']);archive=tuple(Policy.from_record(x) for x in prev['policy_archive']);corpus=tuples(prev['dev_corpus'])
    else:
        policy=Policy.from_record(r['initial_policy']);lib=DualLibrary.from_record(r['initial_library']);archive=();corpus=()
    with scope(Ledger(weights)) as ledger:
        t=time.process_time_ns();res=evolve_generation(i,policy,config=cfg,dual_library=lib,policy_archive=archive,dev_corpus=corpus,evaluate_holdout=False);dt=time.process_time_ns()-t-res.learning_cost['provisioning_cpu_ns']
    snap=ledger.snapshot();historical=old['learning_cost'];parity=all(snap[k]==historical[k] for k in snap) and json.loads(json.dumps(res.policy.record()))==old['policy']
    return dict(kind='generation',arm=arm,seed=seed,generation=g,cpu_ns=dt,**snap,ratio=snap['U']/dt,historical_counter_and_policy_parity=parity,historical_U=historical['U'])
def bridge(weights):
    seed=60332;bb=banks(seed,0,6,3);excluded=[t['expected'] for v in bb.values() for t in v];b=make_bank(f'val_bridge_v1:{seed}',count=6,width=4,excluded=excluded,contract='hybrid');assert not set(map(lambda t:tuple(t['expected']),b))&set(map(tuple,excluded))
    r=load('H_E1_no_stitch',seed);p=Policy.from_record(r['generations'][9]['policy']);lib=DualLibrary.from_record(r['generations'][9]['dual_library']);rows=[]
    for name,policy in [('ancestor',ANCESTOR),('H_G10',p)]:
        for rep in range(3):
            with scope(Ledger(weights)) as ledger:
                t=time.process_time_ns();res=evaluate(policy,b,dual_library=lib,budget=900,anytime_refine_budget=80,record_traces=False);dt=time.process_time_ns()-t
            snap=ledger.snapshot();rows.append(dict(kind='bridge',policy=name,seed=seed,repeat=rep+1,cpu_ns=dt,**snap,ratio=snap['U']/dt,bank_ids=[x['id'] for x in b]))
    return rows
def main():
    p=argparse.ArgumentParser();p.add_argument('--out',required=True);p.add_argument('--job',choices=['bridge','0','1','2','3','4'],required=True);a=p.parse_args();out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    cf=ROOT/'results/calibration_v4/calibration.json';c=json.loads(cf.read_text());weights=[c['weights'][k] for k in WEIGHT_KINDS];assert c['version']==VERSION and c['passed'];rows=bridge(weights) if a.job=='bridge' else [replay(*JOBS[int(a.job)],weights)]
    report=dict(version=VERSION,weights=weights,calibration_sha256=hashlib.sha256(cf.read_bytes()).hexdigest(),affinity=sorted(os.sched_getaffinity(0)),mean_ratio=statistics.mean(r['ratio'] for r in rows),absolute_mean_bias=abs(statistics.mean(r['ratio'] for r in rows)-1),mean_absolute_relative_error=statistics.mean(abs(r['ratio']-1) for r in rows),rows=rows)
    (out/f'isolated_{a.job}.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
if __name__=='__main__':main()
