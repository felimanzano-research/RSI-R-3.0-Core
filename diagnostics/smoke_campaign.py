#!/usr/bin/env python3
"""Short campaign parity and semantic audit, not a population test."""
import sys,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'rsi_r_2'))
from campaign import run_campaign,strip_timing_fields,compute_lineage_digest,audit_campaign
from rsi import RSIConfig

def clean(x):
    if isinstance(x,dict):return {k:clean(v) for k,v in x.items() if k not in ('resource_cost','learning_cost','lineage_digest')}
    if isinstance(x,(tuple,list)):return [clean(v) for v in x]
    return x
cfg=RSIConfig(seed=60332,generations=2,bank_size=2,task_budget=100,transfer_budget=150,meta_budget=40,meta_limit=6,max_evals=2,use_stitch=False)
a=run_campaign(cfg,include_baselines=False).record()
b=run_campaign(cfg,include_baselines=False,meter_resources=True).record()
parity=strip_timing_fields(clean(a))==strip_timing_fields(clean(b))
digest=compute_lineage_digest(b)==b['lineage_digest'];checks=audit_campaign(b)
assert parity and digest
print(json.dumps(dict(generations=2,bank_size=2,parity=parity,digest=digest,audit_checks=checks),indent=2))
