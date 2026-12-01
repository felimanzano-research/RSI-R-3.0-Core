#!/usr/bin/env python3
"""V22 integration gate. Real directed experiments and negative controls."""
import copy, json, os, subprocess, tempfile, unittest
from test_G2_meta_components import Contracts, ROOT, W
from run_capped_population import CONFIGS, RSIConfig, run_capped, GEN_LIMIT, CAM_LIMIT, VERSION, WEIGHTS, sha, semantic_digest
from checkpoint_manager import CheckpointManager, identity
from replay_checkpoints import logical
from campaign import run_campaign, audit_campaign, audit_generation
from pathlib import Path
import sys

def short_cfg(arm='G2_meta'):
    return RSIConfig(seed=60332,generations=2,bank_size=2,task_budget=100,transfer_budget=150,meta_budget=20,max_evals=2,transactional=True,**CONFIGS[arm])

class Integration(unittest.TestCase):
    def test_population_config_and_frozen_campaign(self):
        for arm in ('F_bridge','F_escape'):
            r=short_cfg(arm).record()
            self.assertTrue(all(k not in r for k in ('second_order_mode','freeze_meta','meta_stitch_mode','preserve_policy_occurrences','meta_mutation_depth')))
        for arm in ('G2_meta','G2_frozen_meta'):
            cfg=short_cfg(arm)
            c=run_campaign(cfg,include_baselines=False,meter_resources=True,meter_weights=W,generation_u_limit=GEN_LIMIT)
            audit_campaign(c,require_baselines=False)
        from dataclasses import replace
        with self.assertRaises(ValueError):replace(short_cfg('G2_meta'),freeze_meta=True)
    def test_cold_audit_and_tampering(self):
        r=json.loads((ROOT/'logs/V22_integration/evolved_generation.json').read_text())
        audit_generation(r)
        candidates=r['meta_search']['evaluated_candidates'];i=next(i for i,e in enumerate(candidates) if e.get('real_v1_assay',{}).get('assay_complete'))
        for fault in ('false_complete','over_limit','false_promotion'):
            x=copy.deepcopy(r);e=x['meta_search']['evaluated_candidates'][i];a=e['real_v1_assay']
            if fault=='false_complete':a['assay_complete']=False
            if fault=='over_limit':a['shared']['U']=190_000_001
            if fault=='false_promotion':a['assay_complete']=False;e['accepted']=True
            with self.assertRaises((ValueError,AssertionError)):audit_generation(x)
    def test_G2_checkpoint_resume(self):
        c=short_cfg();full=run_capped(c)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'state.sqlite3';m=CheckpointManager(p,identity(c,GEN_LIMIT,CAM_LIMIT,VERSION,WEIGHTS))
            script="""import sys;sys.path[:0]=['.','rsi_r_2','diagnostics'];from test_G2_meta_integration import *; c=short_cfg();m=CheckpointManager(Path(sys.argv[1]),identity(c,GEN_LIMIT,CAM_LIMIT,VERSION,WEIGHTS));r=run_capped(c,checkpoint=m,max_generations=1);print(len(r['transitions']))"""
            for i in (1,2):
                proc=subprocess.run([sys.executable,'-B','-c',script,str(p)],cwd=ROOT,env={**os.environ,'PYTHONHASHSEED':str(i)},capture_output=True,text=True,check=True)
                self.assertEqual(proc.stdout.strip(),str(i))
            restored=m.load();restored['semantic_digest']=semantic_digest(restored)
            self.assertEqual(sha(logical(full)),sha(logical(restored)))
            self.assertEqual(full['semantic_digest'],restored['semantic_digest'])
            for arm in ('F_escape','G2_frozen_meta'):
                with self.assertRaises(ValueError):CheckpointManager(p,identity(short_cfg(arm),GEN_LIMIT,CAM_LIMIT,VERSION,WEIGHTS)).load()
if __name__=='__main__':unittest.main(verbosity=2)
