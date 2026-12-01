#!/usr/bin/env python3
"""Production-config transition from a sealed historical prefix; validation only."""
import argparse, gzip, json, sys, tempfile, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from run_capped_population import run_capped,verify_campaign,semantic_digest,sha,RSIConfig,VERSION,WEIGHTS
from checkpoint_manager import CheckpointManager,identity
TIMING={'cpu_ns','scheduler_cpu_ns','rss_mb','measured_learning_cpu_ns','provisioning_cpu_ns','learning_cpu_ns','provision_cpu_ns'}
def logical(x):
    if isinstance(x,dict):return {k:logical(v) for k,v in x.items() if k not in TIMING|{'semantic_digest'}}
    if isinstance(x,(tuple,list)):return [logical(v) for v in x]
    return x

def main():
    p=argparse.ArgumentParser();p.add_argument('arm');p.add_argument('seed',type=int);p.add_argument('generation',type=int,help='zero-based next generation');p.add_argument('--out',required=True);a=p.parse_args()
    src=ROOT/'results_F_capped'/a.arm/str(a.seed)/'campaign.json.gz'
    with gzip.open(src,'rt') as f: historical=json.load(f)
    verify_campaign(historical);g=a.generation
    if not 1<=g<len(historical['transitions']):p.error('requires nonempty historical prefix')
    cfg=RSIConfig.from_record(historical['config']);gl=historical['generation_u_limit'];cl=historical['campaign_u_limit']
    prefix=dict(historical,transitions=historical['transitions'][:g]);prefix['learning_U']=prefix['transitions'][-1]['campaign_spent'];prefix['hard_commit_failures']=sum(x['status']=='commit_failure' for x in prefix['transitions']);prefix['cpu_ns']=sum(x['cpu_ns'] for x in prefix['transitions']);prefix['semantic_digest']=semantic_digest(prefix)
    verify_campaign(prefix,partial=True)
    with tempfile.TemporaryDirectory() as d:
        m=CheckpointManager(Path(d)/'checkpoint.sqlite3',identity(cfg,gl,cl,VERSION,WEIGHTS));m.save(prefix)
        size=m.path.stat().st_size;import_cpu=m.io_cpu_ns;t=time.process_time_ns();res=run_capped(cfg,gl,cl,checkpoint=m,max_generations=1);elapsed=time.process_time_ns()-t
        got=res['transitions'][-1];expected=historical['transitions'][g]
        a_sha=sha(logical(got));e_sha=sha(logical(expected));ok=a_sha==e_sha
        report=dict(arm=a.arm,seed=a.seed,generation=g,passed=ok,expected_sha=e_sha,actual_sha=a_sha,expected_learning=expected['learning'],actual_learning=got['learning'],expected_status=expected['status'],actual_status=got['status'],expected_state=expected['state_sha256'],actual_state=got['state_sha256'],checkpoint_bytes=size,elapsed_cpu_ns=elapsed,checkpoint_import_cpu_ns=import_cpu,checkpoint_io_cpu_ns=m.io_cpu_ns-import_cpu,actual_generation_cpu_ns=got['cpu_ns'])
        if g==cfg.generations-1:report['final_digest_equal']=res['semantic_digest']==historical['semantic_digest'];ok=ok and report['final_digest_equal'];report['passed']=ok
        Path(a.out).write_text(json.dumps(report,indent=2));print(json.dumps(report),flush=True)
        if not ok:raise SystemExit(1)
if __name__=='__main__':main()
