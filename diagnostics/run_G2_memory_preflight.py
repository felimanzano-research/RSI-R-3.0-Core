#!/usr/bin/env python3
"""One fixed diagnostic acquisition from F_escape/60332 and paired bridge episodes.
Not a population run; the external admission policy is not a learned mechanism.
"""
import argparse,gzip,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from core import V,tuples
from policy import Policy
from stitch import DualLibrary,extract_task_candidates,score_and_admit,audit_dual_library
from task_families import banks,make_val_bridge
from tasks import evaluate,observational_projection,audit_contextual_evaluation
from resource_meter import Ledger,scope,BudgetExhausted
from phase_law import amortization
from campaign import strip_timing_fields
from run_capped_population import WEIGHTS

parser=argparse.ArgumentParser()
parser.add_argument('--seed',type=int,choices=(60332,60336,60348),default=60332)
args=parser.parse_args()
SEED=args.seed
(ROOT/'logs/G2_A1').mkdir(exist_ok=True)
# Fixed before discovery; the reference policy's object slots are inherited.
h=json.load(gzip.open(ROOT/f'results_F_escape/F_escape/{SEED}/campaign.json.gz','rt'))
st=h['transitions'][-1]['state'];base=Policy.from_record(st['policy']);corpus=tuple(tuples(x) for x in st['corpus'])
lib=DualLibrary.from_record(st['library']);pol=Policy(*base.object_components,V('gain'),base.hindsight,base.meta_queue,extra_ops=lib.meta_extra_ops)
# D includes discovery, symbolic validation, admission and recertification.
with scope(Ledger(WEIGHTS,6_500_000_000)) as discovery:
    candidates=extract_task_candidates(corpus,lib,policy=pol,max_candidates=6,assay_tasks=())
    accepted,decisions,_=score_and_admit(pol,candidates,max_admit=2)
    retained=lib
    for c in accepted:retained=retained.add_task_candidate(c)
    lib_record=retained.record()
    cert_checks=audit_dual_library(lib_record)
    candidate_records=[c.record() for c in candidates]
D=discovery.spent
# Disjoint canonical val_bridge (not transfer or reserved seeds); no tuning.
bridge=make_val_bridge(SEED,6,3)
results=[]
for t in bridge:
    row=dict(id=t['id'],arms={})
    for arm,lib0,limit in [('no_memory',lib,None),('global',retained,None),('contextual',retained,2)]:
        with scope(Ledger(WEIGHTS)) as l:
            ev=evaluate(pol,(t,),dual_library=lib0,budget=900,anytime_refine_budget=80,active_limit=limit,record_traces=False)
        obs=strip_timing_fields(observational_projection(ev))
        ctx=obs.get('contextual_memory',{}).get('episodes',{}).get(t['id'])
        if ctx is not None:audit_contextual_evaluation(ev,(t,),pol,dual_library=lib0)
        row['arms'][arm]=dict(U=l.spent,consistent=obs['consistent'],dag=obs['consistent_dag_gates'],nodes=obs['consistent_compressed_nodes'],expanded=obs['total_expansions'],activation_U=ctx['activation_cost']['U'] if ctx else 0,active=ctx['visible_productions'] if ctx else None,context=ctx)
    results.append(row)
comparisons={}
for ref in ('no_memory','global'):
    pairs=[dict(id=r['id'],reference_U=r['arms'][ref]['U'],active_U=r['arms']['contextual']['U'],activation_U=r['arms']['contextual']['activation_U']) for r in results]
    # The global baseline uses the same discovered catalog, so D cancels.
    comparisons[ref]=amortization(pairs,discovery_U=D if ref=='no_memory' else 0)
report=dict(schema='G2_preflight_real_discovery_v1',seed=SEED,source_policy=base.record(),external_library_policy=pol.record(),corpus_size=len(corpus),D_U=D,discovery=discovery.record(),retained_library=lib_record,cert_checks=cert_checks,candidates=candidate_records,admission_decisions=decisions,episodes=results,amortization=comparisons,
    note='Precommitted diagnostic seed, external library policy, real corpus and bank; no population, no Gate 2 inference. D is charged once against no-memory and cancels against global with the same catalog.')
(ROOT/f'logs/G2_A1/memory_{SEED}.json').write_text(json.dumps(report,indent=2))
print('D',D,'retained',[(p.name,p.arity) for p in retained.task_primitives],'candidates',len(candidates),'checks',cert_checks)
for r in results:print(r['id'],[(k,v['U'],v['consistent'],v['active']) for k,v in r['arms'].items()])
for ref,comparison in comparisons.items():print(ref,comparison)
