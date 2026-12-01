#!/usr/bin/env python3
"""One actual historical transition from a frozen branch, no population writes."""
import gzip,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from rsi import RSIConfig
from run_capped_population import run_capped,semantic_digest,sha,GEN_LIMIT,CAM_LIMIT,VERSION,WEIGHTS
from checkpoint_manager import CheckpointManager,identity
from tempfile import TemporaryDirectory

def clean(x):
    if isinstance(x,dict):return {k:clean(v) for k,v in x.items() if k not in ('semantic_digest','cpu_ns','scheduler_cpu_ns','learning_cost','rss_mb','measured_learning_cpu_ns','provisioning_cpu_ns')}
    if isinstance(x,(tuple,list)):return [clean(v) for v in x]
    return x
arm=sys.argv[1];folder='results_F_capped' if arm=='F_bridge' else 'results_F_escape';assert arm in ('F_bridge','F_escape')
h=json.load(gzip.open(ROOT/folder/arm/'60332'/'campaign.json.gz','rt'));cfg=RSIConfig.from_record(h['config'])
with TemporaryDirectory() as d:
    m=CheckpointManager(Path(d)/'checkpoint.sqlite3',identity(cfg,GEN_LIMIT,CAM_LIMIT,VERSION,WEIGHTS));a=run_capped(cfg,checkpoint=m,max_generations=1)
expected=dict(h,transitions=h['transitions'][:1],learning_U=h['transitions'][0]['campaign_spent'],hard_commit_failures=int(h['transitions'][0]['status']=='commit_failure'))
assert sha(clean(a))==sha(clean(expected)) and semantic_digest(a)==semantic_digest(expected)
assert a['transitions'][0]['learning']==h['transitions'][0]['learning']
out=dict(arm=arm,seed=60332,generations=1,semantic_digest=a['semantic_digest'],logical_sha256=sha(clean(a)),learning_U=a['learning_U'])
print(json.dumps(out,indent=2))
