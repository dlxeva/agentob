#!/bin/bash
# one harness run: $1 out_dir  $2 derived_dir  rest = extra flags
out=$1; d=$2; shift 2
[ -f $out/decisions.jsonl ] && exit 0
mkdir -p $(dirname $out)
POLARS_MAX_THREADS=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONPATH=${AGENTOB_REPO:?set AGENTOB_REPO}/src ${PYTHON:-python} -m agentob.harness \
  --ticks $d/ticks.parquet --events $d/events.parquet --every-n-ticks 32 --engine rule -o $out --quiet "$@" > $out.log 2>&1 || echo "FAIL $out"
