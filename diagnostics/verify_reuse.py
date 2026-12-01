#!/usr/bin/env python3
"""Verify historical files and abstract caps; does not execute any campaign."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from run_capped_population import file_sha,sha,WEIGHTS,GEN_LIMIT,CAM_LIMIT
from run_metered_population import KINDS,WEIGHT_KINDS

def main():
 p=argparse.ArgumentParser();p.add_argument('--source',required=True);p.add_argument('--out',required=True);a=p.parse_args();rows=[]
 root=Path(a.source)
 for arm in ('A_R21_no_stitch','H_E1_no_stitch'):
  for seed in range(60332,60352):
   d=root/arm/str(seed);sm=json.loads((d/'summary.json').read_text());archive=d/'campaign.json.gz'
   assert sm['archive_sha256']==file_sha(archive) and all(sm['parity']) and len(sm['rows'])==20
   assert tuple(sm['spec']['weights'])==WEIGHTS and sm['spec']['limit'] is None
   assert sm['metering_digest']==sha([{k:v for k,v in x.items() if k not in ('learning_cpu_ns','rss_mb')} for x in sm['rows']])
   total=0;eligible=True;min_margin=None
   for row in sm['rows']:
    for key in ('learning','held','transfer'):
     v=row[key];assert v['U']==sum(v[k]*w for k,w in zip(WEIGHT_KINDS,WEIGHTS))
    cap=min(GEN_LIMIT,CAM_LIMIT-total);reserve=min(250_000_000,cap//10) if arm.startswith('H') else 0
    cost=row['learning']['U'];margin=cap-reserve-cost;eligible &= margin>=0
    min_margin=margin if min_margin is None else min(min_margin,margin);total+=cost
   rows.append(dict(arm=arm,seed=seed,archive_sha256=sm['archive_sha256'],metering_digest=sm['metering_digest'],lineage_digest=sm['lineage_digest'],max_generation_U=max(x['learning']['U'] for x in sm['rows']),learning_U=total,minimum_margin_to_reserved_ceiling=min_margin,arithmetically_reusable=bool(eligible)))
 out=dict(weights=WEIGHTS,generation_limit=GEN_LIMIT,campaign_limit=CAM_LIMIT,commit_reserve_max=250_000_000,rows=rows,eligible=sum(x['arithmetically_reusable'] for x in rows),not_eligible=[dict(arm=x['arm'],seed=x['seed']) for x in rows if not x['arithmetically_reusable']],note='Arithmetic eligibility only; capped control semantics also require parity tests.')
 Path(a.out).write_text(json.dumps(out,indent=2));print(json.dumps({k:v for k,v in out.items() if k!='rows'},indent=2))
if __name__=='__main__':main()
