#!/usr/bin/env python3
"""Replay the earlier directed suites without rewriting their evidence files."""
import sys,unittest
from pathlib import Path
root=Path(__file__).resolve().parents[1];sys.path[:0]=[str(root),str(root/'rsi_r_2')]
import test_G2_memory_A1 as memory,test_G2_assay_A2 as assay
memory.ROOT=assay.ROOT=root/'logs/G2_A3/test_scratch'
suite=unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromModule(x) for x in (memory,assay)])
result=unittest.TextTestRunner(verbosity=2).run(suite);sys.exit(not result.wasSuccessful())
