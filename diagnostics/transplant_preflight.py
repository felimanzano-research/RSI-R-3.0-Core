#!/usr/bin/env python3
"""Four-arm causal-transplant *mechanics* on one frozen F_escape state.
This is not Gate 2: F_escape has no contextual learned library and no G2 population.
"""
import gzip,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from policy import ANCESTOR,Policy
from stitch import DualLibrary
from task_families import banks,make_val_bridge
from meta_search import evolve_policy
from resource_meter import Ledger,scope
from productivity_assay import run_productivity_assay
from run_capped_population import WEIGHTS
from campaign import strip_timing_fields

seed=60332
h=json.load(gzip.open(ROOT/f'results_F_escape/F_escape/{seed}/campaign.json.gz','rt'))
st=h['transitions'][-1]['state'];E=Policy.from_record(st['policy']);lib=DualLibrary.from_record(st['library'])
# Only diagnostic development and bridge; fixed before execution.
train=banks(seed,0,6,3)['development'];bridge=make_val_bridge(seed,6,3)
kwargs=dict(learner=evolve_policy,learning_u_limit=850_000_000,bridge_u_limit=750_000_000,
            task_budget=150,bridge_budget=900,depth=2,meta_budget=40,meta_limit=24,max_evals=3,active_limit=2)
with scope(Ledger(WEIGHTS,6_500_000_000)) as parent:
    a=run_productivity_assay(ANCESTOR,ANCESTOR,E,lib,train[:3],train[3:],bridge,**kwargs)
    e=run_productivity_assay(E,ANCESTOR,E,lib,train[:3],train[3:],bridge,**kwargs)
    assert parent.spent==a['parent_U']+e['parent_U']
    out=dict(schema='G2_transplant_preflight_v1',seed=seed,source='F_escape G20',parent=parent.record(),ancestral_resolver=a,evolved_resolver=e,arms={name:arm for name,arm in zip(('AA','AE','EA','EE'),a['arms']+e['arms'])},note='Diagnostic only; no G2-acquired mechanism, one seed.')
(ROOT/'logs/G2_preflight/transplant.json').write_text(json.dumps(strip_timing_fields(out),indent=2))
for name,arm in out['arms'].items():print(name,'learn_U',arm['learning']['U'],'bridge_U',arm['bridge_cost']['U'],'consistent',None if arm['bridge_obs'] is None else arm['bridge_obs']['consistent'],'promoted',arm['promoted'],'evaluated',arm['evaluated_candidates'],'reason',arm['reason'])
print('parent',out['parent']['U'])
