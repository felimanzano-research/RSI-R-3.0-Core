#!/usr/bin/env python3
"""Mechanical tests: no new population seeds; separate scratch directories."""
import contextlib, gzip, json, os, sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from checkpoint_manager import CheckpointManager,identity,atomic_json,campaign_lock,digest,_decode,_encode,_chain
from run_capped_population import run_capped,verify_campaign,semantic_digest,sha,RSIConfig,VERSION,WEIGHTS,work
from replay_checkpoints import logical

def cfg():
 return RSIConfig(seed=60332,generations=4,bank_size=1,task_budget=24,transfer_budget=30,meta_budget=8,meta_limit=3,max_evals=1,use_stitch=False,gate_mode='pareto_u',use_val_bridge=True,meta_frontier='slots_e1',meta_selection='batch',transactional=True)

def manager(path,c,gl,cl):return CheckpointManager(path,identity(c,gl,cl,VERSION,WEIGHTS))

class Tests(unittest.TestCase):
 def test_atomic_failure_and_lock(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'x.json.gz';atomic_json(p,{'x':1},compressed=True)
   with patch('checkpoint_manager.os.replace',side_effect=OSError('injected')):
    with self.assertRaises(OSError):atomic_json(p,{'x':2},compressed=True)
   with gzip.open(p,'rt') as f:self.assertEqual(json.load(f),{'x':1})
   with campaign_lock(d):
    with self.assertRaises(BlockingIOError):
     with campaign_lock(d):pass
 def test_resume_and_fail_closed(self):
  c=cfg();gl=50_000_000;cl=20_000_000
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'checkpoint.sqlite3';m=manager(p,c,gl,cl)
   full=run_capped(c,gl,cl);partial=run_capped(c,gl,cl,checkpoint=m,max_generations=1)
   with self.assertRaises(AssertionError):verify_campaign(partial)
   self.assertTrue(verify_campaign(partial,partial=True))
   script="""import sys;sys.path[:0]=['.','rsi_r_2','diagnostics'];from test_checkpoints import *; c=cfg();m=manager(Path(sys.argv[1]),c,50000000,20000000);r=run_capped(c,50000000,20000000,checkpoint=m,max_generations=1);print(len(r['transitions']))"""
   for expected in (2,3,4):
    proc=subprocess.run([sys.executable,'-B','-c',script,str(p)],cwd=ROOT,env={**os.environ,'PYTHONHASHSEED':str(expected)},capture_output=True,text=True,check=True)
    self.assertEqual(proc.stdout.strip(),str(expected))
   restored=m.load();restored['semantic_digest']=semantic_digest(restored)
   self.assertEqual(full['semantic_digest'],restored['semantic_digest']);self.assertEqual(sha(logical(full)),sha(logical(restored)));self.assertTrue(verify_campaign(restored))
   with self.assertRaises(ValueError):manager(p,c,gl+1,cl).load()
   # Change bytes without changing the generation-chain checksum.
   with contextlib.closing(sqlite3.connect(p)) as db, db:
    blob,checksum=db.execute('SELECT payload,checksum FROM generations WHERE generation=3').fetchone()
    v=_decode(blob);v['row']['campaign_spent']+=1;bad=_encode(v)
    db.execute('UPDATE generations SET payload=? WHERE generation=3',(bad,))
   with self.assertRaises(ValueError):m.load()
   # Even a recomputed chain cannot hide inconsistent resource arithmetic.
   with contextlib.closing(sqlite3.connect(p)) as db, db:
    previous=db.execute('SELECT checksum FROM generations WHERE generation=2').fetchone()[0]
    db.execute('UPDATE generations SET checksum=? WHERE generation=3',(_chain(previous,3,bad),))
   with self.assertRaises(AssertionError):run_capped(c,gl,cl,checkpoint=m)
   p.write_bytes(b'bad sqlite')
   with self.assertRaises(sqlite3.DatabaseError):m.load()
 def test_process_kill_rolls_back(self):
  c=cfg();gl=50_000_000;cl=20_000_000
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'checkpoint.sqlite3';m=manager(p,c,gl,cl)
   run_capped(c,gl,cl,checkpoint=m,max_generations=1)
   original=m.load()
   script="""import sqlite3,sys,time;sys.path[:0]=['.','rsi_r_2'];from checkpoint_manager import campaign_lock
from pathlib import Path
with campaign_lock(Path(sys.argv[1]).parent):
 db=sqlite3.connect(sys.argv[1]);db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE');db.execute('DELETE FROM generations');print('open',flush=True);time.sleep(60)
"""
   with subprocess.Popen([sys.executable,'-B','-c',script,str(p)],cwd=ROOT,stdout=subprocess.PIPE,text=True) as proc:
    self.assertEqual(proc.stdout.readline().strip(),'open');proc.kill();proc.wait()
   with campaign_lock(d):self.assertEqual(m.load(),original)
 def test_completed_transitions(self):
  from test_F1_fast import cfg as small_cfg
  c=small_cfg(generations=3);gl=6_500_000_000;cl=72_000_000_000
  with tempfile.TemporaryDirectory() as d:
   m=manager(Path(d)/'checkpoint.sqlite3',c,gl,cl)
   full=run_capped(c,gl,cl)
   for _ in range(3):r=run_capped(c,gl,cl,checkpoint=m,max_generations=1)
   self.assertTrue(any(x['record'] is not None for x in r['transitions']))
   self.assertEqual(sha(logical(full)),sha(logical(r)))
   self.assertEqual(full['semantic_digest'],r['semantic_digest'])
 def test_completed_and_orphan_archive(self):
  import shutil
  with tempfile.TemporaryDirectory() as d:
   dst=Path(d)/'F_bridge'/'60335';dst.mkdir(parents=True)
   src=ROOT/'results_F_capped'/'F_bridge'/'60335'
   shutil.copy2(src/'campaign.json.gz',dst/'campaign.json.gz')
   self.assertEqual(work((d,'F_bridge',60335))[1],'complete')
   self.assertEqual(json.loads((src/'summary.json').read_text()),json.loads((dst/'summary.json').read_text()))
   self.assertEqual(work((d,'F_bridge',60335))[1],'cached')
   (dst/'campaign.json.gz').unlink()
   with self.assertRaises(ValueError):work((d,'F_bridge',60335))
if __name__=='__main__':unittest.main(verbosity=2)
