#!/usr/bin/env python3
"""Re-evaluate historical G admission states under strict guard, no new lineage."""
import argparse,gzip,json,sys,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from rsi import RSIConfig,update_dev_corpus,update_policy_archive,guarded_library_step
from resource_meter import Ledger,scope
from policy import Policy
from stitch import DualLibrary
from tasks import evaluate
from task_families import banks,make_val_bridge
from core import tuples
from run_capped_population import WEIGHTS

def replay(zpath,seed,n):
 with zipfile.ZipFile(zpath) as z:
  r=json.loads(gzip.decompress(z.read(f'results_E1/G_E1/{seed}/campaign.json.gz')))
 old=r['generations'][n-1];prev=r['generations'][n-2];cfg=RSIConfig.from_record(r['config']).with_overrides(gate_mode='pareto_u',use_val_bridge=True,stitch_guard_mode='strict_u')
 lib=DualLibrary.from_record(old['initial_library']);pol=Policy.from_record(old['meta_search']['promoted'],fallback_extra_ops=lib.meta_extra_ops)
 arc=tuple(Policy.from_record(x,fallback_extra_ops=lib.meta_extra_ops) for x in prev['policy_archive'])
 b=banks(seed,n-1,cfg.bank_size,cfg.width,cfg.task_max_depth,cfg.contract,cfg.family);bridge=make_val_bridge(seed)
 with scope(Ledger(WEIGHTS)) as l:
  mid=update_policy_archive(arc,candidate_policies=(pol,),dual_library=lib,compress=False,max_archive_size=cfg.max_archive_size)
  corpus=update_dev_corpus(tuples(prev['dev_corpus']),old['meta_search']['promoted_dev_obs'],dual_library=lib,max_corpus_size=cfg.max_corpus_size)
  ref=evaluate(pol,b['validation'],dual_library=lib,contract=cfg.contract,max_depth=cfg.task_max_depth,budget=cfg.task_budget,anytime_refine_budget=cfg.anytime_refine_budget,record_traces=False,verify_vm=cfg.verify_vm)
  res=guarded_library_step(pol,lib,dev_corpus=corpus,development_bank=b['development'],validation_bank=b['validation'],bridge_bank=bridge,policy_archive=mid,baseline_val_summary=ref,config=cfg)
 out=dict(seed=seed,generation=n,historical_proposed=old['library_step']['proposed_task'],historical_admitted=old['library_step']['admitted_task'],strict_proposed=list(res.proposed_task),strict_admitted=list(res.admitted_task),strict_reason=res.guard_reason,strict_passed=res.guard_passed,logical_cost=l.snapshot(),library_step=res.record())
 return out
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--phase0-zip',required=True);p.add_argument('--out',required=True);a=p.parse_args();rows=[replay(a.phase0_zip,60338,8),replay(a.phase0_zip,60340,12)];Path(a.out).write_text(json.dumps(rows,indent=2));print(json.dumps([{k:v for k,v in x.items() if k!='library_step'} for x in rows],indent=2))
