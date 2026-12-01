#!/usr/bin/env python3
"""Precommitted A.2 diagnostic, not population or Gate 2 evidence."""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from core import V
from policy import ANCESTOR,Policy
from stitch import EMPTY_LIBRARY
from task_families import banks,make_val_bridge,make_bank
from meta_search import evolve_policy
from resource_meter import Ledger,scope
from productivity_assay import run_productivity_assay
from run_capped_population import WEIGHTS
from campaign import strip_timing_fields
seed=60332
b=banks(seed,0,6,3); bridge0=make_val_bridge(seed,6,3)
# Provisioning only: no labels enter mechanism selection.
excluded=[t['expected'] for k in ('development','validation','held') for t in b[k]]
train=make_bank(f'G2_A2_inner_v1:{seed}:train',3,3,excluded=excluded)
val=make_bank(f'G2_A2_inner_v1:{seed}:val',3,3,excluded=excluded+[t['expected'] for t in train])
bridge=make_bank(f'G2_A2_inner_v1:{seed}:bridge',3,4,excluded=[t['expected'] for t in tuple(b['transfer'])+bridge0])
assert len({tuple(t['expected']) for t in train+val+bridge})==9
candidate=Policy(*ANCESTOR.object_components,V('gain'),ANCESTOR.hindsight,ANCESTOR.meta_queue)
with scope(Ledger(WEIGHTS,6_500_000_000)) as l:
    r=run_productivity_assay(ANCESTOR,ANCESTOR,candidate,EMPTY_LIBRARY,train,val,bridge,
        learner=evolve_policy,learning_u_limit=900_000_000,bridge_u_limit=600_000_000,
        task_budget=300,bridge_budget=500,meta_budget=40,max_evals=3,acquire_library=True)
assert l.spent==r['parent_U']
r['parent']=l.record();r['seed']=seed;r['note']='Diagnostic externally specified library slot; not acquired second-order mechanism.'
(ROOT/'logs/G2_A2/assay.json').write_text(json.dumps(strip_timing_fields(r),indent=2))
for a in r['arms']:
    print(a['arm'],a['learning']['U'],a['bridge_cost']['U'],None if a['bridge_obs'] is None else a['bridge_obs']['consistent'],a['acquisition']['reason'],a['acquisition'].get('corpus_size'),len(a['acquisition'].get('candidates',[])))
print('parent',l.spent)
