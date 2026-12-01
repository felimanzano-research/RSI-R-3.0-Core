#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
# Gate launcher: refuses to run on stale/incomplete regression, regardless of partial logs.
python3 -B - <<'PY'
import json,re,sys
from pathlib import Path
sys.path[:0]=['.','rsi_r_2']
from checkpoint_manager import source_identity
p=Path('logs/escape_validation')
assert (p/'validation_complete.txt').read_text().strip()=='all suites passed'
assert source_identity()==json.loads((p/'source_identity.json').read_text())
assert json.loads((p/'dag.json').read_text())['unchanged']
for name,count in [('regression',122),('F0',8),('F1',11),('checkpoints',5),('F_escape',10)]:
 assert int((p/(name+'.exit')).read_text())==0
 log=(p/(name+'.log')).read_text()
 assert re.search(r'Ran\s+'+str(count)+r'\s+tests?\s+in',log) and re.search(r'^OK\s*$',log,re.M),(name,count)
print('Authorized: 156/156 tests and unchanged internal DAG, frozen source identity.',flush=True)
PY
if (( $# )) && { (( $# != 2 )) || [[ "$1" != --max-generations-per-job || ! "$2" =~ ^[1-9][0-9]*$ ]]; }; then
  echo 'Only optional --max-generations-per-job N is supported' >&2; exit 2
fi
python3 -u -B run_capped_population.py --out results_F_escape --variants F_escape --seeds $(seq 60332 60351) --allow-partial-development --workers 4 "$@"
