#!/usr/bin/env python3
"""Sprint 1 explicit capped campaign format; no fabricated dev/val on early abort.
A/H references can be attached after checking hashes, costs and escrow margin.
Only diagnostic seeds are admitted. A hard commit failure is a blocking flag.
"""
import argparse, concurrent.futures, gzip, hashlib, json, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'rsi_r_2'))
from resource_meter import Ledger, scope, KINDS, WEIGHT_KINDS, VERSION, BudgetExhausted, current
from rsi import RSIConfig, LineageEntry, evolve_generation, evaluate_frozen_holdouts, update_policy_archive, update_dev_corpus
from task_families import banks
from policy import ANCESTOR, Policy
from stitch import DualLibrary
from core import tuples
from checkpoint_manager import CheckpointManager, identity, atomic_json, campaign_lock, source_identity
from campaign import strip_timing_fields
from dataclasses import replace
WEIGHTS=(576,373,635)
GEN_LIMIT=6_500_000_000
CAM_LIMIT=72_000_000_000
CONFIGS={
 'A_capped':dict(use_stitch=False,ablation_name='no_stitch'),
 'H_capped':dict(use_stitch=False,ablation_name='no_stitch',meta_frontier='slots_e1',meta_selection='batch'),
 'F_bridge':dict(use_stitch=False,ablation_name='no_stitch',meta_frontier='slots_e1',meta_selection='batch',gate_mode='pareto_u',use_val_bridge=True),
 'F_escape':dict(use_stitch=False,ablation_name='no_stitch',meta_frontier='slots_e1',meta_selection='batch',gate_mode='pareto_u',use_val_bridge=True,escape_mode='heuristic_v1'),
 'F_bridge_stitch':dict(use_stitch=True,meta_frontier='slots_e1',meta_selection='batch',gate_mode='pareto_u',use_val_bridge=True,stitch_guard_mode='strict_u'),
}
CONFIGS['G2_meta']=dict(CONFIGS['F_escape'],second_order_mode='real_v1',meta_stitch_mode='mabs_real_v1',preserve_policy_occurrences=True,meta_mutation_depth=2)
CONFIGS['G2_frozen_meta']=dict(CONFIGS['F_escape'],freeze_meta=True)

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
# Population admission requires the complete Phase C certificate for these sources.
G2_PHASE_C_COMMANDS=(
 ('-m','unittest','discover','-s','rsi_r_2/tests'),
 ('diagnostics/test_F0.py',),('diagnostics/test_F1_fast.py',),
 ('diagnostics/test_checkpoints.py',),('diagnostics/test_F_escape.py',),
 ('diagnostics/test_G2_A3.py',),('diagnostics/test_v22_shared_diagnostic.py',),
 ('diagnostics/test_G2_meta_integration.py',),
 ('diagnostics/verify_G2_off.py','F_bridge'),('diagnostics/verify_G2_off.py','F_escape'),
)
G2_PHASE_C_CERT=ROOT/'logs/V22_integration/phaseC_pass.json'
def g2_validation_identity():
 paths=sorted([* (ROOT/'rsi_r_2/tests').glob('*.py'),* (ROOT/'diagnostics').glob('*.py')])
 return dict(sources=source_identity(),tests={str(p.relative_to(ROOT)):file_sha(p) for p in paths},
             commands=[list(c) for c in G2_PHASE_C_COMMANDS],python=list(sys.version_info[:3]))
def require_g2_phase_c():
 if not G2_PHASE_C_CERT.is_file():raise ValueError('G2 population blocked: Phase C certificate missing')
 cert=json.loads(G2_PHASE_C_CERT.read_text())
 if cert.get('status')!='pass' or cert.get('identity')!=g2_validation_identity():raise ValueError('G2 population blocked: Phase C certificate stale or invalid')
 if len(cert.get('runs',[]))!=len(G2_PHASE_C_COMMANDS) or any(x.get('exit')!=0 for x in cert['runs']):raise ValueError('G2 population blocked: incomplete Phase C')
 if cert.get('dag',{}).get('acyclic') is not True:raise ValueError('G2 population blocked: architecture not verified')

def state(policy,lib,archive,corpus,*,escape_mode='off',escape_tried_sigs=()):
 return dict(policy=policy.record(),library=lib.record(),archive=[p.record() for p in archive],corpus=list(corpus),
             **({'escape_tried_sigs':list(escape_tried_sigs)} if escape_mode!='off' else {}))
def meter_vector(led):return dict(led.snapshot())
def run_capped(cfg,gen_limit=GEN_LIMIT,cam_limit=CAM_LIMIT,*,checkpoint=None,max_generations=None,seal_partial=True):
 if not __debug__ or current() is not None:raise ValueError('runner requires enabled verifiers and no external cognitive ledger')
 if not cfg.transactional:raise ValueError('transactional config required')
 if min(gen_limit,cam_limit)<0:raise ValueError('negative budget')
 if max_generations is not None and (checkpoint is None or max_generations<1):raise ValueError('positive slice requires checkpoint')
 t0=time.process_time_ns();io0=checkpoint.io_cpu_ns if checkpoint else 0
 prefix=checkpoint.load() if checkpoint else None
 if prefix is not None:
  # Journal has independently verified every compressed record and hash chain.
  verify_campaign(prefix,partial=True,check_digest=False)
  if prefix['config']!=cfg.record() or prefix['generation_u_limit']!=gen_limit or prefix['campaign_u_limit']!=cam_limit:raise ValueError('prefix configuration mismatch')
  rows=prefix['transitions'];last=rows[-1];st=last['state'];initial=prefix['initial_state']
  pol=Policy.from_record(st['policy']);lib=DualLibrary.from_record(st['library'])
  archive=tuple(Policy.from_record(p) for p in st['archive']);corpus=tuple(tuples(x) for x in st['corpus'])
  lin=LineageEntry.from_record(last['lineage'])
  tried=tuple(st.get('escape_tried_sigs',()))
  if sha(state(pol,lib,archive,corpus,escape_mode=cfg.escape_mode,escape_tried_sigs=tried))!=sha(st) or sha(lin.record())!=sha(last['lineage']):raise ValueError('lossy state restoration')
  spent=prefix['learning_U'];closed=last['campaign_closed'];hard_commit_failures=prefix['hard_commit_failures']
  seed_held,seed_transfer=prefix['seed_held'],prefix['seed_transfer'];previous_cpu=prefix['cpu_ns']
 else:
  pol=ANCESTOR;lib=cfg.make_empty_library()
  archive=update_policy_archive((),candidate_policies=(pol,),dual_library=lib,compress=False,max_archive_size=cfg.max_archive_size)
  corpus=update_dev_corpus((),dual_library=lib,max_corpus_size=cfg.max_corpus_size)
  lin=LineageEntry.root_for_policy(pol,dual_library=lib)
  tried=()
  initial=state(pol,lib,archive,corpus,escape_mode=cfg.escape_mode);st=initial
  spent=0;closed=False;rows=[];hard_commit_failures=0;previous_cpu=0
 fixed=banks(cfg.seed,0,cfg.bank_size,cfg.width,cfg.task_max_depth,cfg.contract,cfg.family)
 held,transfer=fixed['held'],fixed['transfer']
 def diagnostic():
  with scope(Ledger(WEIGHTS)):
   return evaluate_frozen_holdouts(pol,lib,cfg=cfg,held_bank=held,transfer_bank=transfer)
 if prefix is None:seed_held,seed_transfer=diagnostic()
 def snapshot(*,seal=True):
  result=dict(schema='RSI-R-2.2-F-capped-v1',config=cfg.record(),version=VERSION,weights=WEIGHTS,
              generation_u_limit=gen_limit,campaign_u_limit=cam_limit,initial_state=initial,
              seed_held=seed_held,seed_transfer=seed_transfer,transitions=rows,hard_commit_failures=hard_commit_failures,
              learning_U=spent,cpu_ns=previous_cpu+time.process_time_ns()-t0-(checkpoint.io_cpu_ns-io0 if checkpoint else 0))
  if seal:result['semantic_digest']=semantic_digest(result)
  return result
 end=cfg.generations if max_generations is None else min(cfg.generations,len(rows)+max_generations)
 for g in range(len(rows),end):
  before=sha(st);remaining=cam_limit-spent;limit=min(gen_limit,remaining)
  led=Ledger(WEIGHTS,0 if closed else limit);record=None;status='campaign_exhausted' if closed else 'completed';reason='no_improving_candidate:u_budget' if closed else None
  t=time.process_time_ns();prior=lin
  if not closed:
   try:
    with scope(led):
     result=evolve_generation(g,pol,config=cfg,dual_library=lib,policy_archive=archive,dev_corpus=corpus,evaluate_holdout=True,escape_tried_sigs=tried)
    record=result.record();pol,lib,archive,corpus,lin=result.policy,result.dual_library,result.policy_archive,result.dev_corpus,result.lineage_entry
    if cfg.escape_mode!='off':
     tried=tuple(record['meta_search']['escape_telemetry']['tried_sigs_after'])
     if cfg.meta_stitch_mode!='off' and record['library_step']['admitted_meta']:tried=()
    st=state(pol,lib,archive,corpus,escape_mode=cfg.escape_mode,escape_tried_sigs=tried)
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
  if checkpoint is not None:checkpoint.save(snapshot(seal=False))
 partial=len(rows)<cfg.generations
 result=snapshot(seal=not partial or seal_partial)
 verify_campaign(result,partial=partial,check_digest=False)
 return result

def semantic_digest(r):
 def clean(x):
  if isinstance(x,dict):return {k:clean(v) for k,v in x.items() if k not in ('semantic_digest','cpu_ns','scheduler_cpu_ns','learning_cost','rss_mb','measured_learning_cpu_ns','provisioning_cpu_ns')}
  if isinstance(x,(tuple,list)):return [clean(v) for v in x]
  return x
 return sha(clean(r))

def verify_campaign(r,*,partial=False,check_digest=True):
 cfg=RSIConfig.from_record(r['config']);assert r['schema']=='RSI-R-2.2-F-capped-v1';assert tuple(r['weights'])==WEIGHTS and r['version']==VERSION
 assert (0<len(r['transitions'])<=cfg.generations if partial else len(r['transitions'])==cfg.generations)
 if check_digest:assert r['semantic_digest']==semantic_digest(r)
 prev=sha(r['initial_state']);spent=0;closed=False;failures=0
 tried=[]
 assert 'escape_mode' not in r['initial_state']
 assert ('escape_tried_sigs' in r['initial_state'])==(cfg.escape_mode!='off')
 if cfg.escape_mode!='off':assert r['initial_state']['escape_tried_sigs']==[]
 for i,row in enumerate(r['transitions']):
  assert row['generation']==i and row['prior_state_sha256']==prev and row['state_sha256']==sha(row['state'])
  assert row['lineage']['generation']==i and row['lineage']['policy_id']==row['state']['policy']['id']
  assert row['lineage']['parent_id']==(r['initial_state']['policy']['id'] if i==0 else r['transitions'][i-1]['state']['policy']['id'])
  b=row['learning'];assert all(type(b[k]) is int and b[k]>=0 for k in (*KINDS,'U'))
  assert b['U']==sum(b[k]*w for k,w in zip(WEIGHT_KINDS,WEIGHTS))
  remaining=r['campaign_u_limit']-spent;expected_limit=0 if closed else min(r['generation_u_limit'],remaining)
  assert b['U']<=row['generation_limit']==expected_limit;spent+=b['U'];assert row['campaign_spent']==spent<=r['campaign_u_limit']
  assert row['campaign_closed']==(closed or spent>=r['campaign_u_limit'] or (row['denied'] is not None and expected_limit==remaining))
  if row['record'] is None:
   assert prev==row['state_sha256'] and not row['lineage']['accepted']
   assert row['status'] in ('campaign_exhausted','commit_failure','truncated_before_commit')
  else:
   rec=row['record'];assert rec['generation']==i and rec['lineage_entry']==row['lineage']
   assert rec['policy']==row['state']['policy'] and rec['dual_library']==row['state']['library']
   assert rec['policy_archive']==row['state']['archive'] and rec['dev_corpus']==row['state']['corpus']
   assert all(rec['learning_cost'][k]==b[k] for k in b)
  assert 'escape_mode' not in row['state']
  assert ('escape_tried_sigs' in row['state'])==(cfg.escape_mode!='off')
  if cfg.escape_mode!='off':
   if row['record'] is not None:
    tel=row['record']['meta_search']['escape_telemetry'];assert tel['tried_sigs_before']==tried
    tried=tel['tried_sigs_after']
    if cfg.meta_stitch_mode!='off' and row['record']['library_step']['admitted_meta']:tried=[]
   assert row['state']['escape_tried_sigs']==tried
  if closed:assert row['status']=='campaign_exhausted' and b['U']==0 and row['record'] is None
  if row['status']=='commit_failure':failures+=1
  if row['denied'] is not None:assert row['status']!='completed'
  assert row['held']['policy_id']==row['state']['policy']['id'] and row['transfer']['policy_id']==row['state']['policy']['id']
  closed=row['campaign_closed'];prev=row['state_sha256']
 assert spent==r['learning_U'] and failures==r['hard_commit_failures']
 return True

def work(job,max_generations=None):
 out,arm,seed=job;d=Path(out)/arm/str(seed)
 if arm in ('G2_meta','G2_frozen_meta'):require_g2_phase_c()
 with campaign_lock(d):
  return _work_locked(d,arm,seed,max_generations)

def _work_locked(d,arm,seed,max_generations):
 p=d/'campaign.json.gz';s=d/'summary.json';cfg=RSIConfig(seed=seed,generations=20,transactional=True,**CONFIGS[arm])
 checkpoint=CheckpointManager(d/'checkpoint.sqlite3',identity(cfg,GEN_LIMIT,CAM_LIMIT,VERSION,WEIGHTS))
 if s.exists() and not p.exists():raise ValueError('summary without campaign archive')
 if p.exists():
  if s.exists():
   sm=json.loads(s.read_text());assert sm['archive_sha256']==file_sha(p) and sm['config']==cfg.record()
   checkpoint.remove();return str(d),'cached'
  # Recovery after archive publication but before summary publication.
  with gzip.open(p,'rt') as f:r=json.load(f)
  verify_campaign(r)
  if r['config']!=cfg.record() or r['generation_u_limit']!=GEN_LIMIT or r['campaign_u_limit']!=CAM_LIMIT:raise ValueError('orphan campaign config mismatch')
 else:
  r=run_capped(cfg,checkpoint=checkpoint,max_generations=max_generations,seal_partial=False)
  if len(r['transitions'])<cfg.generations:return str(d),f"checkpointed:{len(r['transitions'])}/{cfg.generations}"
  atomic_json(p,r,compressed=True)
 sm=dict(arm=arm,seed=seed,config=cfg.record(),generations=len(r['transitions']),semantic_digest=r['semantic_digest'],archive_sha256=file_sha(p),learning_U=r['learning_U'],hard_commit_failures=r['hard_commit_failures'],
         rows=[dict(generation=x['generation']+1,status=x['status'],learning_U=x['learning']['U'],held_solved=x['held']['solved'],transfer_solved=x['transfer']['solved'],held_U=x['held']['resource_cost']['U'],transfer_U=x['transfer']['resource_cost']['U'],promotion_kind=x['lineage']['promotion_kind']) for x in r['transitions']])
 atomic_json(s,sm);checkpoint.remove()
 return str(d),'complete' if not r['hard_commit_failures'] else 'complete_with_blocking_commit_failure'

def main():
 p=argparse.ArgumentParser();p.add_argument('--out',required=True);p.add_argument('--variants',choices=CONFIGS,nargs='+',required=True);p.add_argument('--seeds',type=int,nargs='+',default=list(range(60332,60352)));p.add_argument('--workers',type=int,default=2);p.add_argument('--allow-partial-development',action='store_true');p.add_argument('--reuse-manifest');p.add_argument('--source');p.add_argument('--plan-only',action='store_true');p.add_argument('--max-generations-per-job',type=int);a=p.parse_args()
 if not __debug__:p.error('optimized Python disables required verifiers')
 if a.max_generations_per_job is not None and a.max_generations_per_job<1:p.error('positive generation slice required')
 if len(set(a.seeds))!=len(a.seeds) or len(set(a.variants))!=len(a.variants):p.error('duplicate jobs')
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
  reuse_path=out/'reused_controls.json'
  existing=json.loads(reuse_path.read_text()) if reuse_path.exists() else []
  merged={(x['capped_arm'],x['seed']):x for x in existing}
  for x in reuse:
   key=(x['capped_arm'],x['seed'])
   if key in merged and merged[key]!=x:raise ValueError('historical reuse reference mismatch')
   merged[key]=x
  atomic_json(reuse_path,list(merged.values()))
 print(json.dumps(dict(new_campaigns=len(jobs),jobs=[dict(arm=v,seed=s) for _,v,s in jobs])),flush=True)
 if a.plan_only:return
 if any(v in ('G2_meta','G2_frozen_meta') for v in a.variants):require_g2_phase_c()
 with concurrent.futures.ProcessPoolExecutor(max_workers=a.workers) as pool:
  for f in concurrent.futures.as_completed([pool.submit(work,j,a.max_generations_per_job) for j in jobs]):print(*f.result(),flush=True)
if __name__=='__main__':main()
