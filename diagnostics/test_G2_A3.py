#!/usr/bin/env python3
"""A.3 unit/integration checks; synthetic evidence is only a unit fixture."""
import copy,gzip,json,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from core import V,tuples
from policy import Policy,ANCESTOR
from stitch import DualLibrary
from task_families import banks,solver_view
from contextual_memory import select_active_library
from tasks import evaluate,observational_projection,audit_contextual_evaluation
from productivity_assay import contextual_acquisition_step,validate_contextual_macro
from resource_meter import Ledger,scope,WEIGHT_KINDS
from run_capped_population import WEIGHTS
from campaign import strip_timing_fields
from test_G2_memory_A1 import fixture_library

class A3(unittest.TestCase):
    def setUp(self):
        self.lib=fixture_library()
        self.pol=Policy(V('cost'),0,0,V('gain'),0,V('cost'))
        self.sv=dict(width=3, observed_mask=127, visible_expected=[1,1,1,1,0,0,0,0])
        self.prim=self.lib.task_primitives[0]
        self.rec=dict(definition=self.prim.record(),policy_key=self.lib.bind_policy(self.pol,compress=False).key,admitted=True,episodes=[dict(id='prior-fixture',activated=True,saving_U=1)])
    def test_default_abstention_and_positive_serialized_evidence(self):
        self.assertEqual(select_active_library(self.lib,self.pol,self.sv,evidence={})[0].visible_names,())
        e=json.loads(json.dumps({self.prim.name:self.rec}))
        self.assertEqual(select_active_library(self.lib,self.pol,self.sv,evidence=e)[0].visible_names,(self.prim.name,))
        e[self.prim.name]['episodes'][0]['saving_U']=-1
        self.assertEqual(select_active_library(self.lib,self.pol,self.sv,evidence=e)[0].visible_names,())
    def test_invalidate_stale_definition_or_policy(self):
        e={self.prim.name:copy.deepcopy(self.rec)}
        e[self.prim.name]['definition']['code']^=1
        self.assertEqual(select_active_library(self.lib,self.pol,self.sv,evidence=e)[0].visible_names,())
        e={self.prim.name:self.rec}
        p=Policy(V('bound'),0,0,V('gain'),0,V('cost'))
        self.assertEqual(select_active_library(self.lib,p,self.sv,evidence=e)[0].visible_names,())
    def test_probe_is_distinct_from_admission(self):
        self.assertEqual(select_active_library(self.lib,self.pol,self.sv,probe_names=(self.prim.name,))[0].visible_names,(self.prim.name,))
        with self.assertRaises(ValueError):select_active_library(self.lib,self.pol,self.sv,evidence={},probe_names=(self.prim.name,))
    def test_guard_hidden_label_invariance_and_exact_charge(self):
        b=banks(60332,0,2,3)['validation'];alt=copy.deepcopy(b)
        for t in alt:t['expected']=tuple(v if t['observed_mask']>>i&1 else 1-v for i,v in enumerate(t['expected']))
        results=[]
        for bank in (b,alt):
            with scope(Ledger(WEIGHTS)) as l:
                r=validate_contextual_macro(self.pol,self.lib,self.prim.name,bank,task_budget=100,anytime_refine_budget=40)
            self.assertEqual(r['total_cost']['U'],l.spent)
            self.assertEqual(l.spent,sum(l.counts[k]*w for k,w in zip(WEIGHT_KINDS,WEIGHTS)))
            self.assertEqual(r['total_saving_U'],sum(x['ref_U']-x['cand_U'] for x in r['episodes']))
            results.append(r)
        self.assertEqual(*results)
    def test_contextual_replay_and_off_schema(self):
        b=banks(60332,0,2,3)['development']
        with scope(Ledger(WEIGHTS)) as l:
            r=evaluate(self.pol,b,dual_library=self.lib,budget=100,active_limit=2,activation_evidence={},record_traces=True)
        self.assertEqual(r['resource_cost']['U'],l.spent)
        self.assertTrue(all(not v['visible_productions'] for v in r['contextual_memory']['episodes'].values()))
        self.assertGreater(audit_contextual_evaluation(json.loads(json.dumps(r)),b,self.pol,dual_library=self.lib),0)
        outputs=[]
        for kw in ({},{'activation_evidence':None}):
            with scope(Ledger(WEIGHTS)):
                outputs.append(strip_timing_fields(evaluate(self.pol,b,dual_library=self.lib,budget=100,**kw)))
        self.assertEqual(*outputs);self.assertNotIn('contextual_memory',outputs[0])
    def test_actual_acquisition_guard(self):
        s=60336;h=json.load(gzip.open(ROOT/f'results_F_escape/F_escape/{s}/campaign.json.gz','rt'))
        st=h['transitions'][-1]['state'];base=Policy.from_record(st['policy']);lib=DualLibrary.from_record(st['library'])
        pol=Policy(*base.object_components,V('gain'),base.hindsight,base.meta_queue,extra_ops=lib.meta_extra_ops)
        val=banks(s,19,6,3)['validation'];obs={'rows':[dict(consistent=True,term=t) for t in st['corpus']]}
        with scope(Ledger(WEIGHTS,6_500_000_000)) as l:
            result,r=contextual_acquisition_step(pol,lib,obs,val,task_budget=500,active_limit=2,evidence_mode=True)
        self.assertEqual(r['total_cost']['U'],l.spent);self.assertTrue(r['proposed_names']);self.assertTrue(r['evidence']);self.assertFalse(r['accepted']);self.assertEqual(result,lib)
        (ROOT/'logs/G2_A3/acquisition_flow_60336.json').write_text(json.dumps(strip_timing_fields(r),indent=2))
    def test_real_assay_results_fail_closed(self):
        for name,complete in [('assay_verified',False),('assay_snapshot_verified',True)]:
            r=json.loads((ROOT/f'logs/G2_A3/{name}.json').read_text());self.assertIs(r['assay_complete'],complete);self.assertIs(r['informative'],complete)
            self.assertEqual(r['parent_U'],r['parent']['U']);self.assertLessEqual(r['parent_U'],1_200_000_000)
            self.assertEqual(r['parent_U'],r['comparison_U']+sum(a['learning']['U']+a['acquisition_cost']['U']+a['bridge_cost']['U'] for a in r['arms']))
            for a in r['arms']:
                self.assertEqual(a['initial_policy']['body'][5:],a['final_policy']['body'][5:]);self.assertLessEqual(a['evaluated_candidates'],2)
                if complete:self.assertGreater(a['bridge_obs']['consistent'],0);self.assertEqual(a['acquisition']['reason'],'no_proposal')
            self.assertEqual(r['arms'][0]['learning']['limit'],r['arms'][1]['learning']['limit'])
if __name__=='__main__':unittest.main(verbosity=2)
