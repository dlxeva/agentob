#!/bin/bash
m=$1; id=$(basename $m .json)
[ -f summaries/$id.json ] && exit 0
PYTHONPATH=${AGENTOB_REPO:?set AGENTOB_REPO}/src ${PYTHON:-python} -m agentob.map_event_prior_adapter \
  --manifest $m --zone-fill zone-fill-v2.json --motion-features --drop-pre-live-duels --targets kill --horizons 3 \
  --out samples/$id.jsonl --anchor-out anchors/$id.jsonl --events-out events/$id.jsonl > summaries/$id.tmp 2>&1 \
  && mv summaries/$id.tmp summaries/$id.json && echo "ok $id" || echo "FAIL $id $(tail -c 300 summaries/$id.tmp)"
