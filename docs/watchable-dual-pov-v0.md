# Watchable dual POV v0

English below. 中文在后半。This is a review path, not a metric and not a policy change.

Rule and Jev already write per-tick logs. `compare.md` is a disagreement table. v0 adds a **watchable** same-round sheet: a shot list you can scrub, then the tick rows underneath. No video file. Picture first, logs second.

Review **one high-agreement round and one high-disagreement round**. On the local Liquid vs NRG Mirage development sample that is **R1 or R6** (high agree) plus **R4** (high disagree). Those rates are diagnostics from the local notes, not a quality target. Do not retune OB thresholds, `CLEAR_P0`, contact radius, or editorial knobs to chase them. See [`eval-metrics-v0.md`](eval-metrics-v0.md).

`agree` on this sheet is the final camera: `target_player_id`. KEEP vs SWITCH stays in its own column. `compare.md` also requires the action to match; do not mix the two definitions.

## Logs are local

`data/derived/` is gitignored. v0 points at:

- `data/derived/liquid-vs-nrg-m2-mirage/r1-compare-v5/decisions_rule.jsonl`
- `data/derived/liquid-vs-nrg-m2-mirage/r1-compare-v5/decisions_jev.jsonl`
- `data/derived/liquid-vs-nrg-m2-mirage/r4-compare-v5/decisions_rule.jsonl`
- `data/derived/liquid-vs-nrg-m2-mirage/r4-compare-v5/decisions_jev.jsonl`

Use `r6-compare-v5` instead of R1 when you want the other high-agreement round. If those directories are not on disk, regenerate them, then export. The exporter only reads the jsonl. It does not need `compare.md`.

## Regenerate

Demo and parquet stay off git. Download the Release asset into `data/demos/` first ([`../data/demos/MANIFEST.md`](../data/demos/MANIFEST.md); full command map in [`analysis-toolkit-v0.md`](analysis-toolkit-v0.md)). Parse if `ticks.parquet` / `events.parquet` are missing ([`r1-compare.md`](r1-compare.md)).

Chain check, no API key (mock is not an effect report; it will not reproduce the live R1/R4 agreement notes):

```bash
python -m agentob.r1_compare \
  --derived data/derived/liquid-vs-nrg-m2-mirage \
  --rounds 1,4 \
  --out-root data/derived/liquid-vs-nrg-m2-mirage \
  --out-suffix compare-v5 \
  --jev-mode mock
```

That writes `r1-compare-v5/` and `r4-compare-v5/`. Add `6` to `--rounds` for R6 (`--rounds 1,4,6` or `--rounds 6,4`).

Effect logs (key and `typesafe-sdk` only in the environment):

```bash
pip install -e ".[jev]"
TYPESAFE_API_KEY=... python -m agentob.r1_compare \
  --derived data/derived/liquid-vs-nrg-m2-mirage \
  --rounds 1,4 \
  --out-root data/derived/liquid-vs-nrg-m2-mirage \
  --out-suffix compare-v5 \
  --jev-mode live
```

`--jev-mode auto` with no key still writes Rule and leaves `decisions_jev.jsonl` empty. The timeline then says dual POV is not reviewable.

## Export

```bash
python scripts/export_dual_pov_timeline.py \
  --compare-dir data/derived/liquid-vs-nrg-m2-mirage/r1-compare-v5

python scripts/export_dual_pov_timeline.py \
  --compare-dir data/derived/liquid-vs-nrg-m2-mirage/r4-compare-v5 \
  --format both
```

Default output is `<compare-dir>/dual_pov_timeline.md`. `--format both` also writes `dual_pov_timeline.csv` beside it. `-o` is a file or a directory.

Columns: tick, `t_sec`, clock (`MM:SS.mmm`, minutes may exceed 59), Rule POV, Rule action, Jev POV, Jev action, agree, event ids, event labels, reasons.

- **event ids** are filled only when the jsonl has `event_id` / `id` on the row, on `candidate_events`, or on `meta.generated_candidates` (including `extra`). Current decision logs usually have none. An empty cell means absent, not "no event".
- **events** are `type:player_id` labels from `candidate_events`. They are not ids.
- A **shot** is consecutive decisions with the same Rule POV, Rule action, Jev POV, and Jev action. Scrub shots. Open the tick table only inside a shot. The last shot ends at the last logged decision, not at round end.

## Manual replay

1. Export R1 (or R6) and R4.
2. Open the two markdown files side by side, shots on top.
3. Optional reference: an official broadcast VOD of the same match and round, on another screen. It shows where a human broadcast looked. It is not the correct answer for Rule or Jev, and it is not a reason to change thresholds.
4. For each shot, at `start_clock`, say what Rule's camera is showing and what Jev's camera is showing.
5. Only then read event ids, event labels, and reason codes. Use **Ticks** if the shot is long or the actions change inside a later export.
6. Mark the checklist. Keep notes under `data/derived/` (gitignored) if you want them local.

No video is encoded in v0. Seeking a local demo player to `t_sec` is optional and out of scope.

## Checklist

Judge the **picture first**, then the logs. A reason code does not overturn a bad picture, and it does not replace one.

| Check | Picture (first) | Logs (second) |
| --- | --- | --- |
| lead-in | Did the camera arrive before the action, so the setup is visible? | Did this arm switch in only after the beat was already over? |
| coverage | Are the people who matter in this camera? | Does the event label / reason name someone this POV is not showing? |
| early cut | Did this arm leave while the beat was still going? | One arm `SWITCH` while the other `KEEP`s the same person, or the POV changes before the event label ends. |
| empty wait | Is this camera sitting on nothing while the other arm is on an event? | One side has empty reasons and no event label; the other side already has an event. |

---

# 可审阅的双视角 v0

这是审阅路径，不是新指标，也不改策略。

Rule 和 Jev 已经有逐 tick 日志。`compare.md` 是分歧表。v0 要的是**同一回合、可以跟着看**的双视角：先扫镜头段，再在需要时下到逐 tick。不编码视频。先看画面，再看日志。

优先审 **一个高一致回合 + 一个高分歧回合**。本地 Liquid vs NRG Mirage 开发样本里，高一致是 **R1 或 R6**，高分歧是 **R4**。这些比例只是诊断，不是质量目标。不要为了它们去调 OB 阈值、`CLEAR_P0`、接触半径或 editorial 旋钮。见 [`eval-metrics-v0.md`](eval-metrics-v0.md)。

本表的 `agree` 只比最终镜头 `target_player_id`。KEEP / SWITCH 单独一列。`compare.md` 的「一致的最终动作」还要求动作相同。两套定义不要混用。

## 日志在本机

`data/derived/` 不进 git。v0 指向：

- `data/derived/liquid-vs-nrg-m2-mirage/r1-compare-v5/`
- `data/derived/liquid-vs-nrg-m2-mirage/r4-compare-v5/`

换另一个高一致回合时用 `r6-compare-v5`。目录不在磁盘上就先再生，再导出。导出只读两份 jsonl，不读 `compare.md`。

## 再生

`.dem` 和 parquet 不要提交。Liquid–NRG Mirage 从 Release 下到 `data/demos/`（[`../data/demos/MANIFEST.md`](../data/demos/MANIFEST.md)；命令汇总在 [`analysis-toolkit-v0.md`](analysis-toolkit-v0.md)）。还没有 `ticks.parquet` / `events.parquet` 时，先按 [`r1-compare.md`](r1-compare.md) 解析。

没有密钥、只跑通链条（mock 不是效果报告，不会复现实况笔记里的 R1/R4 一致率）：

```bash
python -m agentob.r1_compare \
  --derived data/derived/liquid-vs-nrg-m2-mirage \
  --rounds 1,4 \
  --out-root data/derived/liquid-vs-nrg-m2-mirage \
  --out-suffix compare-v5 \
  --jev-mode mock
```

写出 `r1-compare-v5/` 和 `r4-compare-v5/`。要 R6 就把 `6` 放进 `--rounds`（`--rounds 1,4,6` 或 `--rounds 6,4`）。

效果日志（密钥和 `typesafe-sdk` 只留在环境里）：

```bash
pip install -e ".[jev]"
TYPESAFE_API_KEY=... python -m agentob.r1_compare \
  --derived data/derived/liquid-vs-nrg-m2-mirage \
  --rounds 1,4 \
  --out-root data/derived/liquid-vs-nrg-m2-mirage \
  --out-suffix compare-v5 \
  --jev-mode live
```

没有密钥时 `--jev-mode auto` 仍会写 Rule，`decisions_jev.jsonl` 为空。时间线会标明双视角还不能审。

## 导出

```bash
python scripts/export_dual_pov_timeline.py \
  --compare-dir data/derived/liquid-vs-nrg-m2-mirage/r1-compare-v5

python scripts/export_dual_pov_timeline.py \
  --compare-dir data/derived/liquid-vs-nrg-m2-mirage/r4-compare-v5 \
  --format both
```

默认写到 `<compare-dir>/dual_pov_timeline.md`。`--format both` 同时写旁边的 `dual_pov_timeline.csv`。`-o` 可以是文件或目录。

列：tick、`t_sec`、时钟（`MM:SS.mmm`，分钟可以超过 59）、Rule POV、Rule 动作、Jev POV、Jev 动作、agree、event id、事件标签、理由。

- **event id** 只在 jsonl 真的带了 `event_id` / `id` 时填：行上、`candidate_events` 上，或 `meta.generated_candidates`（含 `extra`）。现在的决策日志通常没有。空单元格是「没有 id」，不是「没有事件」。
- **events** 是 `candidate_events` 的 `type:player_id` 标签，不是 id。
- **镜头段**是 Rule POV、Rule 动作、Jev POV、Jev 动作都不变的连续决策。先刷镜头段；某一段要细看再打开逐 tick。最后一段停在最后一条决策，不是回合结束。

## 人工回放

1. 导出 R1（或 R6）和 R4。
2. 两份 markdown 并排，先看镜头段。
3. 可选参照：同一场、同一回合的官方转播 VOD，放在另一块屏幕。它只说明转播把镜头放在哪，不是 Rule 或 Jev 的标准答案，也不能据此改阈值。
4. 每一段在 `start_clock` 先说出 Rule 的镜头在看什么、Jev 的镜头在看什么。
5. 然后再读 event id、事件标签和 reason code。段很长、或动作在段内变化时，用 **Ticks**。
6. 勾清单。笔记要留在本机就写在 `data/derived/` 下（gitignore），不要把 demo 提交进仓库。

v0 不产视频。若本机 demo 播放器能跳到 `t_sec`，那是可选步骤，不在这条路径里。

## 清单

**先看画面，再看日志。** 理由不能推翻一个已经看得出的坏画面，也不能代替画面。

| 项 | 先看画面 | 再看日志 |
| --- | --- | --- |
| 铺垫 lead-in | 动作发生前，镜头是否已经在场，能看见怎么形成的？ | 这一侧是不是等节拍已经结束才切进来？ |
| 覆盖 coverage | 这件事里该看见的人，是否在这只镜头里？ | 事件标签或理由点名的人，是不是当前 POV 没对着的人？ |
| 切早 early cut | 这一段还没讲完，镜头是否已经离开？ | 一边 `SWITCH`，另一边仍 `KEEP` 在同一个人；或 POV 在事件标签还在时就换了。 |
| 空等 empty wait | 这只镜头是否停在没发生的事上，而另一边已经有事件？ | 一边理由和事件标签都空，另一边已经有事件。 |
