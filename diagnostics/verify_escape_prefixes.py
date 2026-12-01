#!/usr/bin/env python3
"""Verify stopped partial journals. Do not use while a writer holds its lock."""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from checkpoint_manager import CheckpointManager,identity,campaign_lock
from run_capped_population import CONFIGS,RSIConfig,verify_campaign,GEN_LIMIT,CAM_LIMIT,VERSION,WEIGHTS
from analyze_F_escape import check_costs
rows=[]
for seed in range(60332,60352):
    p=ROOT/'results_F_escape'/'F_escape'/str(seed);db=p/'checkpoint.sqlite3'
    if not db.exists():continue
    cfg=RSIConfig(seed=seed,generations=20,transactional=True,**CONFIGS['F_escape'])
    with campaign_lock(p):
        m=CheckpointManager(db,identity(cfg,GEN_LIMIT,CAM_LIMIT,VERSION,WEIGHTS));r=m.load()
        if r is None:continue
        verify_campaign(r,partial=True,check_digest=False);checks=check_costs(r)
        rows.append(dict(seed=seed,generations=len(r['transitions']),learning_U=r['learning_U'],hard_commit_failures=r['hard_commit_failures'],cost_identities=checks,state_sha256=r['transitions'][-1]['state_sha256']))
print(json.dumps(rows,indent=2))
