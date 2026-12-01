#!/usr/bin/env python3
"""Read and validate finalized records or stopped journals; no cognitive evaluations."""
import collections,csv,gzip,json,sys,statistics,sqlite3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2'),str(ROOT/'diagnostics')]
from run_capped_population import CONFIGS,GEN_LIMIT,CAM_LIMIT,WEIGHTS,VERSION,RSIConfig,verify_campaign,file_sha
from checkpoint_manager import CheckpointManager,identity,campaign_lock
def one(p,r):
 seed=r['config']['seed'];arm=p.parent.parent.name
 rows=r['transitions'];bridges=passed=0;bridge_U=0;selected_comp_bad=0;meta_prom=0;obj_prom=0;joint_prom=0;task_props=task_adm=0;library_reverts=0;slots=set();nulls=0;denials=0;last=rows[-1]
 for t in rows:
  m=t['record'];denials+=int(t['denied'] is not None)
  if m is None:nulls+=1;continue
  kind=m['metrics']['promotion_kind'];meta_prom+=int(kind=='meta_only');obj_prom+=int(kind=='object_only');joint_prom+=int(kind=='joint');slots.update(m['lineage_entry']['changed_slot_names'])
  step=m['library_step'];task_props+=len(step['proposed_task']);task_adm+=len(step['admitted_task']);library_reverts+=int(step['reverted_task'])
  first=True
  for e in m['meta_search']['evaluated_candidates']:
   b=e.get('bridge_comparison')
   if b:
    bridges+=1;passed+=int(b['passed']);bridge_U+=b['cand_U']+(b['ref_U'] if first else 0);first=False
   if e.get('selected',False):
    for key in ('dev','val'):
     c=e.get(key+'_comparison')
     if c and c['reason'] in ('dag_parsimony_gain','ast_compression_gain'):
      selected_comp_bad+=int(c['delta_expansions']>0 or e['cand_'+key+'_obs']['resource_cost']['U']>m['meta_search']['incumbent_'+key+'_obs']['resource_cost']['U'])
  sb=step['stitch_telemetry'].get('bridge_comparison')
  if sb:bridge_U+=sb['cand_U']+sb['ref_U']
 return dict(arm=arm,seed=seed,gens=len(rows),null_transitions=nulls,denials=denials,hard_commit_failures=r['hard_commit_failures'],meta_promotions=meta_prom,object_promotions=obj_prom,joint_promotions=joint_prom,slots_changed=';'.join(sorted(slots)),bridge_candidates=bridges,bridge_passed=passed,bridge_rejected=bridges-passed,bridge_U=bridge_U,learning_U=r['learning_U'],selected_regressive_compression=selected_comp_bad,task_proposals=task_props,task_admissions=task_adm,library_reversions=library_reverts,held_solved=last['held']['solved'],transfer_solved=last['transfer']['solved'],held_U=last['held']['resource_cost']['U'],transfer_U=last['transfer']['resource_cost']['U'],peak_transfer=max([r['seed_transfer']['solved']]+[x['transfer']['solved'] for x in rows]),cpu_ns=r['cpu_ns'])

from decimal import Decimal
root=ROOT/'results_F_capped';out=ROOT/'analysis_F_bridge'
with (ROOT/'analysis_F/seeds.csv').open() as f:
 baseline={(x['arm'],int(x['seed'])):{k:int(v) if v and k not in ('arm','source') else v for k,v in x.items()} for x in csv.DictReader(f) if x['arm'] in ('A_capped','H_capped')}
rows=[]; events=[]; partial=[]
for seed in range(60332,60352):
 d=root/'F_bridge'/str(seed);p=d/'campaign.json.gz';s=d/'summary.json';db=d/'checkpoint.sqlite3'
 cfg=RSIConfig(seed=seed,generations=20,transactional=True,**CONFIGS['F_bridge'])
 if p.exists() and s.exists():
  sm=json.loads(s.read_text());assert sm['archive_sha256']==file_sha(p) and sm['config']==cfg.record()
  with gzip.open(p,'rt') as f:r=json.load(f)
  verify_campaign(r);assert r['semantic_digest']==sm['semantic_digest'];status='complete';row=one(p,r)
 elif db.exists() and '--complete-only' not in sys.argv:
  with campaign_lock(d):
   ck=CheckpointManager(db,identity(cfg,GEN_LIMIT,CAM_LIMIT,VERSION,WEIGHTS));r=ck.load()
   if r is None:continue
   verify_campaign(r,partial=True,check_digest=False)
  status='checkpoint';row=None
 else:continue
 assert r['config']==cfg.record();assert r['generation_u_limit']==GEN_LIMIT and r['campaign_u_limit']==CAM_LIMIT
 cnt=collections.Counter();prune=collections.Counter();candidate_reasons=collections.Counter();prune_reasons=collections.Counter();last=r['transitions'][-1]
 for t in r['transitions']:
  cnt[t['status']]+=1;m=t['record']
  if not m:continue
  for e in m['meta_search']['evaluated_candidates']:
   delta=e.get('delta') or {};slots=delta.get('changed_slot_names',[]);b=e.get('bridge_comparison');is_prune='prune' in slots
   candidate_reasons[e.get('reason','unknown')]+=1
   if is_prune:prune_reasons[e.get('reason','unknown')]+=1
   if not b:continue
   result='passed' if b['passed'] else 'rejected';prune[result]+=int(is_prune)
   events.append(dict(seed=seed,generation=t['generation']+1,status=status,slots=slots,policy=e['policy']['id'],prune=e['policy']['prune'],passed=b['passed'],selected=e.get('selected',False),cand_solved=b['cand_consistent'],ref_solved=b['ref_consistent'],cand_U=b['cand_U'],ref_U=b['ref_U'],cand_expansions=b['cand_expansions'],ref_expansions=b['ref_expansions'],candidate_deferred=b['candidate_obs'].get('total_policy_deferred'),reference_deferred=b['reference_obs'].get('total_policy_deferred')))
 info=dict(seed=seed,status=status,generations=len(r['transitions']),learning_U=r['learning_U'],transfer_solved=last['transfer']['solved'],transfer_U=last['transfer']['resource_cost']['U'],held_solved=last['held']['solved'],held_U=last['held']['resource_cost']['U'],hard_commit_failures=r['hard_commit_failures'],transition_statuses=dict(cnt),candidate_reasons=dict(candidate_reasons),prune_candidate_reasons=dict(prune_reasons),bridge_prune_passed=prune['passed'],bridge_prune_rejected=prune['rejected'])
 if status=='complete':
  row.update(info);row['archive_sha256']=sm['archive_sha256'];row['semantic_digest']=r['semantic_digest'];rows.append(row)
 else:partial.append(info)
keys=('learning_U','transfer_solved','transfer_U','held_solved','held_U','hard_commit_failures','bridge_candidates','bridge_passed','bridge_rejected','bridge_prune_passed','bridge_prune_rejected','selected_regressive_compression','null_transitions','denials','meta_promotions','object_promotions','joint_promotions','bridge_U','cpu_ns')
agg={k:sum(r[k] for r in rows) for k in keys};agg['seeds']=len(rows);agg['peak_regressed']=sum(r['peak_transfer']>r['transfer_solved'] for r in rows)
paired={}
for arm in ('A_capped','H_capped'):
 ctrl=[baseline[arm,r['seed']] for r in rows];a={k:sum(x[k] for x in ctrl) for k in ('learning_U','transfer_solved','transfer_U','held_solved','held_U')};a['seeds']=len(ctrl);a['transfer_U_ratio_F']=agg['transfer_U']/a['transfer_U'] if a['transfer_U'] else None;a['transfer_solved_delta_F']=agg['transfer_solved']-a['transfer_solved'];a['median_paired_transfer_U_ratio_F']=statistics.median(r['transfer_U']/baseline[arm,r['seed']]['transfer_U'] for r in rows) if rows else None;paired[arm]=a
remaining=20-len(rows);bounds=dict(remaining=remaining,maximum_solved=agg['transfer_solved']+6*remaining,minimum_final_transfer_U=agg['transfer_U'],minimum_additional_solved_to_pass=max(0,83-agg['transfer_solved']),maximum_additional_U_to_pass=11239388593-agg['transfer_U']);bounds['mathematical_no_go']=bounds['maximum_solved']<83 or agg['transfer_U']>11239388593 or agg['hard_commit_failures']>0 or agg['selected_regressive_compression']>0
summary=dict(complete=rows,partial=partial,unstarted=sorted(set(range(60332,60352))-{r['seed'] for r in rows+partial}),aggregate_complete=agg,paired_complete=paired,bounds=bounds,bridge_events=events,full_arm_evaluable=len(rows)==20)
(out/('live_completed.json' if '--complete-only' in sys.argv else 'summary.json')).write_text(json.dumps(summary,indent=2,ensure_ascii=False)+'\n')
if rows and '--complete-only' not in sys.argv:
 with (out/'completed_seeds.csv').open('w',newline='') as f:w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
print(json.dumps({k:v for k,v in summary.items() if k not in ('complete','bridge_events')},indent=2))
