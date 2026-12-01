#!/usr/bin/env python3
"""Instrument calls without changing arguments, results or logical charges."""
import json,sys,functools
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
import meta_search as ms, productivity_assay as pa
from resource_meter import current, BudgetExhausted
rows=[]
def wrap(module,name,kind):
    orig=getattr(module,name)
    @functools.wraps(orig)
    def f(*a,**kw):
        ledger=current(); start=ledger.spent if ledger else 0; status='completed'
        frame=sys._getframe(1); line=frame.f_lineno; caller=frame.f_code.co_name
        if caller=='eval_bank':frame=frame.f_back;line=frame.f_lineno;caller=frame.f_code.co_name
        try:return orig(*a,**kw)
        except BudgetExhausted:status='truncated';raise
        finally:
            if ledger:rows.append(dict(stage=kind,caller=caller,line=line,U=ledger.spent-start,status=status,limit=ledger.limit))
    setattr(module,name,f)
wrap(ms,'evaluate','object_bank');wrap(ms,'best_first','meta_depth2');wrap(ms,'extract_bank_conflicts','conflict_extraction');wrap(pa,'evaluate','bridge_or_acquisition_bank');wrap(pa,'contextual_acquisition_step','acquisition_inclusive')
target = 'run_G2_A3_assay.py' if '--reduced' in sys.argv else 'run_G2_A2_assay.py'
label = 'reduced' if '--reduced' in sys.argv else 'original'
try:
    src=(ROOT/'diagnostics'/target).read_text().replace("ROOT/'logs/G2_A2/assay.json'","ROOT/'logs/G2_A3/assay_profile_result.json'").replace("ROOT/'logs/G2_A3/assay.json'","ROOT/'logs/G2_A3/assay_reduced_profile_result.json'")
    exec(compile(src,str(ROOT/'diagnostics'/target),'exec'),dict(__file__=str(ROOT/'diagnostics'/target),__name__='__main__'))
finally:
    (ROOT/f'logs/G2_A3/profile_{label}.json').write_text(json.dumps(rows,indent=2))
