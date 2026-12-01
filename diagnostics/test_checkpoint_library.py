#!/usr/bin/env python3
"""Fixture-based checks of dynamic task and meta primitives, not population evidence."""
import json,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from core import C,V,tuples
from task_families import macro_mux
from policy import ANCESTOR,Policy
from stitch import DualLibrary,TaskPrimitive,MetaPrimitive,task_helper_semantics,audit_dual_library
from rsi import LineageEntry
from run_capped_population import state,sha

class Library(unittest.TestCase):
 def test_dynamic_primitives_and_ordered_corpus_roundtrip(self):
  params=('a','b','c');body=macro_mux(*map(V,params));(_,arity,code),redundant=task_helper_semantics(params,body)
  self.assertFalse(redundant)
  task=TaskPrimitive('abs_0',params,body,arity,code,uses=3)
  hinge=C('p_ifpos',C('p_sub',V('a'),V('b')),C('p_sub',V('a'),V('b')),0)
  meta=MetaPrimitive('mabs_0',('a','b'),hinge,2,uses=4)
  lib=DualLibrary(task_primitives=(task,),meta_primitives=(meta,),max_task=4,max_meta=4)
  p=lib.bind_policy(Policy(C('mabs_0',V('cost'),V('matched')),0,0,0,0,V('cost'),extra_ops=lib.meta_extra_ops))
  archive=(p,lib.bind_policy(ANCESTOR));corpus=(C('abs_0',V('x0'),V('x1'),V('x2')),C('abs_0',V('x2'),V('x1'),V('x0')))
  st=json.loads(json.dumps(state(p,lib,archive,corpus)));line=LineageEntry.root_for_policy(p,dual_library=lib)
  lib2=DualLibrary.from_record(st['library']);p2=Policy.from_record(st['policy']);a2=tuple(Policy.from_record(x) for x in st['archive']);c2=tuple(tuples(x) for x in st['corpus'])
  self.assertEqual(sha(state(p2,lib2,a2,c2)),sha(st));self.assertEqual(p,p2);self.assertEqual(archive,a2);self.assertEqual(corpus,c2);self.assertEqual(lib,lib2)
  self.assertEqual(line,LineageEntry.from_record(json.loads(json.dumps(line.record()))));self.assertGreater(audit_dual_library(st['library']),0)
if __name__=='__main__':unittest.main(verbosity=2)
