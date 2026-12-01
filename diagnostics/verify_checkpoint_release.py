#!/usr/bin/env python3
"""Verify historical integrity without treating the intentionally replaced runner as unchanged."""
import hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()

def main():
 checked=0
 for line in (ROOT/'SHA256SUMS_SPRINT1.txt').read_text().splitlines():
  expected,name=line.split(maxsplit=1);name=name.lstrip('*');p=ROOT/name
  if p.resolve()==(ROOT/'run_capped_population.py').resolve():p=ROOT/'provenance/run_capped_population_pre_checkpoint.py'
  if sha(p)!=expected:raise SystemExit(f'Historical hash mismatch: {name}')
  checked+=1
 print(f'Historical manifest: {checked}/{checked} hashes matched (old runner retained in provenance).')
 # Stronger guarantee: verify all modules/test sources listed in original population manifest.
 checked=0
 for line in (ROOT/'POPULATION_SOURCE_SHA256.txt').read_text().splitlines():
  expected,name=line.split(maxsplit=1);p=ROOT/name
  if p.resolve()==(ROOT/'run_capped_population.py').resolve():p=ROOT/'provenance/run_capped_population_pre_checkpoint.py'
  if sha(p)!=expected:raise SystemExit(f'Historical population source mismatch: {name}')
  checked+=1
 print(f'Historical population sources: {checked}/{checked} hashes matched (old runner retained in provenance).')
if __name__=='__main__':main()
