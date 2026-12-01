#!/usr/bin/env python3
"""Calibrate F0-events-v1 on development-only workloads. Diagnostic uses NumPy/SciPy."""
import argparse,csv,json,math,os,platform,statistics,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'rsi_r_2'))
from resource_meter import Ledger,scope,WEIGHT_KINDS,VERSION
from vm import VM
from core import C,V
from qf_lia import check_slot_equivalence
from reachability import SemanticObserver
from task_families import banks,solver_view,make_bank
from policy import ANCESTOR,OCCAM_SEMANTIC_POLICY,Policy
from stitch import DualLibrary
from core import tuples
from rsi import RSIConfig,evolve_generation
from tasks import evaluate
import numpy as np
from scipy.optimize import lsq_linear
TRAIN=(60344,60345,60346,60347); TEST=(60348,60349)
STATE_FILE=ROOT/'results'/'calibration_states_v3.json'
THRESHOLDS=dict(median_relative_error=0.20,p90_relative_error=0.35,max_group_bias=0.25)
def sample(kind,split,seed,name,fn):
    with scope(Ledger()) as ledger:
        t=time.process_time_ns();result=fn();dt=time.process_time_ns()-t
        if kind=='generation':dt-=result.learning_cost['provisioning_cpu_ns']
    return dict(kind=kind,split=split,seed=seed,name=name,cpu_ns=dt,**ledger.snapshot())
def workloads(seed):
    b=banks(seed,0,6,3); width4=make_bank(f'F0-cal:{seed}',count=6,width=4)
    for n in (1000,4000):
        def vm_job(n=n):
            v=VM(fuel=None); expr=('add',('mul',('v','x'),('q',2)),('q',1))
            for i in range(n):v.eval({},expr,{'x':i})
        yield 'vm',f'vm-{n}',vm_job
    for w,bb in ((3,b['development']),(4,width4)):
        obs=SemanticObserver.from_solver_view(solver_view(bb[0]));term=C('op_xor',C('op_and',V('x0'),V('x1')),C('op_or',V('x1'),V('x2')))
        def obs_job(obs=obs,term=term):
            for _ in range(1200):obs.observe(term)
        yield 'obs',f'obs-w{w}',obs_job
    terms=[V('cost'),V('bound'),C('p_add',V('cost'),V('holes')),C('p_sub',V('nodes'),V('matched')),C('p_ifpos',V('matched'),V('refuted'),V('cost')),C('p_min',V('cost'),V('bound'))]
    for kind in ('value','bool_pos','rank'):
        def lia_job(kind=kind):
            for _ in range(8):
                for a,z in zip(terms,terms[1:]):check_slot_equivalence(kind,a,z,context='search')
        yield 'lia',f'lia-{kind}',lia_job
    for w,bb in ((3,b['development']),(4,width4)):
        for name,policy in (('ancestor',ANCESTOR),('occam',OCCAM_SEMANTIC_POLICY)):
            yield 'bank',f'bank-w{w}-{name}',lambda bb=bb,policy=policy: evaluate(policy,bb,budget=500,anytime_refine_budget=80,record_traces=False)
    for name,kwargs in [('A',dict(use_stitch=False,ablation_name='no_stitch')),('H',dict(use_stitch=False,ablation_name='no_stitch',meta_frontier='slots_e1',meta_selection='batch'))]:
        cfg=RSIConfig(seed=seed,generations=20,**kwargs)
        yield 'generation',f'g0-{name}',lambda cfg=cfg:evolve_generation(0,config=cfg,evaluate_holdout=False)
    states=json.loads(STATE_FILE.read_text())
    for row in states:
        if row['seed']!=seed:continue
        lib=DualLibrary.from_record(row['dual_library']);cfg=RSIConfig.from_record(row['config']);p=Policy.from_record(row['policy']);archive=tuple(Policy.from_record(x) for x in row['policy_archive']);corpus=tuples(row['dev_corpus'])
        def replay(row=row,lib=lib,cfg=cfg,p=p,archive=archive,corpus=corpus):
            return evolve_generation(row['generation'],p,config=cfg,dual_library=lib,policy_archive=archive,dev_corpus=corpus,evaluate_holdout=False)
        yield 'generation',f"g{row['generation']}-{row['arm']}",replay
def score(rows,w):
    errors=[]; ratios={}
    for r in rows:
        pred=sum(r[k]*v for k,v in zip(WEIGHT_KINDS,w)); ratio=pred/r['cpu_ns']
        errors.append(abs(ratio-1));ratios.setdefault(r['kind'],[]).append(ratio)
        r['predicted_ns']=pred;r['relative_error']=ratio-1
    return dict(n=len(rows),median_relative_error=statistics.median(errors),p90_relative_error=sorted(errors)[math.ceil(.9*len(errors))-1],max_group_bias=max(abs(statistics.mean(v)-1) for v in ratios.values()),group_mean_ratio={k:statistics.mean(v) for k,v in ratios.items()})
def main():
    p=argparse.ArgumentParser();p.add_argument('--out',default=str(ROOT/'results'/'calibration'));a=p.parse_args();out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    rows=[]
    with (out/'samples.jsonl').open('w') as f:
        for seed in TRAIN+TEST:
            split='train' if seed in TRAIN else 'validation'
            for kind,name,fn in workloads(seed):
                r=sample(kind,split,seed,name,fn);rows.append(r);print(seed,kind,name,r['cpu_ns'],flush=True);f.write(json.dumps(r)+'\n');f.flush()
    tr=[r for r in rows if r['split']=='train']; X=np.array([[r[k]/r['cpu_ns'] for k in WEIGHT_KINDS] for r in tr]); scale=np.max(abs(X),axis=0);fit=lsq_linear(X/scale,np.ones(len(X)),bounds=(scale,np.inf));w=[max(1,round(float(x))) for x in fit.x/scale]
    train=score(tr,w);validation=score([r for r in rows if r['split']=='validation'],w)
    report=dict(version=VERSION,weights=dict(zip(WEIGHT_KINDS,w)),weights_unit='integer ns-equivalent/event',fit='positive constrained relative-error least squares, no intercept',train_seeds=TRAIN,validation_seeds=TEST,thresholds=THRESHOLDS,train=train,validation=validation,passed=all(validation[k]<=v for k,v in THRESHOLDS.items()),python=sys.version,platform=platform.platform(),cpu_model=next((x.split(':',1)[1].strip() for x in Path('/proc/cpuinfo').read_text().splitlines() if x.startswith('model name')),None),affinity=sorted(os.sched_getaffinity(0)))
    (out/'calibration.json').write_text(json.dumps(report,indent=2));
    with (out/'samples.csv').open('w') as f:
        wr=csv.DictWriter(f,fieldnames=list(rows[0]));wr.writeheader();wr.writerows(rows)
    print(json.dumps(report,indent=2),flush=True)
if __name__=='__main__':main()
