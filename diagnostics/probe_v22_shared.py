#!/usr/bin/env python3
"""One fixed diagnostic pair; no evolutionary population or promotion."""
import argparse,gzip,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'rsi_r_2')]
from core import V
from policy import ANCESTOR,Policy
from stitch import DualLibrary,EMPTY_LIBRARY
from task_families import banks,make_val_bridge,make_bank
from meta_search import evolve_policy
from resource_meter import Ledger,scope
from productivity_assay import run_meta_productivity_assay_shared
from campaign import strip_timing_fields
p=argparse.ArgumentParser();p.add_argument('--base',type=Path,required=True);p.add_argument('--snapshot',choices=['ancestor','evolved'],required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--flip-hidden',action='store_true');p.add_argument('--verify-reference',action='store_true');args=p.parse_args()
seed=60332;b=banks(seed,0,6,3);outer=make_val_bridge(seed,6,3)
# Preserve actual A.3 diagnostic banks for comparison. Not an independent
# confirmation, nor the bank provisioner for a future population.
ex=[t['expected'] for k in ('development','validation','held') for t in b[k]]
train=make_bank(f'G2_A2_inner_v1:{seed}:train',3,3,excluded=ex)
val=make_bank(f'G2_A2_inner_v1:{seed}:val',3,3,excluded=ex+[t['expected'] for t in train])
bridge=make_bank(f'G2_A2_inner_v1:{seed}:bridge',3,4,excluded=[t['expected'] for t in tuple(b['transfer'])+outer])
train,val,bridge=train[:2],val[:2],bridge[:2]
assert len({tuple(t['expected']) for t in train+val+bridge})==6
if args.flip_hidden:
    import copy
    train,val,bridge=copy.deepcopy((train,val,bridge))
    for t in train+val+bridge:
        t['expected']=tuple(v if t['observed_mask']>>i&1 else 1-v for i,v in enumerate(t['expected']))
if args.snapshot=='evolved':
    h=json.load(gzip.open(args.base/f'results_F_escape/F_escape/{seed}/campaign.json.gz','rt'))
    st=h['transitions'][-1]['state'];snapshot=Policy.from_record(st['policy']);lib=DualLibrary.from_record(st['library'])
else:snapshot,lib=ANCESTOR,EMPTY_LIBRARY
# Externally chosen mechanism solely to exercise the diagnostic.
meta_q=V('bound') if snapshot.meta_queue != V('bound') else V('cost')
candidate=Policy(*snapshot.components[:5],meta_q,extra_ops=lib.meta_extra_ops)
with scope(Ledger((576,373,635),1_200_000_000)) as l:
    r=run_meta_productivity_assay_shared(snapshot,snapshot,candidate,lib,train,val,bridge,learner=evolve_policy)
assert r['parent_U']==l.spent
r.update(seed=seed,snapshot=args.snapshot,parent=l.record(),diagnostic=True)
args.out.parent.mkdir(parents=True,exist_ok=True);args.out.write_text(json.dumps(strip_timing_fields(r),indent=2))
print('snapshot',args.snapshot,'shared',r['shared']['U'],'total',r['parent_U'],'complete',r['assay_complete'],'informative',r['informative'],'accepted',r['accepted'])
for a in r['arms']:
    print(a['arm'],a['learning']['U'],a['bridge_cost']['U'],a['evaluated_candidates'],a['learning_truncated'],None if a['bridge_obs'] is None else a['bridge_obs']['consistent'])

if args.verify_reference and r['shared_obs'] is not None:
    from tasks import evaluate,observational_projection
    from productivity_assay import compose_mechanism
    from core import clear_caches
    # Separate diagnostic accounting, not part of the production assay.
    with scope(Ledger((576,373,635),1_200_000_000)) as extra:
        clear_caches();pol=compose_mechanism(snapshot,candidate,lib)
        d=observational_projection(evaluate(pol,train,dual_library=lib,budget=150,anytime_refine_budget=40,record_traces=True))
        v=observational_projection(evaluate(pol,val,dual_library=lib,budget=150,anytime_refine_budget=40,record_traces=False))
    for key,summary in [('dev',d),('val',v)]:
        orig=dict(r['shared_obs'][key],policy_id=pol.key)
        assert strip_timing_fields(orig)==strip_timing_fields(summary),key
    check=dict(equal_dev=True,equal_val=True,independent_counterfactual_meter=extra.record(),
               independent_bank_U={'dev':d['resource_cost']['U'],'val':v['resource_cost']['U']},
               shared_bank_U={k:s['resource_cost']['U'] for k,s in r['shared_obs'].items()})
    args.out.with_suffix('.reference_check.json').write_text(json.dumps(check,indent=2));print('independent reference exact equality',check)
