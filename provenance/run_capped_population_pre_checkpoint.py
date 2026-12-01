#!/usr/bin/env python3
"""Sprint 1 explicit capped campaign format; no fabricated dev/val on early abort.
A/H references can be attached after checking hashes, costs and escrow margin.
Only diagnostic seeds are admitted. A hard commit failure is a blocking flag.
"""
import argparse, concurrent.futures, gzip, hashlib, json, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'rsi_r_2'))
from resource_meter import Ledger, scope, KINDS, WEIGHT_KINDS, VERSION, BudgetExhausted
from rsi import RSIConfig, LineageEntry, evolve_generation, evaluate_frozen_holdouts, update_policy_archive, update_dev_corpus
from task_families import banks
from policy import ANCESTOR
from campaign import strip_timing_fields
from dataclasses import replace
WEIGHTS=(576,373,635)
GEN_LIMIT=6_500_000_000
CAM_LIMIT=72_000_000_000
CONFIGS={
 'A_capped':dict(use_stitch=False,ablation_name='no_stitch'),
 'H_capped':dict(use_stitch=False,ablation_name='no_stitch',meta_frontier='slots_e1',meta_selection='batch'),
 'F_bridge':dict(use_stitch=False,ablation_name='no_stitch',meta_frontier='slots_e1',meta_selection='batch',gate_mode='pareto_u',use_val_bridge=True),
 'F_bridge_stitch':dict(use_stitch=True,meta_frontier='slots_e1',meta_selection='batch',gate_mode='pareto_u',use_val_bridge=True,stitch_guard_mode='strict_u'),
}

def sha(x):
 # Normalize JSON key types before sorting; e.g. numeric trace IDs must hash
 # identically before and after a JSON round trip.
 x=json.loads(json.dumps(x,separators=(',',':'),allow_nan=False))
 return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def file_sha(p):
 h=hashlib.sha256()
 with open(p,'rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def state(policy,lib,archive,corpus):
 return dict(policy=policy.record(),library=lib.record(),archive=[p.record() for p in archive],corpus=list(corpus))
def meter_vector(led):return dict(led.snapshot())
def run_capped(cfg,gen_limit=GEN_LIMIT,cam_limit=CAM_LIMIT):
 if not cfg.transactional:raise ValueError('transactional config required')
 if min(gen_limit,cam_limit)<0:raise ValueError('negative budget')
 t0=time.process_time_ns();pol=ANCESTOR;lib=cfg.make_empty_library()
 archive=update_policy_archive((),candidate_policies=(pol,),dual_library=lib,compress=False,max_archive_size=cfg.max_archive_size)
 corpus=update_dev_corpus((),dual_library=lib,max_corpus_size=cfg.max_corpus_size)
 lin=LineageEntry.root_for_policy(pol,dual_library=lib)
 initial=state(pol,lib,archive,corpus);st=initial
 fixed=banks(cfg.seed,0,cfg.bank_size,cfg.width,cfg.task_max_depth,cfg.contract,cfg.family)
 held,transfer=fixed['held'],fixed['transfer']
 def diagnostic():
  with scope(Ledger(WEIGHTS)):
   return evaluate_frozen_holdouts(pol,lib,cfg=cfg,held_bank=held,transfer_bank=transfer)
 seed_held,seed_transfer=diagnostic()
 spent=0;closed=False;rows=[];hard_commit_failures=0
 for g in range(cfg.generations):
  before=sha(st);remaining=cam_limit-spent;limit=min(gen_limit,remaining)
  led=Ledger(WEIGHTS,0 if closed else limit);record=None;status='campaign_exhausted' if closed else 'completed';reason='no_improving_candidate:u_budget' if closed else None
  t=time.process_time_ns();prior=lin
  if not closed:
   try:
    with scope(led):
     result=evolve_generation(g,pol,config=cfg,dual_library=lib,policy_archive=archive,dev_corpus=corpus,evaluate_holdout=True)
    record=result.record();pol,lib,archive,corpus,lin=result.policy,result.dual_library,result.policy_archive,result.dev_corpus,result.lineage_entry
    st=state(pol,lib,archive,corpus)
    if led.denied:status='truncated_completed'
   except BudgetExhausted:
    eligible=getattr(led,'eligible_candidates',0)
    # Never silently equate a failed finalization with successful selection.
    if eligible or getattr(led,'phase',None)=='policy_commit':
     status='commit_failure';hard_commit_failures+=1
    else:status='truncated_before_commit'
    reason='no_improving_candidate:u_budget'
  if record is None:
   # Explicit null transition: no invented dev/val observations or traces.
   lin=replace(prior,generation=g,parent_id=pol.key,accepted=False,promotion_kind='none',promotion_reason=reason,changed_slots=(),changed_slot_names=())
   h,tr=diagnostic()
  else:h,tr=record['held'],record['transfer']
  spent+=led.spent
  if spent>cam_limit or led.spent>gen_limit:raise AssertionError('budget overflow')
  if not closed and (spent>=cam_limit or (led.denied and limit==remaining)):
   closed=True
  row=dict(generation=g,status=status,prior_state_sha256=before,state_sha256=sha(st),
           state=st,lineage=lin.record(),record=record,learning=meter_vector(led),
           generation_limit=led.limit,denied=led.denied,phase=getattr(led,'phase',None),
           eligible_candidates=getattr(led,'eligible_candidates',0),
           campaign_spent=spent,campaign_closed=closed,
           held=h,transfer=tr,cpu_ns=time.process_time_ns()-t)
  rows.append(row)
 result=dict(schema='RSI-R-2.2-F-capped-v1',config=cfg.record(),version=VERSION,weights=WEIGHTS,
             generation_u_limit=gen_limit,campaign_u_limit=cam_limit,initial_state=initial,
             seed_held=seed_held,seed_transfer=seed_transfer,transitions=rows,hard_commit_failures=hard_commit_failures,
             learning_U=spent,cpu_ns=time.process_time_ns()-t0)
 result['semantic_digest']=semantic_digest(result)
 verify_campaign(result)
 return result

def semantic_digest(r):
 def clean(x):
  if isinstance(x,dict):return {k:clean(v) for k,v in x.items() if k not in ('semantic_digest','cpu_ns','scheduler_cpu_ns','learning_cost','rss_mb','measured_learning_cpu_ns','provisioning_cpu_ns')}
  if isinstance(x,(tuple,list)):return [clean(v) for v in x]
  return x
 return sha(clean(r))

def verify_campaign(r):
 cfg=RSIConfig.from_record(r['config']);assert r['schema']=='RSI-R-2.2-F-capped-v1';assert tuple(r['weights'])==WEIGHTS and r['version']==VERSION
 assert len(r['transitions'])==cfg.generations and r['semantic_digest']==semantic_digest(r)
 prev=sha(r['initial_state']);spent=0;closed=False;failures=0
 for i,row in enumerate(r['transitions']):
  assert row['generation']==i and row['prior_state_sha256']==prev and row['state_sha256']==sha(row['state'])
  assert row['lineage']['generation']==i and row['lineage']['policy_id']==row['state']['policy']['id']
  assert row['lineage']['parent_id']==(r['initial_state']['policy']['id'] if i==0 else r['transitions'][i-1]['state']['policy']['id'])
  b=row['learning'];assert all(type(b[k]) is int and b[k]>=0 for k in (*KINDS,'U'))
  assert b['U']==sum(b[k]*w for k,w in zip(WEIGHT_KINDS,WEIGHTS))
  assert b['U']<=row['generation_limit']<=r['generation_u_limit'];spent+=b['U'];assert row['campaign_spent']==spent<=r['campaign_u_limit']
  if row['record'] is None:
   assert prev==row['state_sha256'] and not row['lineage']['accepted']
   assert row['status'] in ('campaign_exhausted','commit_failure','truncated_before_commit')
  else:
   rec=row['record'];assert rec['generation']==i and rec['lineage_entry']==row['lineage']
   assert rec['policy']==row['state']['policy'] and rec['dual_library']==row['state']['library']
   assert rec['policy_archive']==row['state']['archive'] and rec['dev_corpus']==row['state']['corpus']
   assert all(rec['learning_cost'][k]==b[k] for k in b)
  if closed:assert row['status']=='campaign_exhausted' and b['U']==0 and row['record'] is None
  if row['status']=='commit_failure':failures+=1
  if row['denied'] is not None:assert row['status']!='completed'
  assert row['held']['policy_id']==row['state']['policy']['id'] and row['transfer']['policy_id']==row['state']['policy']['id']
  closed=row['campaign_closed'];prev=row['state_sha256']
 assert spent==r['learning_U'] and failures==r['hard_commit_failures']
 return True

def work(job):
 out,arm,seed=job;d=Path(out)/arm/str(seed);d.mkdir(parents=True,exist_ok=True)
 p=d/'campaign.json.gz';s=d/'summary.json';cfg=RSIConfig(seed=seed,generations=20,transactional=True,**CONFIGS[arm])
 if p.exists() and s.exists():
  sm=json.loads(s.read_text());assert sm['archive_sha256']==file_sha(p) and sm['config']==cfg.record();return str(d),'cached'
 r=run_capped(cfg);last=r['transitions'][-1]
 tmp=p.with_suffix('.tmp');
 with gzip.open(tmp,'wt',compresslevel=3) as f:json.dump(r,f,separators=(',',':'),allow_nan=False)
 tmp.replace(p)
 sm=dict(arm=arm,seed=seed,config=cfg.record(),generations=len(r['transitions']),semantic_digest=r['semantic_digest'],archive_sha256=file_sha(p),learning_U=r['learning_U'],hard_commit_failures=r['hard_commit_failures'],
         rows=[dict(generation=x['generation']+1,status=x['status'],learning_U=x['learning']['U'],held_solved=x['held']['solved'],transfer_solved=x['transfer']['solved'],held_U=x['held']['resource_cost']['U'],transfer_U=x['transfer']['resource_cost']['U'],promotion_kind=x['lineage']['promotion_kind']) for x in r['transitions']])
 tmp=s.with_suffix('.tmp');tmp.write_text(json.dumps(sm,indent=2));tmp.replace(s)
 return str(d),'complete' if not r['hard_commit_failures'] else 'complete_with_blocking_commit_failure'

def main():
 p=argparse.ArgumentParser();p.add_argument('--out',required=True);p.add_argument('--variants',choices=CONFIGS,nargs='+',required=True);p.add_argument('--seeds',type=int,nargs='+',default=list(range(60332,60352)));p.add_argument('--workers',type=int,default=2);p.add_argument('--allow-partial-development',action='store_true');p.add_argument('--reuse-manifest');p.add_argument('--source');p.add_argument('--plan-only',action='store_true');a=p.parse_args()
 if any(s not in range(60332,60352) for s in a.seeds):p.error('only development seeds 60332–60351 allowed')
 if not a.allow_partial_development and sorted(set(a.seeds))!=list(range(60332,60352)):p.error('partial development requires explicit flag')
 jobs=[(a.out,v,s) for v in a.variants for s in a.seeds]
 if a.reuse_manifest:
  if not a.source:p.error('--source required for reuse')
  manifest=json.loads(Path(a.reuse_manifest).read_text());assert tuple(manifest['weights'])==WEIGHTS and manifest['generation_limit']==GEN_LIMIT and manifest['campaign_limit']==CAM_LIMIT
  lookup={('A_capped' if x['arm'].startswith('A') else 'H_capped',x['seed']):x for x in manifest['rows'] if x['arithmetically_reusable']}
  reuse=[];pending=[]
  for job in jobs:
   _,arm,seed=job;x=lookup.get((arm,seed))
   if x is None:pending.append(job);continue
   d=Path(a.source)/x['arm']/str(seed);summary=json.loads((d/'summary.json').read_text());assert summary['archive_sha256']==x['archive_sha256']==file_sha(d/'campaign.json.gz')
   assert summary['metering_digest']==x['metering_digest'] and all(summary['parity'])
   reuse.append(dict(capped_arm=arm,source_arm=x['arm'],seed=seed,archive_sha256=x['archive_sha256'],metering_digest=x['metering_digest'],learning_U=x['learning_U'],status='historical_nonbinding_reference'))
  jobs=pending;out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
  (out/'reused_controls.json').write_text(json.dumps(reuse,indent=2))
 print(json.dumps(dict(new_campaigns=len(jobs),jobs=[dict(arm=v,seed=s) for _,v,s in jobs])),flush=True)
 if a.plan_only:return
 with concurrent.futures.ProcessPoolExecutor(max_workers=a.workers) as pool:
  for f in concurrent.futures.as_completed([pool.submit(work,j) for j in jobs]):print(*f.result(),flush=True)
if __name__=='__main__':main()
