#!/usr/bin/env python3
"""Pre-population audit of bank support; no search, promotion or labels to learner."""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'rsi_r_2'))
from task_families import banks,make_val_bridge,provision_g2_inner_banks,make_bank,modular_catalog
out=[]
for seed in range(60332,60352):
    br=make_val_bridge(seed,6,3);excluded={tuple(t['expected']) for t in br}
    for g in range(20):
        b=banks(seed,g,6,3);inner=provision_g2_inner_banks(seed,g,b,br)
        excluded.update(tuple(t['expected']) for xs in list(b.values())+list(inner) for t in xs)
    row=dict(seed=seed,unique_w3=sum(len(x)==8 for x in excluded),unique_w4=sum(len(x)==16 for x in excluded),new_banks={})
    for label,w,n in [('dev',3,3),('val',3,3),('bridge',4,6)]:
        try:
            x=make_bank(f'g2_meta_transplant_v1:{seed}:{label}',n,w,excluded=excluded)
            excluded.update(tuple(t['expected']) for t in x)
            row['new_banks'][label]=dict(available=len(x),requested=n)
        except ValueError as exc:row['new_banks'][label]=dict(available=0,requested=n,error=str(exc))
    out.append(row)
report=dict(note='Strict truth-table disjunction from all scheduled outer and inner banks. Provisioning only, before actual population; unused banks may in fact not be evaluated.',catalog_sizes={str(w):len({b.expected for z in modular_catalog(w,3).values() for b in z}) for w in (3,4)},rows=out)
(ROOT/'logs/V22_integration/transplant_bank_support.json').write_text(json.dumps(report,indent=2));print(json.dumps(report['catalog_sizes']),sum(r['new_banks']['dev']['available']==0 for r in out),sum(r['new_banks']['bridge']['available']==6 for r in out))
