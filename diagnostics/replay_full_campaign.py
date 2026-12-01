#!/usr/bin/env python3
"""Reexecute an already completed seed from G0 to G20, with process restarts.
Scratch output only; does not add a population member. Can rerun on same scratch.
"""
import argparse,gzip,json,os,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from run_capped_population import verify_campaign,sha,file_sha
from replay_checkpoints import logical

def main():
 p=argparse.ArgumentParser();p.add_argument('seed',type=int,choices=(60332,60333,60334,60335));p.add_argument('--scratch',required=True);p.add_argument('--report',required=True);p.add_argument('--slice',type=int,default=5);a=p.parse_args()
 scratch=Path(a.scratch).resolve();original=(ROOT/'results_F_capped').resolve()
 if scratch==original or original in scratch.parents:raise ValueError('scratch cannot be the population')
 src=original/'F_bridge'/str(a.seed)/'campaign.json.gz';dest=scratch/'F_bridge'/str(a.seed)/'campaign.json.gz';t=time.monotonic();calls=0
 # A completed seed is never rerun in the real population.
 for i in range(20):
  if dest.exists() and dest.with_name('summary.json').exists():break
  cmd=[sys.executable,'-B',str(ROOT/'run_capped_population.py'),'--out',str(scratch),'--variants','F_bridge','--seeds',str(a.seed),'--allow-partial-development','--workers','1','--max-generations-per-job',str(a.slice)]
  subprocess.run(cmd,cwd=ROOT,check=True,env={**os.environ,'PYTHONHASHSEED':str(i+1)});calls+=1
 with gzip.open(src,'rt') as f:ref=json.load(f)
 with gzip.open(dest,'rt') as f:got=json.load(f)
 verify_campaign(got);expected=sha(logical(ref));actual=sha(logical(got));ok=expected==actual and ref['semantic_digest']==got['semantic_digest'];report=dict(seed=a.seed,passed=ok,generations=len(got['transitions']),process_invocations=calls,elapsed_wall_s=time.monotonic()-t,expected_semantic_digest=ref['semantic_digest'],actual_semantic_digest=got['semantic_digest'],expected_logical_sha=expected,actual_logical_sha=actual,expected_learning_U=ref['learning_U'],actual_learning_U=got['learning_U'],original_archive_sha256=file_sha(src),replay_archive_sha256=file_sha(dest),all_rows_equal=[sha(logical(x))==sha(logical(y)) for x,y in zip(ref['transitions'],got['transitions'])]);Path(a.report).write_text(json.dumps(report,indent=2));print(json.dumps(report),flush=True)
 if not ok:raise SystemExit(1)
if __name__=='__main__':main()
