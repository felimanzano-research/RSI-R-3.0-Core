#!/usr/bin/env python3
"""Exercise the acquisition path independently; historical corpus, not an inner assay result."""
import gzip,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from core import V
from policy import Policy
from stitch import DualLibrary
from task_families import banks,make_bank
from productivity_assay import contextual_acquisition_step
from resource_meter import Ledger,scope
from run_capped_population import WEIGHTS
from campaign import strip_timing_fields
seed=60332
h=json.load(gzip.open(ROOT/f'results_F_escape/F_escape/{seed}/campaign.json.gz','rt'))
st=h['transitions'][-1]['state'];base=Policy.from_record(st['policy']);lib=DualLibrary.from_record(st['library'])
pol=Policy(*base.object_components,V('gain'),base.hindsight,base.meta_queue,extra_ops=lib.meta_extra_ops)
b=banks(seed,0,6,3);excluded=[t['expected'] for k in ('development','validation','held') for t in b[k]]
val=make_bank(f'G2_A2_acquisition_probe:{seed}',3,3,excluded=excluded)
obs={'rows':[dict(consistent=True,term=t) for t in st['corpus']]}
with scope(Ledger(WEIGHTS,900_000_000)) as l:
    out,report=contextual_acquisition_step(pol,lib,obs,val,task_budget=300,active_limit=2)
assert l.spent==report['total_cost']['U']
assert report['candidates'] and report['proposed_names']
(ROOT/'logs/G2_A2/acquisition_probe.json').write_text(json.dumps(strip_timing_fields(dict(seed=seed,note='Independent probe using real historical corpus; not successful inner learning.',parent=l.record(),report=report)),indent=2))
print('corpus',report['corpus_size'],'candidates',len(report['candidates']),'proposed',report['proposed_names'],'decision',report['reason'],'U',l.spent)
