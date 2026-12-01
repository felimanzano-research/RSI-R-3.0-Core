#!/usr/bin/env python3
"""Frozen-state H diagnostics, not new lineages."""
import argparse,gzip,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from run_capped_population import WEIGHTS,GEN_LIMIT,CAM_LIMIT,sha
from resource_meter import Ledger,scope,BudgetExhausted
from rsi import RSIConfig,evolve_generation
from policy import Policy
from stitch import DualLibrary
from core import tuples
from campaign import strip_timing_fields,audit_generation

def clean(x):
 if isinstance(x,dict):return {k:clean(v) for k,v in x.items() if k not in ('transactional','learning_cost')}
 if isinstance(x,(tuple,list)):return [clean(v) for v in x]
 return x

def replay(root,seed,n):
 with gzip.open(root/'H_E1_no_stitch'/str(seed)/'campaign.json.gz','rt') as f:r=json.load(f)
 g=n-1;old=r['generations'][g];cfg=RSIConfig.from_record(r['config']).with_overrides(transactional=True)
 if g:
  prev=r['generations'][g-1];pol=Policy.from_record(prev['policy']);lib=DualLibrary.from_record(prev['dual_library']);archive=tuple(Policy.from_record(x) for x in prev['policy_archive']);corpus=tuples(prev['dev_corpus'])
 else:pol=Policy.from_record(r['initial_policy']);lib=DualLibrary.from_record(r['initial_library']);archive=();corpus=()
 prior=sum(x['learning_cost']['U'] for x in r['generations'][:g]);cap=min(GEN_LIMIT,CAM_LIMIT-prior)
 # If the historical prefix already exceeded the campaign cap, this is a generation-only stress replay.
 if cap<=0:cap=GEN_LIMIT
 ledger=Ledger(WEIGHTS,cap)
 out=dict(seed=seed,generation=n,old_U=old['learning_cost']['U'],effective_cap=cap,old_promotion=old['metrics']['promotion_kind'])
 try:
  with scope(ledger):result=evolve_generation(g,pol,config=cfg,dual_library=lib,policy_archive=archive,dev_corpus=corpus,evaluate_holdout=True)
  rec=result.record();out.update(status='complete',new_U=ledger.spent,denied=ledger.denied,policy_parity=sha(rec['policy'])==sha(old['policy']),counter_parity=all(ledger.snapshot()[k]==old['learning_cost'][k] for k in ledger.snapshot()),record_parity=sha(strip_timing_fields(clean(rec)))==sha(strip_timing_fields(clean(old))),accepted=result.accepted,reason=result.promotion_reason,audit_checks=audit_generation(json.loads(json.dumps(rec))))
 except BudgetExhausted as e:out.update(status='denied_before_generation_completion',new_U=ledger.spent,denied=ledger.denied,phase=getattr(ledger,'phase',None),eligible_candidates=getattr(ledger,'eligible_candidates',0),error=str(e))
 return out
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--source',required=True);p.add_argument('--seed',type=int,required=True);p.add_argument('--generation',type=int,required=True);p.add_argument('--out',required=True);a=p.parse_args();d=replay(Path(a.source),a.seed,a.generation);Path(a.out).write_text(json.dumps(d,indent=2));print(json.dumps(d,indent=2))
