#!/usr/bin/env python3
"""Measure journal writes on genuine historical records; no learning is executed."""
import argparse,gzip,json,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from checkpoint_manager import CheckpointManager,identity
from run_capped_population import RSIConfig,VERSION,WEIGHTS,semantic_digest,verify_campaign

def main():
 p=argparse.ArgumentParser();p.add_argument('seed',type=int,choices=(60332,60333,60334,60335));p.add_argument('--out',required=True);a=p.parse_args()
 with gzip.open(ROOT/'results_F_capped'/'F_bridge'/str(a.seed)/'campaign.json.gz','rt') as f:r=json.load(f)
 verify_campaign(r);cfg=RSIConfig.from_record(r['config']);rows=[]
 with tempfile.TemporaryDirectory() as d:
  m=CheckpointManager(Path(d)/'checkpoint.sqlite3',identity(cfg,r['generation_u_limit'],r['campaign_u_limit'],VERSION,WEIGHTS));cpu=0
  for g,row in enumerate(r['transitions']):
   cpu+=row['cpu_ns'];prefix=dict(r,transitions=r['transitions'][:g+1],cpu_ns=cpu)
   start=time.monotonic_ns();c=time.process_time_ns();m.save(prefix);rows.append(dict(generation=g,cpu_ns=time.process_time_ns()-c,wall_ns=time.monotonic_ns()-start,bytes=m.path.stat().st_size))
  start=time.monotonic_ns();c=time.process_time_ns();got=m.load();load_cpu=time.process_time_ns()-c;load_wall=time.monotonic_ns()-start
  got['semantic_digest']=semantic_digest(got);verify_campaign(got);assert got['semantic_digest']==r['semantic_digest']
 result=dict(seed=a.seed,method='historical-record-only append benchmark',writes=rows,total_write_cpu_ns=sum(x['cpu_ns'] for x in rows),total_write_wall_ns=sum(x['wall_ns'] for x in rows),max_write_cpu_ns=max(x['cpu_ns'] for x in rows),load_cpu_ns=load_cpu,load_wall_ns=load_wall,source_campaign_cpu_ns=r['cpu_ns'],semantic_digest_equal=True)
 Path(a.out).write_text(json.dumps(result,indent=2));print(json.dumps({k:v for k,v in result.items() if k!='writes'}))
if __name__=='__main__':main()
