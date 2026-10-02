# Real Mirage corpus：报告、预注册与小型结果（v0–v5）

这里只放**小文本**：报告、预注册、manifest、结果 JSON。不放 `.dem`、压缩包、parquet、derived 目录或模型 pickle。
总结与接手说明见 [`../HANDOFF-real-mirage-v5.md`](../HANDOFF-real-mirage-v5.md)。重跑脚本在 [`../../tools/real-mirage-corpus/`](../../tools/real-mirage-corpus/)。

## 路径约定（重要）

这些文件是从本地语料目录**原样复制**的，没有改动字节，所以哈希仍然有效。它们里面的绝对路径对应关系如下：

| 文件里写的 | 含义 / 现在用 |
| --- | --- |
| `/workspace/agentob-corpus/…`；报告里不带前缀的 `v4/…`、`v5/…`、`runs-v2/…`、`derived-v2/…`、`models/…` | 语料根目录，在 tools 里写作 `$AGENTOB_CORPUS`。报告提到的 `*.py` 现在都在 `tools/real-mirage-corpus/`（文件名对照见那里的 README） |
| `/workspace/agentob-realmirage/…` | 本仓库根目录（`$AGENTOB_REPO`） |
| `/workspace/agentob/…` | 另一个工作副本（只出现在 Liquid–NRG 的 `parse_meta.json` 里），可以忽略 |

manifest（`data/manifest-*.json`、`data/runs-v2/manifests/*.json`）里的 `ticks_path` 等字段也是绝对路径。要在别的机器上用，可以先改写一份再交给适配器：

```bash
sed "s#/workspace/agentob-corpus#$AGENTOB_CORPUS#g" data/manifest-v2.json > "$AGENTOB_CORPUS/manifest-v2.json"
```

## 内容

- `reports/report-real-mirage-v{0..5}.md`：每一轮的报告。v2–v5 的第 0 节就是那一轮的预注册。
- `prereg/prereg-v{2..5}-frozen.md` 和 `prereg-v{2..5}.sha256`：冻结副本，以及当时记下的哈希（原样保留，里面写的是当时的文件名）。
  可以用 `sha256sum -c SHA256SUMS` 校验；也可以确认 `reports/report-real-mirage-vN.md` 的前 `stat -c %s prereg/prereg-vN-frozen.md` 个字节，哈希与冻结副本一致：

  ```bash
  for v in 2 3 4 5; do n=$(stat -c %s prereg/prereg-v$v-frozen.md); head -c $n reports/report-real-mirage-v$v.md | sha256sum; done
  ```

  预期依次是：
  - v2 `69bf8694…fd07`
  - v3 `277bf214…67c2`
  - v4 `37ce4469…bc20`
  - v5 `1072f2cb…a796`
- `data/`
  - **语料定义**：
    - `manifest-primary.json`、`manifest-no-trunc.json`、`manifest-strict14185.json`：v0，5 张 Sept 地图加 Liquid–NRG。
    - `manifest-v1.json`。
    - `manifest-v2.json`：33 张图，即 18 train / 10 validation / 5 test，并附 `excluded`。
    - `hf-selection-v2.json`：HF 选择结果，冻结规则见 `tools/real-mirage-corpus/hf_select.py`。
    - `sept-demos.json`：Sept 地图名对应的 .dem 路径。
    - `corpus-v2-checks.json`：逐场 sha256、回合数和解析检查。
  - `runs-v0/`：v0 的 kernel/adapter 报告（distance vs map_prior），包括 knife 修复前后、去截断和严格 14185 这几个敏感性分析。
  - `runs-v1/`：区域补全（`zone-fill-k16.json`），z0/z1 适配器和打分器报告。
  - `runs-v2/`：
    - `zone-fill-v2.json`：在 18 张 train 上拟合，是适配器的输入。`zone-fill-v2-tr19-superseded.json` 已作废，没有用于任何结果。
    - `geometry-occupancy-check.json`
    - `adapter-overview.json`、`excluded-hltv-2393035.json`
    - `scorer-v2-{validation,test}.json`、`scorer-v3-{validation,test,validation+test}.json`
    - `manifests/`、`summaries/`：逐场的适配器 manifest 和摘要。
  - `v4/`：`v4_results.json`、`per_map.json`、`v4_diag*.json`（事后诊断）、`parity_live_vs_table.json`（线上特征与离线表的一致性）。
  - `v5/`：
    - `v5_results.json`：所有 arm 和 split 的对比与副作用统计。
    - `train_selection.json`：只在 train 上做的阈值选择。
    - `selection-v5.sha256`：在任何 val/test 策略运行之前记下的哈希。
  - `models/pair_gbdt_v3a.export.json`：导出时的元数据（sha256、sklearn 版本、表的 sha）。

没有提交、需要重新生成的东西：demo 和 rar（约 15 GB HF 加约 2.4 GB HLTV）、`derived*/`（parquet）、`runs-v2/pairs-v2.parquet`（sha256 `0a1db101…7158`）、样本、锚点和事件的 jsonl、director 的 `decisions.jsonl`（v4 和 v5 加起来约 6.6 GB）、`v4/facts/*.pkl`、模型 pickle。重建步骤见 HANDOFF。
