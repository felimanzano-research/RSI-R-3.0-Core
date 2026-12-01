#!/usr/bin/env python3
"""External paired causal transplant; refuse overlap rather than silently relax it.

This entry point is not a learner and does not change the population. It uses
all scheduled outer and inner tables as exclusions. If the width-3 catalog is
exhausted, the result is NOT_EVALUABLE, not a negative causal effect.
"""
import argparse,gzip,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from run_capped_population import WEIGHTS,verify_campaign
from policy import ANCESTOR,Policy
from stitch import DualLibrary
from task_families import banks,make_val_bridge,provision_g2_inner_banks,make_bank
from productivity_assay import compose_mechanism_executable,executable_meta_closure,object_mutation_roots
from resource_meter import Ledger,scope,BudgetExhausted
from meta_search import evolve_policy
from tasks import evaluate,observational_projection
from core import clear_caches
from campaign import strip_timing_fields
LEARN_CAP=850_000_000;BRIDGE_CAP=2_500_000_000

def external_banks(seed,cfg):
    br=make_val_bridge(seed,cfg['bank_size'],cfg['width'],max_depth=cfg['task_max_depth'],contract=cfg['contract'],family=cfg['family'])
    seen=list(br)
    for g in range(20):
        b=banks(seed,g,cfg['bank_size'],cfg['width'],cfg['task_max_depth'],cfg['contract'],cfg['family'])
        seen.extend(t for a in b.values() for t in a);seen.extend(t for a in provision_g2_inner_banks(seed,g,b,br,family=cfg['family'],max_depth=cfg['task_max_depth'],contract=cfg['contract']) for t in a)
    out=[];ids={t['id'] for t in seen};truth={tuple(t['expected']) for t in seen}
    for label,w,count in (('dev',3,3),('val',3,3),('bridge',4,6)):
        b=tuple(make_bank(f'g2_meta_transplant_v1:{seed}:{label}',count,w,excluded=truth,family=cfg['family'],max_depth=cfg['task_max_depth'],contract=cfg['contract']))
        assert all(t['id'] not in ids and tuple(t['expected']) not in truth for t in b)
        ids.update(t['id'] for t in b);truth.update(tuple(t['expected']) for t in b);out.append(b)
    return tuple(out)

def arm(snapshot, mechanism, lib, b):
    # Never inline or silently change executable definitions. The evolved
    # resolver may reference mabs. If M0 lacks those definitions, a common
    # executable-only namespace must be specified before interpreting EA.
    if executable_meta_closure(snapshot.object_components,snapshot.extra_ops)!=executable_meta_closure(snapshot.object_components,lib.meta_extra_ops):
        raise ValueError('incompatible object executable closure in transplant; no inlining allowed')
    pol=compose_mechanism_executable(snapshot,mechanism,lib);result=None;obs=None
    with scope(Ledger(WEIGHTS,LEARN_CAP)) as learn:
        clear_caches()
        try:result=evolve_policy(pol,b[0],b[1],archive=(pol,),dual_library=lib,roots_override=object_mutation_roots(pol,2),freeze_meta=True,allow_second_order=False,task_budget=150,mutation_depth=2,meta_budget=40,meta_limit=24,max_evals=3,meta_frontier='slots_e1',meta_selection='batch',transactional=True,gate_mode='pareto_u',escape_mode='off')
        except BudgetExhausted:pass
    complete=result is not None and learn.denied is None and not result.search_stats.get('batch_selection',{}).get('budget_exhausted',False)
    final=result.promoted if result is not None else pol
    assert final.meta_components==pol.meta_components and final.extra_ops==pol.extra_ops
    with scope(Ledger(WEIGHTS,BRIDGE_CAP)) as ev:
        clear_caches()
        if complete:
            try:obs=observational_projection(evaluate(final,b[2],dual_library=lib,budget=900,record_traces=False))
            except BudgetExhausted:pass
    return dict(initial=pol.record(),final=final.record(),learning=learn.record(),bridge_cost=ev.record(),bridge_obs=obs,complete=bool(complete and obs is not None and ev.denied is None))

def compare(a,e):
    if not (a['complete'] and e['complete']):return None
    ac,ec=a['bridge_obs']['consistent'],e['bridge_obs']['consistent'];au,eu=a['bridge_cost']['U'],e['bridge_cost']['U']
    return dict(ref_consistent=ac,cand_consistent=ec,ref_U=au,cand_U=eu,strict_advantage=bool(ec>ac or (ec==ac and eu<au)))

def transplant(path):
    r=json.load(gzip.open(path,'rt'));verify_campaign(r);cfg=r['config'];seed=cfg['seed'];assert cfg.get('second_order_mode')=='real_v1' and seed in range(60332,60352)
    acquired=[]
    for tr in r['transitions']:
        rec=tr['record']
        if rec is None:continue
        for e in rec['meta_search']['evaluated_candidates']:
            if e.get('selected') and e.get('accepted') and e.get('real_v1_assay',{}).get('accepted'):acquired.append(tr['generation'])
        if rec['library_step']['admitted_meta']:acquired.append(tr['generation'])
    if not acquired:return dict(seed=seed,status='NO_ACQUIRED_MECHANISM')
    try:b=external_banks(seed,cfg)
    except ValueError as exc:return dict(seed=seed,status='NOT_EVALUABLE_BANK_SUPPORT',reason=str(exc),acquired_generations=acquired)
    st=r['transitions'][-1]['state'];E=Policy.from_record(st['policy']);lib=DualLibrary.from_record(st['library']);empty=DualLibrary(max_task=lib.max_task,max_meta=lib.max_meta)
    try:
        a={name:arm(obj,mech,l,b) for name,obj,mech,l in [('AA',ANCESTOR,ANCESTOR,empty),('EA',E,ANCESTOR,empty),('AE',ANCESTOR,E,lib),('EE',E,E,lib)]}
    except ValueError as exc:return dict(seed=seed,status='NOT_EVALUABLE_EXECUTABLE_CLOSURE',reason=str(exc),acquired_generations=acquired)
    return dict(seed=seed,status='COMPLETE' if all(x['complete'] for x in a.values()) else 'NOT_EVALUABLE_TRUNCATED',acquired_generations=acquired,arms=a,AE_AA=compare(a['AA'],a['AE']),EE_EA=compare(a['EA'],a['EE']),bank_ids=[[t['id'] for t in x] for x in b])

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('campaign',type=Path);p.add_argument('--out',type=Path);a=p.parse_args();r=strip_timing_fields(transplant(a.campaign));s=json.dumps(r,indent=2)
    if a.out:a.out.write_text(s+'\n')
    else:print(s)
