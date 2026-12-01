#!/usr/bin/env python3
"""Sprint 2 preflight: independent fixtures + real diagnostic-bank evaluations."""
import copy,json,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from core import C,V,BASE_OPERATOR_CODES
from policy import Policy,ANCESTOR
from stitch import DualLibrary,TaskPrimitive,task_helper_semantics,audit_dual_library,policy_components_corpus,extract_policy_candidates
from contextual_memory import ActiveLibrary,select_active_library,calls
from tasks import evaluate,observational_projection,audit_contextual_evaluation
from task_families import banks,solver_view,macro_mux
from resource_meter import Ledger,scope,BudgetExhausted
from campaign import strip_timing_fields
from run_capped_population import WEIGHTS

def fixture_library():
    a,b,c=map(V,('a','b','c'))
    specs=((('a',),C('op_diff',1,a)),(('a','b'),C('abs_0',C('op_xor',a,b))),
           (('a','b','c'),macro_mux(a,b,c)))
    lib=DualLibrary()
    for i,(params,body) in enumerate(specs):
        (_,arity,code),redundant=task_helper_semantics(params,body,operator_codes=lib.operator_codes,extra_defs=lib.task_extra_defs)
        assert not redundant,(i,body,code)
        lib=DualLibrary(lib.task_primitives+(TaskPrimitive(f'abs_{i}',params,body,arity,code,uses=3),),lib.meta_primitives)
    audit_dual_library(lib.record())
    return lib

class Memory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib=fixture_library()
        cls.policy=Policy(V('cost'),0,0,V('nodes'),0,V('cost'))
        cls.bank=banks(60332,0,2,3)['development']
    def test_nested_executable_only_dependency(self):
        view=ActiveLibrary(self.lib,('abs_1',))
        self.assertEqual(view.record(),dict(visible_productions=['abs_1'],executable_dependency_closure=['abs_0','abs_1']))
        self.assertNotIn('abs_0',view.operator_codes);self.assertEqual(len(view.task_extra_defs),2)
        self.assertIn('abs_1',view.task_algebra.by_name);self.assertNotIn('abs_0',view.task_algebra.by_name)
    def test_cap_and_bad_dependencies(self):
        with self.assertRaises(ValueError):ActiveLibrary(self.lib,('abs_0','abs_1','abs_2'))
        with self.assertRaises(ValueError):ActiveLibrary(self.lib,('abs_2','abs_2'))
        with self.assertRaises(ValueError):ActiveLibrary(self.lib,('abs_9',))
        with self.assertRaises(ValueError):ActiveLibrary(DualLibrary(tuple(reversed(self.lib.task_primitives))),('abs_1',))
    def test_selector_uses_library_slot_and_cap(self):
        sv=solver_view(self.bank[0])
        with scope(Ledger(WEIGHTS)) as l:
            view,dec=select_active_library(self.lib,self.policy,sv)
        self.assertEqual(set(view.visible_names),{'abs_1','abs_0'});self.assertGreater(l.spent,0)
        self.assertEqual(len(dec),3);self.assertEqual(sum(d['selected'] for d in dec),2)
        self.assertEqual(select_active_library(self.lib,ANCESTOR,sv)[0].visible_names,())
        with self.assertRaises(ValueError):select_active_library(self.lib,self.policy,self.bank[0])
    def test_positive_literals_only_baseline(self):
        sv=dict(width=3, observed_mask=127, visible_expected=[1,1,1,1,0,0,0,0])
        pol=Policy(V('cost'),0,0,V('gain'),0,V('cost'))
        with scope(Ledger(WEIGHTS)) as l:
            view,dec=select_active_library(self.lib,pol,sv)
        neg=next(d for d in dec if d['name']=='abs_0')
        self.assertGreater(neg['features'][10],0)
        self.assertIn('abs_0',view.visible_names)
        tern=next(d for d in dec if d['name']=='abs_2')
        self.assertEqual(tern['reason'],'projection_arity_cap')
        self.assertFalse(tern['selected'])
        self.assertIsNone(tern['observed_matches'])
    def test_real_evaluation_and_cold_audit(self):
        with scope(Ledger(WEIGHTS)) as l:
            out=evaluate(self.policy,self.bank,dual_library=self.lib,budget=100,anytime_refine_budget=40,active_limit=2,record_traces=True)
        self.assertEqual(out['resource_cost']['U'],l.spent)
        self.assertGreater(audit_contextual_evaluation(json.loads(json.dumps(out)),self.bank,self.policy,dual_library=self.lib),0)
        self.assertEqual(out['library_task_primitives'],['abs_0','abs_1','abs_2'])
        for x in out['contextual_memory']['episodes'].values():
            self.assertEqual(x['visible_productions'],['abs_0','abs_1']);self.assertIn('abs_0',x['executable_dependency_closure'])
        bad=copy.deepcopy(out);next(iter(bad['contextual_memory']['episodes'].values()))['visible_productions'].append('abs_2')
        with self.assertRaises(ValueError):audit_contextual_evaluation(bad,self.bank,self.policy,dual_library=self.lib)
    def test_hidden_label_invariance(self):
        alt=copy.deepcopy(self.bank)
        for t in alt:t['expected']=tuple(v if t['observed_mask']>>i&1 else 1-v for i,v in enumerate(t['expected']))
        rr=[]
        for bank in (self.bank,alt):
            with scope(Ledger(WEIGHTS)) as l:
                rr.append(strip_timing_fields(observational_projection(evaluate(self.policy,bank,dual_library=self.lib,budget=100,active_limit=2,record_traces=True))))
        self.assertEqual(*rr)
    def test_occurrence_aware_meta_discovery(self):
        x=C('p_ifpos',C('p_sub',V('cost'),V('matched')),C('p_sub',V('cost'),V('matched')),0)
        pol=Policy(x,x,x,x,x,x)
        self.assertEqual(len(policy_components_corpus((pol,))),1)
        self.assertEqual(len(policy_components_corpus((pol,),preserve_occurrences=True)),6)
        with scope(Ledger(WEIGHTS,500_000_000)) as l:
            cand=extract_policy_candidates((pol,),assay_targets=(),preserve_occurrences=True)
        self.assertTrue(cand);self.assertEqual(cand[0].uses,6);self.assertGreater(cand[0].mdl_gain,0)
        self.assertFalse(cand[0].redundant)
        (ROOT/'logs/G2_A1/meta_discovery_fixture.json').write_text(json.dumps(dict(discovery_U=l.spent,candidates=[c.record() for c in cand],note='Constructed repeated-slot fixture, not an evolved meta library.'),indent=2))
    def test_budget_and_off(self):
        with scope(Ledger(WEIGHTS,100)) as l:
            with self.assertRaises(BudgetExhausted):evaluate(self.policy,self.bank,dual_library=self.lib,active_limit=2,budget=100)
            self.assertLessEqual(l.spent,100)
        rr=[]
        for kw in ({},{'active_limit':None}):
            with scope(Ledger(WEIGHTS)):
                rr.append(strip_timing_fields(evaluate(self.policy,self.bank,dual_library=self.lib,budget=100,**kw)))
        self.assertEqual(*rr);self.assertNotIn('contextual_memory',rr[0])

if __name__=='__main__':unittest.main(verbosity=2)
