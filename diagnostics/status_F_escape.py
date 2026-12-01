#!/usr/bin/env python3
"""Read-only operational progress. Partial campaigns never enter Gate 1."""
import json,sqlite3
from contextlib import closing
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'results_F_escape'/'F_escape'
rows=[]
for seed in range(60332,60352):
    p=ROOT/str(seed);db=p/'checkpoint.sqlite3'
    if (p/'campaign.json.gz').exists() and (p/'summary.json').exists():n=20;s='published'
    elif (p/'campaign.json.gz').exists():n=20;s='awaiting_summary'
    elif db.exists():
        try:
            with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True,timeout=.25)) as con:
                n=con.execute('SELECT COUNT(*) FROM generations').fetchone()[0]
            s='checkpoint'
        except sqlite3.Error:n=None;s='busy_or_unreadable'
    else:n=0;s='not_started'
    rows.append(dict(seed=seed,generations=n,status=s))
print(json.dumps(dict(published=sum(r['status']=='published' for r in rows),persisted=sum(r['generations'] or 0 for r in rows),rows=rows)))
