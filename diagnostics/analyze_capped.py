#!/usr/bin/env python3
"""Per-seed telemetry for completed capped campaigns only; one archive at a time."""
import argparse, csv, gzip, json, statistics, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from run_capped_population import file_sha, verify_campaign

def one(p):
 with gzip.open(p,'rt') as f:r=json.load(f)
 verify_campaign(r);seed=r['config']['seed'];arm=p.parent.parent.name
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

def main():
 p=argparse.ArgumentParser();p.add_argument('--input',required=True);p.add_argument('--out',required=True);a=p.parse_args();out=Path(a.out);out.mkdir(parents=True,exist_ok=True);data=[]
 for cp in sorted(Path(a.input).glob('*/*/campaign.json.gz')):
  sp=cp.with_name('summary.json')
  if not sp.exists():continue
  assert json.loads(sp.read_text())['archive_sha256']==file_sha(cp)
  data.append(one(cp));print('verified',cp,flush=True)
 if data:
  with (out/'F_new_telemetry.csv').open('w',newline='') as f:w=csv.DictWriter(f,fieldnames=list(data[0]));w.writeheader();w.writerows(data)
 (out/'F_new_telemetry.json').write_text(json.dumps(data,indent=2));print('new campaigns',len(data))
if __name__=='__main__':main()
