#!/usr/bin/env python3
"""Read-only progress view. Counts are operational, not a population audit."""
import argparse,json,sqlite3
from contextlib import closing
from pathlib import Path

def main():
 p=argparse.ArgumentParser();p.add_argument('--input',required=True);a=p.parse_args();root=Path(a.input);rows=[]
 for arm in ('A_capped','H_capped','F_bridge','F_bridge_stitch'):
  for seed in range(60332,60352):
   d=root/arm/str(seed);db=d/'checkpoint.sqlite3';archive=d/'campaign.json.gz';summary=d/'summary.json'
   if archive.exists() and summary.exists():status='complete_files';n=20
   elif archive.exists():status='awaiting_summary';n=20
   elif db.exists():
    try:
     with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True,timeout=0.25)) as con:
      n=con.execute('SELECT COUNT(*) FROM generations').fetchone()[0]
     status='checkpoint'
    except sqlite3.Error as e:status='unreadable_or_busy';n=None
   else:continue
   rows.append(dict(arm=arm,seed=seed,generations=n,status=status))
 print(json.dumps(rows,indent=2))
if __name__=='__main__':main()
