"""Directed tests. Small budgets are mechanical tests, not population evidence."""
import copy,json,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from resource_meter import Ledger,scope,BudgetExhausted
from tasks import paired_obs_comparison,bridge_comparison,evaluate,observational_projection
from task_families import banks,make_val_bridge
from rsi import RSIConfig,evolve_generation,check_library_val_guard
from campaign import audit_generation,strip_timing_fields
from policy import ANCESTOR
from run_capped_population import run_capped,verify_campaign,WEIGHTS

def fake(comp=4,exp=20,u=100,consistent=True):
 return dict(rows=[dict(id='x',consistent=consistent,dag_gates=2,compressed_nodes=comp,tree_nodes=5)],consistent=int(consistent),total_expansions=exp,resource_cost={'U':u})
def cfg(**kw):
 d=dict(seed=60332,generations=1,bank_size=2,task_budget=100,transfer_budget=150,meta_budget=40,meta_limit=6,max_evals=2,use_stitch=False,gate_mode='pareto_u',use_val_bridge=True,meta_frontier='slots_e1',meta_selection='batch',transactional=True);d.update(kw);return RSIConfig(**d)
class F1(unittest.TestCase):
 def test_pareto_comp(self):
  ref=fake()
  for c in (fake(3,21,99),fake(3,20,101)):
   self.assertTrue(paired_obs_comparison(c,ref).accepted)
   z=paired_obs_comparison(c,ref,gate_mode='pareto_u');self.assertFalse(z.accepted);self.assertEqual(z.reason,'compression_cost_regression')
  self.assertTrue(paired_obs_comparison(fake(3,20,100),ref,gate_mode='pareto_u').accepted)
  self.assertFalse(paired_obs_comparison(fake(4,19,101),ref,gate_mode='pareto_u').accepted)
 def test_pareto_missing_U(self):
  c=fake();del c['resource_cost']
  with self.assertRaises(ValueError):paired_obs_comparison(c,fake(),gate_mode='pareto_u')
 def test_strict_guard(self):
  ref=fake()
  for c in (fake(),fake(3,20,111)):
   self.assertTrue(check_library_val_guard(c,ref)[0]);self.assertFalse(check_library_val_guard(c,ref,guard_mode='strict_u')[0])
  self.assertTrue(check_library_val_guard(fake(3,20,110),ref,guard_mode='strict_u')[0])
  self.assertTrue(bridge_comparison(fake(3,20,105),ref,library=True)['passed'])
  self.assertFalse(bridge_comparison(fake(3,20,106),ref,library=True)['passed'])
 def test_bridge_disjoint_20x20(self):
  for seed in range(60332,60352):
   b=make_val_bridge(seed);ids={t['id'] for t in b};truth={tuple(t['expected']) for t in b}
   self.assertEqual(len(ids),6);self.assertEqual(len(truth),6);self.assertTrue(all(t['width']==4 for t in b))
   for g in range(20):
    orig=banks(seed,g,6,3);self.assertFalse(ids&{t['id'] for v in orig.values() for t in v});self.assertFalse(truth&{tuple(t['expected']) for v in orig.values() for t in v})
 def test_bridge_hidden_truth_invariance(self):
  b=make_val_bridge(60332,2);alt=copy.deepcopy(b)
  for t in alt:t['expected']=tuple(v if (t['observed_mask']>>i)&1 else 1-v for i,v in enumerate(t['expected']))
  rr=[]
  for b in (b,alt):
   with scope(Ledger(WEIGHTS)):rr.append(evaluate(ANCESTOR,b,budget=150,anytime_refine_budget=40))
  self.assertEqual(strip_timing_fields(observational_projection(rr[0])),strip_timing_fields(observational_projection(rr[1])))
  self.assertTrue(bridge_comparison(*rr)['passed'])
 def test_escrow_hard_cap(self):
  l=Ledger((1,1,1),100);l.reserve_commit(20);l.charge('vm_steps',80)
  with self.assertRaises(BudgetExhausted):l.charge('obs_ops')
  l.release_commit();l.charge('obs_ops',20);self.assertEqual(l.spent,100)
  with self.assertRaises(BudgetExhausted):l.charge('qf_lia_ops')
 def test_20_null_steps_and_determinism(self):
  c=cfg(generations=20,bank_size=1,task_budget=12,transfer_budget=15,meta_budget=5,meta_limit=3,max_evals=1)
  a=run_capped(c,50_000_000,20_000_000);b=run_capped(c,50_000_000,20_000_000)
  self.assertEqual(a['semantic_digest'],b['semantic_digest']);self.assertEqual(len(a['transitions']),20);self.assertEqual(a['hard_commit_failures'],0);self.assertTrue(verify_campaign(json.loads(json.dumps(a))))
  self.assertTrue(all(x['record'] is None and not x['lineage']['accepted'] for x in a['transitions']))
  self.assertTrue(all(x['learning']['U']==0 for x in a['transitions'][1:]))
 def test_20_generation_denials_continue(self):
  c=cfg(generations=20,bank_size=1,task_budget=12,transfer_budget=15,meta_budget=5,meta_limit=3,max_evals=1)
  a=run_capped(c,3_000_000,100_000_000)
  self.assertEqual(a['hard_commit_failures'],0);self.assertEqual(len(a['transitions']),20)
  self.assertTrue(all(x['status']=='truncated_before_commit' for x in a['transitions']))
 def test_cold_audit_normal_and_partial_batch(self):
  for limit in (650_000_000,550_000_000):
   with scope(Ledger(WEIGHTS,limit)) as l:g=evolve_generation(0,config=cfg(),evaluate_holdout=True)
   self.assertLessEqual(l.spent,limit);self.assertGreater(audit_generation(json.loads(json.dumps(g.record()))),0)
   self.assertEqual(g.learning_cost['budget_exhausted'],limit==550_000_000)
 def test_completed_winner_survives_truncation(self):
  c=cfg(meta_limit=12,max_evals=6)
  with scope(Ledger(WEIGHTS,650_000_000)) as l:g=evolve_generation(0,config=c,evaluate_holdout=False)
  self.assertTrue(g.accepted);self.assertTrue(g.learning_cost['budget_exhausted']);self.assertLessEqual(l.spent,650_000_000)
  logs=g.meta_search.evaluated_candidates
  self.assertEqual(len(logs),2);self.assertEqual(sum(e['accepted'] for e in logs),1)
  self.assertGreater(audit_generation(json.loads(json.dumps(g.record()))),0)
 def test_legacy_nonbinding_parity(self):
  c=cfg(gate_mode='legacy',use_val_bridge=False,transactional=False)
  with scope(Ledger(WEIGHTS)) as a:x=evolve_generation(0,config=c,evaluate_holdout=True).record()
  with scope(Ledger(WEIGHTS,6_500_000_000)) as b:y=evolve_generation(0,config=c.with_overrides(transactional=True),evaluate_holdout=True).record()
  def clean(z):
   if isinstance(z,dict):return {k:clean(v) for k,v in z.items() if k not in ('transactional','learning_cost')}
   if isinstance(z,(list,tuple)):return [clean(v) for v in z]
   return z
  self.assertEqual(a.snapshot(),b.snapshot());self.assertEqual(strip_timing_fields(clean(x)),strip_timing_fields(clean(y)))
if __name__=='__main__':unittest.main(verbosity=2)
