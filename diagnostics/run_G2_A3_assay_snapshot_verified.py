#!/usr/bin/env python3
"""One bounded paired diagnostic, no population or promotion."""
import gzip,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from core import V
from policy import ANCESTOR,Policy
from stitch import EMPTY_LIBRARY,DualLibrary
from task_families import banks,make_val_bridge,make_bank
from meta_search import evolve_policy
from resource_meter import Ledger,scope
from productivity_assay import run_productivity_assay
from run_capped_population import WEIGHTS
from campaign import strip_timing_fields
seed=60332;b=banks(seed,0,6,3);bridge0=make_val_bridge(seed,6,3)
excluded=[t['expected'] for k in ('development','validation','held') for t in b[k]]
train=make_bank(f'G2_A2_inner_v1:{seed}:train',3,3,excluded=excluded)
val=make_bank(f'G2_A2_inner_v1:{seed}:val',3,3,excluded=excluded+[t['expected'] for t in train])
bridge=make_bank(f'G2_A2_inner_v1:{seed}:bridge',3,4,excluded=[t['expected'] for t in tuple(b['transfer'])+bridge0])
train,val,bridge=train[:2],val[:2],bridge[:2]
assert len({tuple(t['expected']) for t in train+val+bridge})==6
h=json.load(gzip.open(ROOT/f'results_F_escape/F_escape/{seed}/campaign.json.gz','rt'))
st=h['transitions'][-1]['state'];snapshot=Policy.from_record(st['policy']);lib=DualLibrary.from_record(st['library'])
assert not lib.task_primitives
candidate=Policy(*snapshot.object_components,V('gain'),snapshot.hindsight,snapshot.meta_queue,extra_ops=lib.meta_extra_ops)
with scope(Ledger(WEIGHTS,1_200_000_000)) as l:
    r=run_productivity_assay(snapshot,snapshot,candidate,lib,train,val,bridge,
        learner=evolve_policy,learning_u_limit=300_000_000,acquisition_u_limit=90_000_000,bridge_u_limit=205_000_000,
        task_budget=150,bridge_budget=350,meta_budget=20,max_evals=2,acquire_library=True,evidence_mode=True,anytime_refine_budget=40)
assert l.spent==r['parent_U']
r['parent']=l.record();r['seed']=seed;r['note']='Diagnostic after ancestral failure: historical G20 snapshot, reference historical, candidate external; no population.'
(ROOT/'logs/G2_A3/assay_snapshot_verified.json').write_text(json.dumps(strip_timing_fields(r),indent=2))
for a in r['arms']:
    print(a['arm'],a['learning']['U'],a['learning']['denied'],a['acquisition_cost']['U'],a['acquisition']['reason'],a['bridge_cost']['U'],None if a['bridge_obs'] is None else a['bridge_obs']['consistent'],a['evaluated_candidates'])
print('parent',l.spent)
