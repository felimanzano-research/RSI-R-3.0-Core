"""Tests of actual parent accounting; unit weights are artificial, not calibration."""
import sys,unittest,copy,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'rsi_r_2'))
from resource_meter import Ledger,scope,current,charge,mark,difference,BudgetExhausted
from vm import VM,FuelExhausted
from policy import ANCESTOR,Scheduler
from probe_bank import seed_probes
from core import C,V
from qf_lia import check_slot_equivalence
from tasks import evaluate,observational_projection
from task_families import banks
from rsi import RSIConfig,evolve_generation
from cli import verify_package_architecture
from campaign import strip_timing_fields

def clean(x):
    if isinstance(x,dict):return {k:clean(v) for k,v in x.items() if k not in ('resource_cost','learning_cost')}
    if isinstance(x,(tuple,list)):return [clean(v) for v in x]
    return x

class F0(unittest.TestCase):
    def test_scoped_budget_counts_rejected_event_once(self):
        a=Ledger((2,3,5),limit=7)
        with scope(a):
            charge('vm_steps',2);charge('obs_ops');self.assertEqual(a.spent,7)
            with self.assertRaises(BudgetExhausted):charge('qf_lia_ops')
            self.assertEqual(a.spent,7);self.assertEqual(a.counts['qf_lia_ops'],0)
        self.assertIsNone(current());self.assertEqual(a.denied['kind'],'qf_lia_ops')
    def test_parent_survives_vm_local_reset(self):
        s=Scheduler(ANCESTOR);features=seed_probes('search')[0]
        with scope(Ledger((1,1,1))) as one:s._eval('priority',features)
        ticks=one.counts['vm_steps'];self.assertGreater(ticks,0)
        with scope(Ledger((1,1,1),limit=ticks)) as parent:
            s._eval('priority',features)
            with self.assertRaises(BudgetExhausted):s._eval('priority',features)
            self.assertEqual(parent.counts['vm_steps'],ticks)
        self.assertIsNone(current())
    def test_two_instances_and_failed_local_fuel(self):
        with scope(Ledger((1,1,1))) as l:
            for i in range(2):
                vm=VM(fuel=1)
                with self.assertRaises(FuelExhausted):vm.eval({},('add',1,1))
            self.assertEqual(l.counts['vm_steps'],4)
    def test_nested_scope_and_delta(self):
        with scope(Ledger((2,3,5))) as a:
            charge('obs_ops',2);m=mark()
            with scope(Ledger((2,3,5))) as b:charge('vm_steps',7)
            charge('qf_lia_ops',3)
            self.assertEqual(a.spent,21);self.assertEqual(b.spent,14);self.assertEqual(difference(m)['U'],15)
    def test_lia_cost_and_value_parity(self):
        a=C('p_add',V('cost'),V('bound'));b=C('p_add',V('bound'),V('cost'))
        expected=check_slot_equivalence('rank',a,b,context='search')
        with scope(Ledger((1,1,1))) as l:got=check_slot_equivalence('rank',a,b,context='search')
        self.assertEqual(expected,got);self.assertGreater(l.counts['qf_lia_ops'],0)
    def test_bank_cost_deterministic_and_hidden_label_invariant(self):
        bank=banks(60332,0,2,3)['development'];alter=copy.deepcopy(bank)
        for t in alter:t['expected']=tuple(v if (t['observed_mask']>>j)&1 else 1-v for j,v in enumerate(t['expected']))
        rows=[]
        for b in (bank,alter):
            with scope(Ledger((1,1,1))) as l:rows.append(evaluate(ANCESTOR,b,budget=120,anytime_refine_budget=40))
        self.assertEqual(rows[0]['resource_cost'],rows[1]['resource_cost'])
        self.assertEqual(strip_timing_fields(observational_projection(rows[0])),strip_timing_fields(observational_projection(rows[1])))
    def test_generation_transaction_parity_and_separate_holdouts(self):
        cfg=RSIConfig(seed=60332,generations=1,bank_size=2,task_budget=100,transfer_budget=150,meta_budget=40,meta_limit=6,max_evals=2,use_stitch=False)
        plain=evolve_generation(0,config=cfg,evaluate_holdout=True).record()
        with scope(Ledger((1,1,1))) as l:obj=evolve_generation(0,config=cfg,evaluate_holdout=True)
        measured=obj.record()
        self.assertEqual(strip_timing_fields(clean(plain)),strip_timing_fields(clean(measured)))
        self.assertEqual(l.spent,measured['learning_cost']['U'])
        self.assertGreater(measured['held']['resource_cost']['U'],0);self.assertGreater(measured['transfer']['resource_cost']['U'],0)
        with scope(Ledger((1,1,1),limit=3)):
            with self.assertRaises(BudgetExhausted):evolve_generation(0,config=cfg,evaluate_holdout=False)
    def test_architecture(self):
        a=verify_package_architecture();self.assertTrue(a['acyclic']);self.assertTrue(a['clean_hygiene'])
if __name__=='__main__':unittest.main(verbosity=2)
