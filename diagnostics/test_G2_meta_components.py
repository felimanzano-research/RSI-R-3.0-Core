#!/usr/bin/env python3
"""Directed V22 contracts, not the full Phase C integration suite."""
import gzip,json,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from core import C,V
from policy import Policy
from stitch import DualLibrary,MetaPrimitive,audit_dual_library,policy_helper_semantics
from task_families import banks,make_val_bridge,provision_g2_inner_banks,make_bank
from productivity_assay import (compose_mechanism_executable,executable_meta_closure,shareable_object_reference,
    real_v1_skip_reason,run_meta_productivity_assay_shared)
from meta_search import evolve_policy
from meta_selection import select_winner
from resource_meter import Ledger,scope,KINDS
from campaign import strip_timing_fields
W=(576,373,635)
class Contracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        st=json.load(gzip.open(ROOT/'results_F_escape/F_escape/60332/campaign.json.gz','rt'))['transitions'][-1]['state']
        cls.snapshot=Policy.from_record(st['policy']);cls.lib=DualLibrary.from_record(st['library'])
        a,b=V('a'),V('b');body=C('p_ifpos',C('p_sub',a,b),C('p_sub',a,b),0)
        _,red=policy_helper_semantics(('a','b'),body);assert not red
        cls.mlib=DualLibrary(meta_primitives=(MetaPrimitive('mabs_0',('a','b'),body,2,6),))
        audit_dual_library(cls.mlib.record())
    def test_reference_namespace_and_closure(self):
        macro=C('mabs_0',V('cost'),V('matched'))
        c=Policy(*self.snapshot.components[:5],macro,extra_ops=self.mlib.meta_extra_ops)
        out=compose_mechanism_executable(self.snapshot,c,self.mlib)
        self.assertEqual(out.meta_queue,macro);self.assertEqual(out.extra_ops,self.mlib.meta_extra_ops)
        self.assertTrue(shareable_object_reference(self.snapshot,out,self.lib,self.mlib))
        a=Policy(macro,0,0,0,0,V('cost'),extra_ops=self.mlib.meta_extra_ops)
        changed=DualLibrary(meta_primitives=(MetaPrimitive('mabs_0',('a','b'),C('p_add',V('a'),V('b')),2,6),))
        b=changed.bind_policy(a)
        self.assertFalse(shareable_object_reference(a,b,self.mlib,changed))
        self.assertTrue(executable_meta_closure(a.object_components,a.extra_ops))
        with self.assertRaises(ValueError):compose_mechanism_executable(self.snapshot,c,changed)
    def test_generation_banks(self):
        previous=set()
        for seed,g in ((60332,0),(60332,4),(60348,19)):
            outer=banks(seed,g,6,3);bridge=make_val_bridge(seed,6,3)
            inner=provision_g2_inner_banks(seed,g,outer,bridge)
            self.assertEqual(tuple(map(len,inner)),(2,2,2))
            forbidden=[t for b in outer.values() for t in b]+list(bridge)
            ids={t['id'] for t in forbidden};truth={tuple(t['expected']) for t in forbidden}
            for b in inner:
                for t in b:
                    self.assertNotIn(t['id'],ids);self.assertNotIn(tuple(t['expected']),truth)
                    ids.add(t['id']);truth.add(tuple(t['expected']))
                    self.assertNotIn(t['id'],previous);previous.add(t['id'])
            self.assertEqual(inner,provision_g2_inner_banks(seed,g,outer,bridge))
    def test_guard_zero_charge(self):
        with scope(Ledger(W)) as l:
            self.assertEqual(real_v1_skip_reason({'consistent':0},(5,)),'real_v1:skipped_zero_dev_coverage')
            self.assertEqual(real_v1_skip_reason({'consistent':2},(3,)),'real_v1:inactive_library_slot')
            self.assertIsNone(real_v1_skip_reason({'consistent':2},(3,5)))
        self.assertEqual(l.spent,0)
    def test_new_ranking_no_fixture(self):
        def item(c,delta,u,n):return dict(accepted=True,delta={'kind':'meta_only'},policy={'nodes':n},real_v1_assay={'comparison':dict(cand_consistent=c,delta_U=delta,cand_U=u)})
        m=[item(1,-100,100,2),item(2,-10,200,5),item(2,-20,210,6)]
        self.assertEqual(select_winner(m,True,second_order_mode='real_v1'),2)
        o=dict(accepted=True,delta={'kind':'object_only'},val_comparison=dict(cand_consistent=1,cand_expansions=1,delta_common_dag_gates=0,delta_common_compressed_nodes=0))
        self.assertEqual(select_winner(m+[o],False,second_order_mode='real_v1'),3)
    def test_macro_real_assay(self):
        seed=60332;b=banks(seed,0,6,3);outer=make_val_bridge(seed,6,3)
        ex=[t['expected'] for k in ('development','validation','held') for t in b[k]]
        train=make_bank(f'G2_A2_inner_v1:{seed}:train',3,3,excluded=ex)
        val=make_bank(f'G2_A2_inner_v1:{seed}:val',3,3,excluded=ex+[t['expected'] for t in train])
        bridge=make_bank(f'G2_A2_inner_v1:{seed}:bridge',3,4,excluded=[t['expected'] for t in tuple(b['transfer'])+outer])
        train,val,bridge=train[:2],val[:2],bridge[:2]
        macro=C('mabs_0',V('cost'),V('matched'))
        cand=Policy(*self.snapshot.components[:5],macro,extra_ops=self.mlib.meta_extra_ops)
        with scope(Ledger(W,1_200_000_000)) as l:
            r=run_meta_productivity_assay_shared(self.snapshot,self.snapshot,cand,self.lib,train,val,bridge,learner=evolve_policy,candidate_lib=self.mlib)
        self.assertEqual(r['parent_U'],l.spent);self.assertEqual(r['reference_mode'],'shared');self.assertEqual(len(r['arms']),2)
        self.assertEqual(r['arms'][1]['initial_policy']['meta_queue'],macro)
        self.assertEqual(r['arms'][1]['final_policy']['meta_queue'],macro)
        self.assertEqual(r['arms'][1]['initial_policy']['extra_ops'][0]['name'],'mabs_0')
        for k in KINDS+('U',):self.assertEqual(r['parent_cost'][k],r['shared'][k]+sum(a['learning'][k]+a['bridge_cost'][k] for a in r['arms']))
        (ROOT/'logs/V22_integration/macro_assay.json').write_text(json.dumps(strip_timing_fields(r),indent=2))
    def test_real_route_and_freeze(self):
        outer=banks(60332,4,6,3);outer_bridge=make_val_bridge(60332,6,3)
        inner=provision_g2_inner_banks(60332,4,outer,outer_bridge)
        mq=V('bound') if self.snapshot.meta_queue!=V('bound') else V('cost')
        cand=Policy(*self.snapshot.components[:5],mq,extra_ops=self.lib.meta_extra_ops)
        kw=dict(dual_library=self.lib,roots_override=(cand.body,),meta_budget=20,meta_limit=24,max_evals=2,
                task_budget=150,anytime_refine_budget=40,meta_frontier='slots_e1',meta_selection='batch',transactional=True,gate_mode='pareto_u')
        dev,val=outer['development'][:2],outer['validation'][:2]
        with scope(Ledger(W,6_500_000_000)):
            a=evolve_policy(self.snapshot,dev,val,second_order_mode='real_v1',assay_banks=inner,**kw)
        rec=a.record();self.assertTrue(rec['evaluated_candidates']);self.assertTrue(all(e['second_order_assay'] is None for e in rec['evaluated_candidates']))
        self.assertTrue(any('real_v1_assay' in e for e in rec['evaluated_candidates']))
        (ROOT/'logs/V22_integration/real_route.json').write_text(json.dumps(strip_timing_fields(rec),indent=2))
        joint=Policy(V('undecided') if self.snapshot.queue!=V('undecided') else V('cost'),*cand.components[1:],extra_ops=self.lib.meta_extra_ops)
        kw['roots_override']=(cand.body,joint.body)
        with scope(Ledger(W,6_500_000_000)):
            f=evolve_policy(self.snapshot,dev,val,freeze_meta=True,allow_second_order=False,**kw)
        self.assertFalse(f.evaluated_candidates);self.assertEqual(f.promoted.meta_components,self.snapshot.meta_components)
        self.assertTrue(any(e['reason']=='frozen_meta' for e in f.search_stats['candidate_diagnostics']['filter_decisions']))
if __name__=='__main__':unittest.main(verbosity=2)
