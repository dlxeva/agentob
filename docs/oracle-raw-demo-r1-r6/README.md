# Liquid vs NRG · Mirage R1–R6 raw-demo oracle

English: independent re-parse of the Release demo (SHA-256 match) and a Rule baseline review of rounds 1–6. These files are the audit corpus for First Blood Pre-roll. They are development rounds, not a threshold-tuning set.

中文：对 Release demo 的独立重解析（SHA-256 一致），以及 R1–R6 的 Rule 基线审阅。这是 First Blood Pre-roll 的审计语料。它们是开发回合，不是用来拧阈值的测试集。

## Files

| File | What it is |
| --- | --- |
| `AgentOB_raw_demo_oracle_review_R1-R6.md` | Oracle write-up: predictive signal, first blood, nearest-pair ceiling, `distance/250` proxy, R4 tick 21080, multi-kill clusters |
| `rule_kill_preroll_eval.csv` | Rule POV at 3s / 2s / 1s before each of 47 kills |
| `oracle_kill_precontact.csv` | Global nearest T–CT pair vs the true kill pair at 1s / 2s / 3s / 5s |

## Demo

Do not commit the `.dem` or parquet.

- Release: [demo-liquid-nrg-m2-mirage-v0](https://github.com/dlxeva/agentob/releases/tag/demo-liquid-nrg-m2-mirage-v0)
- File: `liquid-vs-nrg-m2-mirage.dem`
- SHA-256: `d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f`
- Download and parse: [`../analysis-toolkit-v0.md`](../analysis-toolkit-v0.md), [`../../data/demos/MANIFEST.md`](../../data/demos/MANIFEST.md)

The review reran Rule from repository baseline `caaae788` (no Jev call). `agree(Rule↔Jev)` is not this corpus.

## How to read it

Hard metric definition and the evaluator: [`../first-blood-preroll-v0.md`](../first-blood-preroll-v0.md).

```bash
python -m agentob.eval_preroll --check-golden
```

That command only reads these CSVs. It does not need the demo, parquet, or `TYPESAFE_API_KEY`.
