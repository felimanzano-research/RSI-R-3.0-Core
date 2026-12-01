#!/usr/bin/env python3
"""Ten precommitted tests; diagnostic replays isolated from population."""
import copy,gzip,json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2'),str(ROOT/'diagnostics')]
from run_capped_population import (run_capped,verify_campaign,semantic_digest,sha,RSIConfig,VERSION,WEIGHTS,GEN_LIMIT,CAM_LIMIT,state)
from checkpoint_manager import CheckpointManager,identity
from replay_checkpoints import logical
from meta_selection import evaluation_plan,select_escape_candidate,select_winner,next_escape_memory
from meta_search import escape_eligible
import meta_search
from policy import Policy,ANCESTOR
from stitch import DualLibrary
from core import tuples,V
from rsi import evolve_generation
from campaign import audit_generation
from resource_meter import Ledger,scope,current
from tasks import escape_3bank_comparison,escape_local_check,observational_projection
from test_F1_fast import cfg as small_cfg


def historic(seed):
    with gzip.open(ROOT/'results_F_capped'/'F_bridge'/str(seed)/'campaign.json.gz','rt') as f:return json.load(f)

def manager(path,c,gl=GEN_LIMIT,cl=CAM_LIMIT):return CheckpointManager(path,identity(c,gl,cl,VERSION,WEIGHTS))

def boundary(hidden=False, transform=None):
    """Exact prior state of 60339/G4; not a new population campaign."""
    h=historic(60339);s=h['transitions'][2]['state'];c=RSIConfig.from_record(h['config']).with_overrides(escape_mode='heuristic_v1')
    p=Policy.from_record(s['policy']);lib=DualLibrary.from_record(s['library']);arch=tuple(Policy.from_record(x) for x in s['archive']);corpus=tuple(tuples(x) for x in s['corpus'])
    actual=meta_search.evaluate
    def wrapped(pol,bank,*a,**kw):
        if hidden:
            bank=copy.deepcopy(bank)
            for task in bank:
                task['expected']=tuple(v if (task['observed_mask']>>i)&1 else 1-v for i,v in enumerate(task['expected']))
        if transform:return transform(actual,pol,bank,a,kw)
        return actual(pol,bank,*a,**kw)
    with patch('meta_search.evaluate',side_effect=wrapped),scope(Ledger(WEIGHTS,GEN_LIMIT)) as led:
        r=evolve_generation(3,p,config=c,dual_library=lib,policy_archive=arch,dev_corpus=corpus,evaluate_holdout=True).record()
        meter=led.snapshot()
    return json.loads(json.dumps(r)),meter

def tel(r):return r['meta_search']['escape_telemetry']

def row_summary(bank,side):
    """Reconstruct only sufficient statistics from archived aggregate comparison.
    Synthetic per-task allocations are test fixtures, not recovered task traces.
    """
    v=copy.deepcopy(bank[side]);comp=bank['comparison'];is_c=side=='cand';rows=[]
    if 'common_ids' in comp:
        common=comp['common_ids'];gained=comp['gained_ids'];lost=comp['lost_ids'];ids=common+gained+lost
        ids+=['unused'+str(i) for i in range(comp['total_tasks']-len(ids))]
        for i,k in enumerate(ids):
            good=k in common or k in (gained if is_c else lost)
            rows.append(dict(id=k,consistent=good,dag_gates=comp['common_'+side+'_dag_gates'] if i==0 and k in common else 0,
                compressed_nodes=comp['common_'+side+'_compressed_nodes'] if i==0 and k in common else 0,tree_nodes=comp['common_'+side+'_tree_nodes'] if i==0 and k in common else 0))
    else:
        rows=[dict(id=str(i),consistent=i<v['consistent'],dag_gates=0,compressed_nodes=0,tree_nodes=0) for i in range(6)]
    return dict(v,rows=rows)

def fixture(i):return dict(sig=str(i),body=('v',str(i)),nodes=7+i,changed_slots=[0],resolved_count=0,discovery_index=i)

class EscapeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real,cls.meter=boundary()
        cls.selected=tuples(tel(cls.real)['selected_candidate']['body'])
        evidence=ROOT/'logs/escape_validation/real_boundary_60339_G4_final.json'
        evidence.parent.mkdir(parents=True,exist_ok=True)
        evidence.write_text(json.dumps({'record':cls.real,'meter':cls.meter,'logical_sha256':sha(logical(cls.real))},ensure_ascii=False)+'\n')

    def test_01_off_historical_two_generations(self):
        h=historic(60332);c=RSIConfig.from_record(h['config']);self.assertNotIn('escape_mode',c.record())
        with tempfile.TemporaryDirectory() as d:
            m=manager(Path(d)/'journal.sqlite3',c)
            a=run_capped(c,checkpoint=m,max_generations=2)
        self.assertNotIn('escape_tried_sigs',a['initial_state']);self.assertNotIn('escape_mode',a['initial_state'])
        expected=dict(h,transitions=h['transitions'][:2],learning_U=h['transitions'][1]['campaign_spent'],hard_commit_failures=sum(x['status']=='commit_failure' for x in h['transitions'][:2]))
        self.assertEqual(sha(logical(a)),sha(logical(expected)))
        self.assertEqual(a['semantic_digest'],semantic_digest(expected))
        print('OFF historical prefix:',a['semantic_digest'],sha(logical(a)),flush=True)

    def test_02_filter_purity(self):
        from policy import classify_policy_delta
        obj=Policy(V('cost'),0,0,ANCESTOR.library,ANCESTOR.hindsight,ANCESTOR.meta_queue)
        delta=classify_policy_delta(obj,ANCESTOR)
        if delta.kind=='identical':obj=Policy(V('remaining'),0,0,ANCESTOR.library,ANCESTOR.hindsight,ANCESTOR.meta_queue);delta=classify_policy_delta(obj,ANCESTOR)
        verdict=SimpleNamespace(passed=False,reason='insufficient_resolution',premature_ancestor_deferrals=0)
        self.assertTrue(escape_eligible(obj,ANCESTOR,delta,verdict));verdict.premature_ancestor_deferrals=1;self.assertFalse(escape_eligible(obj,ANCESTOR,delta,verdict));verdict.premature_ancestor_deferrals=0
        for i in (3,4,5):
            parts=list(obj.components);parts[i]=V('remaining') if parts[i]!=V('remaining') else V('cost');p=Policy(*parts);self.assertFalse(escape_eligible(p,ANCESTOR,classify_policy_delta(p,ANCESTOR),verdict))
        t=tel(self.real);self.assertTrue(t['pool']);self.assertLessEqual(len(t['pool']),512)
        for item in t['pool']:
            self.assertFalse(item['verdict']['passed']);self.assertEqual(item['verdict']['reason'],'insufficient_resolution');self.assertEqual(item['verdict']['premature_ancestor_deferrals'],0)
            f=self.real['meta_search']['search_stats']['candidate_diagnostics']['filter_decisions'][item['discovery_index']];self.assertFalse(f['passed']);self.assertEqual(f['reason'],'hindsight_rejected')
        self.assertGreater(audit_generation(self.real),0)

    def test_03_twelve_counterfactuals(self):
        failed=[]
        data=json.loads((ROOT/'provenance/F_escape/autopsia_contrafactual.json').read_text())
        self.assertEqual(len(data),12)
        for r in data:
            b=r['banks'];args=[row_summary(b[k],side) for k in ('development','validation','val_bridge') for side in ('cand','ref')]
            z=escape_3bank_comparison(*args)
            if not z['passed']:failed.append((r['seed'],r['g'],z['reason']))
        self.assertEqual(sorted(failed),[(60344,14,'escape_val_rejected:occam_gate_bloat'),(60351,12,'escape_val_rejected:occam_gate_bloat')])

    def test_04_rotation(self):
        pool=[fixture(i) for i in range(3)];memory=()
        for i in range(3):
            selected=select_escape_candidate(pool,memory);self.assertEqual(selected['sig'],str(i));memory=next_escape_memory(memory,selected,True,i==2)
            self.assertEqual(memory,tuple(str(j) for j in range(i+1)) if i<2 else ())
        self.assertEqual(next_escape_memory((),pool[0],False,False),())
        self.assertEqual(next_escape_memory(('0',),pool[1],True,True),())

    def test_05_pool_exhaustion(self):
        pool=[fixture(i) for i in range(3)];self.assertIsNone(select_escape_candidate(pool,('0','1','2')))
        c=[(i,(0,),False,'object_only') for i in range(10)]
        ordinary=evaluation_plan(c,8);self.assertEqual(len(ordinary),8)
        e=evaluation_plan(c,8,escape_candidate=10);self.assertEqual(len(e),8);self.assertEqual(e[1],10);self.assertEqual(e[0],ordinary[0]);self.assertEqual(e[2:],ordinary[1:7]);self.assertEqual(evaluation_plan([],8,escape_candidate=10),[10])

    def test_06_short_circuit_and_U(self):
        calls=[]
        def force_dev_failure(actual,pol,bank,args,kw):
            v=actual(pol,bank,*args,**kw)
            if pol.body==self.selected:
                calls.append(kw['budget']);v=copy.deepcopy(v);v['consistent']=0
                for row in v['rows']:row['consistent']=False
            return v
        r,m=boundary(transform=force_dev_failure);t=tel(r)
        self.assertEqual(calls,[500]);self.assertTrue(t['stage_reason'].startswith('escape_dev_rejected:'));self.assertEqual(t['evaluation_status'],'completed_rejected');self.assertEqual(set(t['u_deltas']),{'dev'})
        self.assertEqual(m['U'],sum(m[k]*w for k,w in zip(('vm_steps','obs_ops','qf_lia_ops'),WEIGHTS)));self.assertLessEqual(m['U'],GEN_LIMIT)
        actual=tel(self.real);self.assertEqual(actual['u_spent_escape'],sum(e['cand_dev_obs']['resource_cost']['U']+e['cand_val_obs']['resource_cost']['U']+e['bridge_comparison']['cand_U'] for e in self.real['meta_search']['evaluated_candidates'] if e.get('acceptance_route')=='escape'))

    def test_07_transactional_truncation(self):
        calls=[]
        def truncate(actual,pol,bank,args,kw):
            if pol.body==self.selected and kw['budget']==900:
                calls.append(1);led=current();led.charge('vm_steps',3);led.charge('vm_steps',(GEN_LIMIT//WEIGHTS[0])+1)
            return actual(pol,bank,*args,**kw)
        r,m=boundary(transform=truncate);t=tel(r)
        self.assertEqual(calls,[1]);self.assertEqual(t['evaluation_status'],'truncated_u_budget');self.assertFalse(t['won_selection']);self.assertNotIn(t['selected_candidate']['sig'],t['tried_sigs_after']);self.assertFalse(any(e.get('acceptance_route')=='escape' for e in r['meta_search']['evaluated_candidates']))
        self.assertLessEqual(m['U'],GEN_LIMIT);self.assertTrue(r['learning_cost']['budget_exhausted']);self.assertGreater(audit_generation(r),0)

    def test_08_ranking(self):
        def e(route,cov,u):return dict(accepted=True,delta={'kind':'object_only'},acceptance_route=route,policy={'nodes':8},bridge_comparison={'cand_consistent':cov,'cand_U':u},cand_val_obs={'consistent':6,'resource_cost':{'U':100},'total_expansions':10},cand_dev_obs={'resource_cost':{'U':100}})
        self.assertEqual(select_winner([e('ordinary',6,100),e('escape',6,90)],object_ranking_mode='three_bank_u'),1)
        self.assertEqual(select_winner([e('ordinary',6,100),e('escape',5,1)],object_ranking_mode='three_bank_u'),0)
        self.assertEqual(select_winner([e('escape',6,90),e('ordinary',6,100)],object_ranking_mode='three_bank_u'),0)

    def test_09_hidden_labels_and_hashseed(self):
        script="import sys;sys.path[:0]=['.','rsi_r_2','diagnostics'];from test_F_escape import *;print(sha(logical(boundary(hidden=sys.argv[1]=='yes')[0])))"
        hashes=[]
        for seed,hidden in [('1','no'),('2','yes')]:
            p=subprocess.run([sys.executable,'-B','-c',script,hidden],cwd=ROOT,env={**os.environ,'PYTHONHASHSEED':seed},capture_output=True,text=True,check=True);hashes.append(p.stdout.strip())
        self.assertEqual(hashes[0],hashes[1]);self.assertEqual(hashes[0],sha(logical(self.real)))
        print('hidden/hashseed parity:',hashes[0],flush=True)

    def test_10_checkpoint_resume(self):
        c=small_cfg(generations=3,escape_mode='heuristic_v1',meta_limit=12,max_evals=6)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'journal.sqlite3';m=manager(path,c);full=run_capped(c)
            script="import sys;sys.path[:0]=['.','rsi_r_2','diagnostics'];from test_F_escape import *;c=small_cfg(generations=3,escape_mode='heuristic_v1',meta_limit=12,max_evals=6);r=run_capped(c,checkpoint=manager(Path(sys.argv[1]),c),max_generations=1);print(len(r['transitions']))"
            for i in range(3):
                proc=subprocess.run([sys.executable,'-B','-c',script,str(path)],cwd=ROOT,env={**os.environ,'PYTHONHASHSEED':str(i+1)},capture_output=True,text=True,check=True)
                self.assertEqual(proc.stdout.strip(),str(i+1));r=m.load()
                self.assertEqual(r['transitions'][-1]['state']['escape_tried_sigs'],full['transitions'][i]['state']['escape_tried_sigs'])
            r['semantic_digest']=semantic_digest(r)
            self.assertTrue(any(x['state']['escape_tried_sigs'] for x in full['transitions']))
            self.assertEqual(sha(logical(r)),sha(logical(full)));self.assertEqual(r['semantic_digest'],full['semantic_digest']);self.assertTrue(verify_campaign(r))
            with self.assertRaisesRegex(ValueError,'identity mismatch'):manager(path,c.with_overrides(escape_mode='off')).load()
            off=Path(d)/'off.sqlite3';off_cfg=c.with_overrides(escape_mode='off');run_capped(off_cfg,checkpoint=manager(off,off_cfg),max_generations=1)
            with self.assertRaisesRegex(ValueError,'identity mismatch'):manager(off,c).load()
        print('checkpoint rotation states:',[x['state']['escape_tried_sigs'] for x in full['transitions']],flush=True)

if __name__=='__main__':unittest.main(verbosity=2)
