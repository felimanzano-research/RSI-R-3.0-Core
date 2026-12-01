#!/usr/bin/env python3
"""Tests for the isolated shared-reference diagnostic, not Fase C."""
import copy,json,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'rsi_r_2'))
from productivity_assay import real_v1_verdict,run_meta_productivity_assay_shared
from policy import ANCESTOR
from stitch import EMPTY_LIBRARY
from resource_meter import Ledger,scope,BudgetExhausted,WEIGHT_KINDS,KINDS
from task_families import banks,make_val_bridge

class Shared(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.good=json.loads((ROOT/'evidence/evolved.json').read_text())
        cls.bad=json.loads((ROOT/'evidence/ancestor.json').read_text())
    def test_strict_comparator(self):
        r=copy.deepcopy(self.good);self.assertFalse(real_v1_verdict(r)['accepted'])
        c=r['arms'][1]['bridge_obs'];c['resource_cost']['U']-=1
        self.assertTrue(real_v1_verdict(r)['accepted'])
        c['consistent']=1;self.assertFalse(real_v1_verdict(r)['accepted'])
        c['consistent']=2;c['resource_cost']['U']+=2
        self.assertFalse(real_v1_verdict(r)['accepted'])
    def test_truncated_arm_cannot_pass(self):
        r=copy.deepcopy(self.good);r['arms'][1]['bridge_obs']['resource_cost']['U']-=1
        self.assertTrue(real_v1_verdict(r)['accepted'])
        r['arms'][1]['learning_truncated']=True
        self.assertFalse(real_v1_verdict(r)['accepted'])
        self.assertFalse(real_v1_verdict(r)['assay_complete'])
    def test_zero_coverage_not_informative(self):
        r=copy.deepcopy(self.good);r['arms'][0]['bridge_obs']['consistent']=0
        self.assertTrue(real_v1_verdict(r)['assay_complete'])
        self.assertFalse(real_v1_verdict(r)['informative'])
    def test_shared_local_denial(self):
        r=self.bad;self.assertEqual(r['arms'],[]);self.assertIsNotNone(r['shared']['denied'])
        self.assertIsNone(r['parent']['denied']);self.assertFalse(r['accepted'])
    def test_exact_five_counters_and_caps(self):
        for r in (self.good,self.bad):
            self.assertLessEqual(r['parent_U'],1_200_000_000)
            self.assertEqual(r['parent_U'],sum(r['parent'][k]*w for k,w in zip(WEIGHT_KINDS,(576,373,635))))
            for k in KINDS+('U',):
                self.assertEqual(r['parent'][k],r['shared'][k]+sum(a['learning'][k]+a['bridge_cost'][k] for a in r['arms']))
            for a in r['arms']:
                self.assertLessEqual(a['learning']['U'],300_000_000);self.assertLessEqual(a['bridge_cost']['U'],205_000_000)
                self.assertLessEqual(a['evaluated_candidates'],2)
                self.assertEqual(a['initial_policy']['body'][5:],a['final_policy']['body'][5:])
                self.assertNotIn('solved',a['bridge_obs'])
    def test_shared_observations(self):
        r=self.good;self.assertTrue(r['assay_complete']);self.assertTrue(r['informative'])
        self.assertEqual(r['shared_obs']['dev']['consistent'],2)
        for summary in r['shared_obs'].values():
            self.assertNotIn('solved',summary)
            self.assertTrue(all('solved' not in row for row in summary['rows']))
        self.assertNotEqual(r['arms'][0]['initial_policy']['id'],r['arms'][1]['initial_policy']['id'])
    def test_wrong_banks_rejected_before_learning(self):
        b=banks(60332,0,2,3);v=b['validation'];bridge=make_val_bridge(60332,2,3)
        with scope(Ledger((576,373,635),1_200_000_000)) as l:
            with self.assertRaises(ValueError):
                run_meta_productivity_assay_shared(ANCESTOR,ANCESTOR,ANCESTOR,EMPTY_LIBRARY,v,v,bridge,learner=lambda *a,**k: self.fail('unexpected learning'))
        self.assertEqual(l.spent,0)

if __name__=='__main__':unittest.main(verbosity=2)
