#!/usr/bin/env python3
"""Diagnostic profiling of fixed A2 bank prefixes; does not promote or train."""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from policy import ANCESTOR,Policy
from core import V
from task_families import banks,make_val_bridge,make_bank
from tasks import evaluate,observational_projection
from resource_meter import Ledger,scope
from run_capped_population import WEIGHTS
from stitch import EMPTY_LIBRARY
seed=60332;b=banks(seed,0,6,3);bridge0=make_val_bridge(seed,6,3)
excluded=[t['expected'] for k in ('development','validation','held') for t in b[k]]
train=make_bank(f'G2_A2_inner_v1:{seed}:train',3,3,excluded=excluded)
val=make_bank(f'G2_A2_inner_v1:{seed}:val',3,3,excluded=excluded+[t['expected'] for t in train])
bridge=make_bank(f'G2_A2_inner_v1:{seed}:bridge',3,4,excluded=[t['expected'] for t in tuple(b['transfer'])+bridge0])
# Fixed diagnostic grid; no selecting tasks, same prefixes in each cell.
rr=[]
for budget,refine,banks0 in [(150,40,('dev','val')),(150,0,('dev','val')),(100,0,('dev','val')),(350,40,('bridge',)),(350,0,('bridge',)),(250,0,('bridge',))]:
    for key in banks0:
        bb={'dev':train[:2],'val':val[:2],'bridge':bridge[:2]}[key]
        for t in bb:
            with scope(Ledger(WEIGHTS,6_500_000_000)) as l:
                r=observational_projection(evaluate(ANCESTOR,(t,),dual_library=EMPTY_LIBRARY,budget=budget,anytime_refine_budget=refine,active_limit=2,record_traces=key=='dev'))
            rr.append(dict(bank=key,id=t['id'],budget=budget,refine=refine,U=l.spent,consistent=r['consistent'],expanded=r['total_expansions']))
(ROOT/'logs/G2_A3/cost_probe.json').write_text(json.dumps(rr,indent=2));print(json.dumps(rr,indent=2))
