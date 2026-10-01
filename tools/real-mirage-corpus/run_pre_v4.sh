#!/bin/bash
# Pre-change (f94eb1e snapshot) Rule harness runs, flag does not exist yet.
set -e
PY=${PYTHON:-python}
export PYTHONPATH=${AGENTOB_CORPUS:?set AGENTOB_CORPUS}/v4/src-f94eb1e
for d in "$@"; do
  name=$(basename $d)
  out=${AGENTOB_CORPUS:?set AGENTOB_CORPUS}/v4/pre/$name
  [ -f $out/decisions.jsonl ] && continue
  $PY -m agentob.harness --ticks $d/ticks.parquet --events $d/events.parquet --every-n-ticks 32 --engine rule -o $out --quiet > $out.log 2>&1 || echo "FAIL $name"
done
