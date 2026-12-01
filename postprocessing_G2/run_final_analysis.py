#!/usr/bin/env python3
"""Verify all 40 archives; parallel disjoint shards; only complete matrix for gate."""
import argparse, concurrent.futures, json, time
from pathlib import Path
from summarize_G2_meta import summarize,SEEDS,ARMS
ROOT=Path(__file__).resolve().parents[1]

def shard(args):
    root,arm,seed=args
    p=root/arm/str(seed)
    while not ((p/'campaign.json.gz').is_file() and (p/'summary.json').is_file()):time.sleep(4)
    result=summarize(root,(seed,),(arm,))
    assert not result['missing'] and result['groups'][arm]['completed']==1
    return arm,result['groups'][arm]['rows'][0]

def run(root,workers):
    rows={a:[] for a in ARMS}; jobs=[(root,a,s) for a in ARMS for s in SEEDS]
    with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as p:
        for a,row in p.map(shard,jobs):
            rows[a].append(row); print(a,row['seed'],'verified',flush=True)
    groups={}
    for a,v in rows.items():
        totals={k:sum(r[k] for r in v) for k in ('transfer_solved','transfer_U','held_solved','held_U','learning_U','commit_failures','meta_mutations','assays','assay_complete','assay_informative','assay_U','library_rollbacks','nonnull_transitions')}
        totals['promoted_seeds']=sum(bool(r['promotions']) for r in v)
        groups[a]=dict(completed=len(v),totals=totals,rows=v)
    t,f=(groups[a]['totals'] for a in ARMS)
    gate=dict(population_complete=True,noninferiority=(t['transfer_solved']>=83 and t['transfer_U']<=11_239_388_593),acquisition=t['promoted_seeds']>=3,commit_and_freeze=t['commit_failures']==f['commit_failures']==f['meta_mutations']==0,transplant=None,cold_audit=None)
    gate['gate_2_meta']='NO_GO_QUANTITATIVE' if not all(gate[k] for k in ('noninferiority','acquisition','commit_and_freeze')) else 'PENDING_EXTERNAL_AND_COLD_AUDIT'
    return dict(groups=groups,missing=[],gate=gate)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--population',type=Path,default=ROOT/'results_G2_meta');p.add_argument('--workers',type=int,default=2);p.add_argument('--out',type=Path,required=True);a=p.parse_args();r=run(a.population,a.workers);a.out.write_text(json.dumps(r,indent=2)+'\n')
