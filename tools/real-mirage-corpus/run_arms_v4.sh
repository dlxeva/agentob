#!/bin/bash
# v4 arms on current repo code. $1 = off|on, rest = derived dirs.
arm=$1; shift
PY=${PYTHON:-python}
export PYTHONPATH=${AGENTOB_REPO:?set AGENTOB_REPO}/src
FLAGS=""
[ "$arm" = on ] && FLAGS="--contact-ranker pair_gbdt_v3a --contact-ranker-model ${AGENTOB_CORPUS:?set AGENTOB_CORPUS}/models/pair_gbdt_v3a.pkl"
mkdir -p ${AGENTOB_CORPUS:?set AGENTOB_CORPUS}/v4/$arm
for d in "$@"; do
  name=$(basename $d)
  out=${AGENTOB_CORPUS:?set AGENTOB_CORPUS}/v4/$arm/$name
  [ -f $out/decisions.jsonl ] && continue
  $PY -m agentob.harness --ticks $d/ticks.parquet --events $d/events.parquet --every-n-ticks 32 --engine rule -o $out --quiet $FLAGS > $out.log 2>&1 || echo "FAIL $name"
done
echo DONE
