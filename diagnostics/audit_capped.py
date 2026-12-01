#!/usr/bin/env python3
"""Cold audit of committed generations and explicit null transitions.
No learning is re-run; raw U events are verified arithmetically, and the
semantic auditor independently checks each committed record. Full counter
replay is a separate test, not implied by this audit.
"""
import argparse,gzip,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from run_capped_population import verify_campaign,WEIGHTS,sha
from rsi import RSIConfig
from resource_meter import WEIGHT_KINDS,KINDS
from task_families import banks
from campaign import audit_generation
from tasks import audit_evaluation
from stitch import DualLibrary

def audit(r):
 verify_campaign(r);cfg=RSIConfig.from_record(r['config']);checked=0;nulls=0;costs=0
 def walk(o):
  nonlocal costs
  if isinstance(o,dict):
   if 'U' in o and all(k in o for k in WEIGHT_KINDS):
    assert all(type(o[k]) is int and o[k]>=0 for k in (*WEIGHT_KINDS,'U'))
    assert o['U']==sum(o[k]*w for k,w in zip(WEIGHT_KINDS,WEIGHTS));costs+=1
   for v in o.values():walk(v)
  elif isinstance(o,(list,tuple)):
   for v in o:walk(v)
 walk(r)
 b=banks(cfg.seed,0,cfg.bank_size,cfg.width,cfg.task_max_depth,cfg.contract,cfg.family)
 prior=r['initial_state'];spent=0;closed=False
 for row in r['transitions']:
  assert row['generation_limit']==(0 if closed else min(r['generation_u_limit'],r['campaign_u_limit']-spent))
  rec=row['record'];lib=DualLibrary.from_record(row['state']['library'])
  if rec is not None:
   checked+=audit_generation(rec,expected_generation=row['generation'],expected_config=cfg,expected_incumbent=prior['policy'],expected_initial_library=prior['library'])
  else:
   nulls+=1;assert row['state']==prior and row['lineage']['promotion_kind']=='none'
   assert row['status']=='campaign_exhausted' or row['denied'] is not None
   checked+=audit_evaluation(row['held'],b['held'],dual_library=lib)+audit_evaluation(row['transfer'],b['transfer'],dual_library=lib)
  spent+=row['learning']['U'];closed=row['campaign_closed'];prior=row['state']
 return dict(generations=len(r['transitions']),null_transitions=nulls,semantic_checks=checked,cost_identities=costs,hard_commit_failures=r['hard_commit_failures'],passed=not r['hard_commit_failures'])
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('campaign');a=p.parse_args()
 with gzip.open(a.campaign,'rt') as f:r=json.load(f)
 print(json.dumps(audit(r),indent=2))
