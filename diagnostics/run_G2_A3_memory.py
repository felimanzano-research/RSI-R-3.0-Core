#!/usr/bin/env python3
"""A.3: learn eligibility on prior val, then freeze before bridge episodes."""
import argparse,gzip,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from core import V,tuples
from policy import Policy
from stitch import DualLibrary,extract_task_candidates,score_and_admit,audit_dual_library
from task_families import banks,make_val_bridge
from tasks import evaluate,observational_projection,audit_contextual_evaluation
from productivity_assay import validate_contextual_macro
from resource_meter import Ledger,scope
from phase_law import amortization
from campaign import strip_timing_fields
from run_capped_population import WEIGHTS
p=argparse.ArgumentParser();p.add_argument('--seed',type=int,choices=(60332,60336,60348),required=True);seed=p.parse_args().seed
h=json.load(gzip.open(ROOT/f'results_F_escape/F_escape/{seed}/campaign.json.gz','rt'))
st=h['transitions'][-1]['state'];base=Policy.from_record(st['policy']);corpus=tuple(tuples(x) for x in st['corpus'])
lib=DualLibrary.from_record(st['library']);pol=Policy(*base.object_components,V('gain'),base.hindsight,base.meta_queue,extra_ops=lib.meta_extra_ops)
with scope(Ledger(WEIGHTS,6_500_000_000)) as d:
    candidates=extract_task_candidates(corpus,lib,policy=pol,max_candidates=6,assay_tasks=())
    accepted,decisions,_=score_and_admit(pol,candidates,max_admit=2);retained=lib
    for c in accepted:retained=retained.add_task_candidate(c)
    record=retained.record();checks=audit_dual_library(record);candidate_records=[c.record() for c in candidates]
val=banks(seed,19,6,3)['validation'];bridge=make_val_bridge(seed,6,3)
assert not set(t['id'] for t in val)&set(t['id'] for t in bridge)
with scope(Ledger(WEIGHTS,6_500_000_000)) as guard:
    evidence={p.name:validate_contextual_macro(pol,retained,p.name,val,task_budget=500,active_limit=2,anytime_refine_budget=80) for p in retained.task_primitives[len(lib.task_primitives):] if p.arity<=2}
# Frozen JSON round-trip, no update from the evaluation bank.
evidence=json.loads(json.dumps(evidence))
results=[]
for t in bridge:
    row=dict(id=t['id'],arms={})
    for arm,lib0,limit,extra in [('no_memory',lib,None,{}),('global',retained,None,{}),('contextual',retained,2,{'activation_evidence':evidence})]:
        with scope(Ledger(WEIGHTS)) as l:
            ev=evaluate(pol,(t,),dual_library=lib0,budget=900,anytime_refine_budget=80,active_limit=limit,record_traces=False,**extra)
        obs=strip_timing_fields(observational_projection(ev));ctx=obs.get('contextual_memory',{}).get('episodes',{}).get(t['id'])
        if ctx is not None:audit_contextual_evaluation(json.loads(json.dumps(ev)),(t,),pol,dual_library=lib0)
        row['arms'][arm]=dict(U=l.spent,consistent=obs['consistent'],dag=obs['consistent_dag_gates'],nodes=obs['consistent_compressed_nodes'],expanded=obs['total_expansions'],activation_U=ctx['activation_cost']['U'] if ctx else 0,active=ctx['visible_productions'] if ctx else None,context=ctx)
    results.append(row)
comparisons={}
for ref in ('no_memory','global'):
    pairs=[dict(id=r['id'],reference_U=r['arms'][ref]['U'],active_U=r['arms']['contextual']['U'],activation_U=r['arms']['contextual']['activation_U']) for r in results]
    # Global uses the same discovered catalog. Guard is an extra cost of A3.
    comparisons[ref]=amortization(pairs,discovery_U=d.spent if ref=='no_memory' else 0,other_maintenance_U=guard.spent)
report=dict(schema='G2_A3_empirical_abstention_v1',seed=seed,source_policy=base.record(),external_library_policy=pol.record(),corpus_size=len(corpus),D_U=d.spent,discovery=d.record(),guard_U=guard.spent,guard=guard.record(),retained_library=record,cert_checks=checks,candidates=candidate_records,admission_decisions=decisions,validation_ids=[t['id'] for t in val],evidence=evidence,episodes=results,amortization=comparisons,note='Catalog retains rejected definitions for diagnosis, but none can be visible without admitted evidence. Prior val may have influenced historical policy; no bridge feedback. D and guard are fully charged.')
(ROOT/f'logs/G2_A3/memory_{seed}.json').write_text(json.dumps(report,indent=2))
print('seed',seed,'D',d.spent,'guard',guard.spent,'evidence',[(n,e['admitted'],e['n_activated'],e['total_saving_U']) for n,e in evidence.items()])
for r in results:print(r['id'],[(k,v['U'],v['consistent'],v['active']) for k,v in r['arms'].items()])
for ref,c in comparisons.items():print(ref,c)
