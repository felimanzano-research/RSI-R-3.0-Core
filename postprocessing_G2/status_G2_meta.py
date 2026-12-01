#!/usr/bin/env python3
"""Read-only progress, no partial archive enters scientific aggregate."""
import argparse,json,sqlite3
from contextlib import closing
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--population',type=Path,default=ROOT/'results_G2_meta');a=p.parse_args()
rows=[]
for arm in ('G2_meta','G2_frozen_meta'):
    for seed in range(60332,60352):
        q=a.population/arm/str(seed);db=q/'checkpoint.sqlite3'
        if (q/'campaign.json.gz').exists() and (q/'summary.json').exists():n=20;s='published'
        elif (q/'campaign.json.gz').exists():n=20;s='awaiting_summary'
        elif db.exists():
            try:
                with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True,timeout=.25)) as con:n=con.execute('SELECT COUNT(*) FROM generations').fetchone()[0]
                s='checkpoint'
            except sqlite3.Error:n=None;s='busy_or_unreadable'
        else:n=0;s='not_started'
        rows.append(dict(arm=arm,seed=seed,generations=n,status=s))
print(json.dumps(dict(published=sum(r['status']=='published' for r in rows),persisted=sum(r['generations'] or 0 for r in rows),rows=rows)))
