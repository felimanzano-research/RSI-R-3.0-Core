#!/usr/bin/env python3
"""Summarize only genuinely complete 20-step lineages; partial arms stay partial."""
import argparse,csv,gzip,json,statistics,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from run_capped_population import file_sha,verify_campaign

def main():
 p=argparse.ArgumentParser();p.add_argument('--input',required=True);p.add_argument('--source',required=True);p.add_argument('--out',required=True);p.add_argument('--verify-records',action='store_true');a=p.parse_args();root=Path(a.input);source=Path(a.source);out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
 rows=[];missing=[]
 reuse=json.loads((root/'reused_controls.json').read_text());reused={(x['capped_arm'],x['seed']):x for x in reuse}
 for arm in ('A_capped','H_capped','F_bridge','F_bridge_stitch'):
  for seed in range(60332,60352):
   x=reused.get((arm,seed))
   if x:
    d=source/x['source_arm']/str(seed);sm=json.loads((d/'summary.json').read_text());assert sm['archive_sha256']==x['archive_sha256']==file_sha(d/'campaign.json.gz')
    p20=sm['trajectory']['points'][-1];last=sm['rows'][-1];solved=[v['transfer_solved'] for v in sm['trajectory']['points']];lr=sum(v['learning']['U'] for v in sm['rows'])
    row=dict(arm=arm,seed=seed,source='historical_nonbinding',generations=20,learning_U=lr,held_solved=p20['held_solved'],transfer_solved=p20['transfer_solved'],held_U=last['held']['U'],transfer_U=last['transfer']['U'],peak_transfer=max(solved),truncations=0,hard_commit_failures=0,cpu_ns=sm['cpu_ns'],compression_cost_regressions=None)
   else:
    d=root/arm/str(seed);sp=d/'summary.json';cp=d/'campaign.json.gz'
    if not (sp.exists() and cp.exists()):missing.append(dict(arm=arm,seed=seed));continue
    sm=json.loads(sp.read_text());assert sm['archive_sha256']==file_sha(cp) and len(sm['rows'])==20
    rr=sm['rows'];last=rr[-1];bad=None
    if a.verify_records:
     with gzip.open(cp,'rt') as f:r=json.load(f)
     verify_campaign(r);bad=0
     for t in r['transitions']:
      if t['record'] is None:continue
      m=t['record']['meta_search']
      for e in m['evaluated_candidates']:
       if not e.get('selected',False):continue
       for which in ('dev','val'):
        c=e.get(which+'_comparison')
        if c and c['reason'] in ('ast_compression_gain','dag_parsimony_gain'):
         obs=e['cand_'+which+'_obs'];ref=m['incumbent_'+which+'_obs']
         bad+=int(c['delta_expansions']>0 or obs['resource_cost']['U']>ref['resource_cost']['U'])
    row=dict(arm=arm,seed=seed,source='new_capped',generations=20,learning_U=sm['learning_U'],held_solved=last['held_solved'],transfer_solved=last['transfer_solved'],held_U=last['held_U'],transfer_U=last['transfer_U'],peak_transfer=max(v['transfer_solved'] for v in rr),truncations=sum(v['status']!='completed' for v in rr),hard_commit_failures=sm['hard_commit_failures'],cpu_ns=(r['cpu_ns'] if a.verify_records else None),compression_cost_regressions=bad)
   rows.append(row)
 with (out/'seeds.csv').open('w',newline='') as f:w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
 aggregates={};ref={r['seed']:r for r in rows if r['arm']=='A_capped'}
 for arm in ('A_capped','H_capped','F_bridge','F_bridge_stitch'):
  rr=[x for x in rows if x['arm']==arm];paired=[x for x in rr if x['seed'] in ref]
  ag=dict(seeds=len(rr),new_campaigns=sum(x['source']=='new_capped' for x in rr),reused_campaigns=sum(x['source']=='historical_nonbinding' for x in rr))
  if rr:
   for k in ('learning_U','held_solved','transfer_solved','held_U','transfer_U','truncations','hard_commit_failures'):ag[k]=sum(x[k] for x in rr)
   ag['peak_to_G20_regressed_seeds']=sum(x['peak_transfer']>x['transfer_solved'] for x in rr)
   ag['compression_cost_regressions']=sum(x['compression_cost_regressions'] for x in rr) if all(x['compression_cost_regressions'] is not None for x in rr) else None
  if paired:
   ag['paired_seeds']=len(paired);ag['paired_transfer_U_ratio']=sum(x['transfer_U'] for x in paired)/sum(ref[x['seed']]['transfer_U'] for x in paired)
   ag['paired_transfer_U_median_ratio']=statistics.median(x['transfer_U']/ref[x['seed']]['transfer_U'] for x in paired)
   ag['paired_transfer_solved_delta']=sum(x['transfer_solved']-ref[x['seed']]['transfer_solved'] for x in paired)
  ag['population_complete']=len(rr)==20
  aggregates[arm]=ag
 status=dict(aggregates=aggregates,completed=len(rows),missing=missing,gate1='NOT_EVALUATED: requires complete matrix, cold audits and preregistered checks')
 (out/'status.json').write_text(json.dumps(status,indent=2));print(json.dumps(status,indent=2))
if __name__=='__main__':main()
