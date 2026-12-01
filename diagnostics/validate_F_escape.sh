#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
D=logs/escape_validation
mkdir -p "$D"
run() { local name="$1"; shift; set +e; "$@" >"$D/${name}.log" 2>&1; local rc=$?; set -e; printf '%s\n' "$rc" >"$D/${name}.exit"; return "$rc"; }
run regression python3 -B -m unittest discover -s rsi_r_2/tests
run F0 python3 -B diagnostics/test_F0.py
run F1 python3 -B diagnostics/test_F1_fast.py
run checkpoints python3 -B diagnostics/test_checkpoints.py
run F_escape python3 -B diagnostics/test_F_escape.py
printf 'all suites passed\n' > "$D/validation_complete.txt"
