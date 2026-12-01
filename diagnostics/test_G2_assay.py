#!/usr/bin/env python3
"""Preflight of real bounded inner learning and exact amortization."""
import gzip,json,sys,unittest,copy
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from core import C,V,holes
from policy import ANCESTOR,Policy
from stitch import EMPTY_LIBRARY
from task_families import banks,make_val_bridge
from meta_search import evolve_policy
from resource_meter import Ledger,scope,BudgetExhausted
from productivity_assay import SubLedger,compose_mechanism,object_mutation_roots,run_productivity_assay
from phase_law import amortization
from run_capped_population import WEIGHTS
from campaign import strip_timing_fields

class Assay(unittest.TestCase):
    def test_child_cap_and_parent_charge(self):
        parent=Ledger((1,1,1),30);child=SubLedger(parent,20)
        child.reserve_commit(5);child.charge('vm_steps',15)
        with self.assertRaises(BudgetExhausted):child.charge('obs_ops',1)
        self.assertIsNone(parent.denied);child.release_commit();child.charge('obs_ops',5)
        with self.assertRaises(BudgetExhausted):child.charge('qf_lia_ops',1)
        self.assertEqual(parent.spent,20);self.assertEqual(child.spent,20)
        self.assertEqual(parent.snapshot(),child.snapshot());self.assertIsNone(parent.denied)
        c2=SubLedger(parent,20)
        with self.assertRaises(BudgetExhausted):c2.charge('vm_steps',11)
        self.assertEqual(c2.spent,0);self.assertTrue(c2.denied['parent_exhausted']);self.assertEqual(parent.spent,20)
    def test_depth2_roots_and_mechanism(self):
        m=Policy(V('bound'),0,0,V('nodes'),V('matched'),V('bound'))
        pol=compose_mechanism(ANCESTOR,m,EMPTY_LIBRARY)
        self.assertEqual(pol.object_components,ANCESTOR.object_components);self.assertEqual(pol.meta_components,m.meta_components)
        roots=object_mutation_roots(pol,2)
        self.assertTrue(roots)
        self.assertTrue(all(r[5:]==pol.meta_components for r in roots))
        self.assertTrue(all(d==2 for r in roots for _,_,d in holes(r)))
    def test_amortization_no_double_charge(self):
        rows=[dict(id='a',reference_U=100,active_U=80,activation_U=10),dict(id='b',reference_U=100,active_U=130,activation_U=10),dict(id='c',reference_U=100,active_U=105,activation_U=5)]
        r=amortization(rows,discovery_U=50,other_maintenance_U=2)
        self.assertEqual(r['gross_solver_saving_U'],10);self.assertEqual(r['M_U'],27);self.assertEqual(r['net_U'],-67)
        self.assertIsNone(amortization(rows)['net_U'])
    def test_real_assay(self):
        b=banks(60332,0,4,3)['development'];bridge=make_val_bridge(60332,2,3)
        candidate=Policy(V('cost'),0,0,0,0,V('bound'))
        with scope(Ledger(WEIGHTS,2_000_000_000)) as l:
            r=run_productivity_assay(ANCESTOR,ANCESTOR,candidate,EMPTY_LIBRARY,b[:2],b[2:],bridge,
                learner=evolve_policy,learning_u_limit=600_000_000,bridge_u_limit=150_000_000,
                task_budget=80,bridge_budget=120,meta_budget=20,max_evals=2)
        self.assertEqual(l.spent,r['parent_U']);self.assertIsNotNone(r['comparison'])
        for a in r['arms']:
            self.assertLessEqual(a['learning']['U'],600_000_000);self.assertLessEqual(a['bridge_cost']['U'],150_000_000)
            self.assertEqual(a['initial_policy']['body'][2:5],ANCESTOR.body[2:5]);self.assertEqual(a['final_policy']['body'][5:],a['initial_policy']['body'][5:])
            self.assertNotIn('solved',a['bridge_obs'])
        self.assertTrue(any(a['learning_returned'] and a['evaluated_candidates'] for a in r['arms']))
        (ROOT/'logs/G2_preflight/real_assay.json').write_text(json.dumps(strip_timing_fields(r),indent=2))

if __name__=='__main__':unittest.main(verbosity=2)
