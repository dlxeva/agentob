#!/usr/bin/env python3
"""Summarize Rule vs Jev per-round compare dirs into metrics + NOTES rollup."""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def _layer_counts(compare_md: str) -> dict[str, int]:
    counts = {k: 0 for k in ("state", "candidate", "value", "timing", "hold", "latency")}
    for name in counts:
        m = re.search(rf"\| {name} \| .*? \| (\d+) \|", compare_md)
        if m:
            counts[name] = int(m.group(1))
    return counts


def _agree(compare_md: str) -> tuple[int, int]:
    m = re.search(r"一致的最终动作: (\d+) / (\d+)", compare_md)
    if not m:
        return 0, 0
    return int(m.group(1)), int(m.group(2))


def summarize_dir(
    out_dir: Path, *, freeze: int | None, end: int | None, plant: int | None
) -> dict[str, Any]:
    compare = (
        (out_dir / "compare.md").read_text(encoding="utf-8")
        if (out_dir / "compare.md").is_file()
        else ""
    )
    rule = _load_jsonl(out_dir / "decisions_rule.jsonl")
    jev = _load_jsonl(out_dir / "decisions_jev.jsonl")
    agree_n, agree_d = _agree(compare)
    layers = _layer_counts(compare)
    plant_tick = plant

    pre = [r for r in rule if plant_tick is None or int(r["tick"]) < plant_tick]
    post = [r for r in rule if plant_tick is not None and int(r["tick"]) >= plant_tick]

    def default_keep_rate(rows: list[dict[str, Any]]) -> dict[str, int]:
        if not rows:
            return {"n": 0, "d": 0}
        n = sum(1 for r in rows if "DEFAULT_KEEP" in (r.get("reason_codes") or []))
        return {"n": n, "d": len(rows)}

    dk_pre = default_keep_rate(pre)
    dk_all = default_keep_rate(rule)

    clutch_keep = 0
    clutch_total = 0
    clutch_pov: str | None = None
    clutch_codes = {"CLUTCH", "FEW_SIDE_PRIORITY", "GLOBAL_CLUTCH"}
    for r in post:
        codes = set(r.get("reason_codes") or [])
        if codes & clutch_codes:
            clutch_total += 1
            if clutch_pov is None:
                clutch_pov = r.get("target_player_id")
            if r.get("target_player_id") == clutch_pov:
                clutch_keep += 1
        elif clutch_pov is not None and r.get("target_player_id") == clutch_pov:
            clutch_total += 1
            clutch_keep += 1

    if clutch_total == 0 and post:
        c = Counter(r.get("target_player_id") for r in post)
        if c:
            top, n = c.most_common(1)[0]
            clutch_pov = top
            clutch_keep, clutch_total = n, len(post)

    jev_m = re.search(r"- jev: \*\*(.*?)\*\*", compare)
    return {
        "dir": str(out_dir),
        "agree": agree_n,
        "compared": agree_d,
        "agree_rate": (agree_n / agree_d) if agree_d else None,
        "layers": layers,
        "rule_rows": len(rule),
        "jev_rows": len(jev),
        "freeze": freeze,
        "end": end,
        "plant_tick": plant_tick,
        "default_keep_preplant": dk_pre,
        "default_keep_all": dk_all,
        "postplant_clutch": {
            "pov": clutch_pov,
            "keep": clutch_keep,
            "total": clutch_total,
        },
        "jev_status": jev_m.group(1) if jev_m else "?",
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--derived", type=Path, required=True)
    ap.add_argument("--rounds", default="1-6")
    ap.add_argument("--suffix", default="compare-v2")
    ap.add_argument("--bounds-json", type=Path, default=None)
    ap.add_argument("-o", "--notes", type=Path, required=True)
    args = ap.parse_args()

    rounds: list[int] = []
    for part in args.rounds.split(","):
        if "-" in part:
            lo, hi = part.split("-", 1)
            rounds.extend(range(int(lo), int(hi) + 1))
        else:
            rounds.append(int(part))

    bounds: dict[str, Any] = {}
    if args.bounds_json and args.bounds_json.is_file():
        bounds = json.loads(args.bounds_json.read_text(encoding="utf-8"))

    default_plants = {1: 4822, 6: 36744}
    rows = []
    for r in rounds:
        out_dir = args.derived / f"r{r}-{args.suffix}"
        b = bounds.get(str(r)) or bounds.get(r) or {}
        plant = b.get("plant") if isinstance(b, dict) else None
        if plant is None:
            plant = default_plants.get(r)
        if not out_dir.is_dir():
            rows.append({"round": r, "missing": True, "dir": str(out_dir)})
            continue
        s = summarize_dir(
            out_dir,
            freeze=b.get("freeze") if isinstance(b, dict) else None,
            end=b.get("end") if isinstance(b, dict) else None,
            plant=plant,
        )
        s["round"] = r
        s["missing"] = False
        rows.append(s)

    lines = [
        "# Liquid vs NRG Mirage M2 — R1–R6 Rule vs Jev 对照汇总",
        "",
        "本地实况对照（`--jev-mode live`），输出目录 `r{N}-compare-v2/`。未 push / 未开 PR。",
        "",
        "## 回合边界",
        "",
        "| 回合 | freeze | end | plant | 决策 tick |",
        "| ---: | ---: | ---: | ---: | ---: |",
    ]
    for s in rows:
        if s.get("missing"):
            lines.append(f"| R{s['round']} | — | — | — | missing `{s['dir']}` |")
            continue
        lines.append(
            f"| R{s['round']} | {s.get('freeze') or '—'} | {s.get('end') or '—'} | "
            f"{s.get('plant_tick') or '—'} | {s.get('rule_rows', 0)} |"
        )

    lines.extend(
        [
            "",
            "## 指标表",
            "",
            "| 回合 | 一致率 | state | candidate | value | hold | timing | latency | "
            "pre-plant DEFAULT_KEEP | post-plant clutch POV |",
            "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
        ]
    )
    themes = {"candidate": 0, "value": 0, "hold": 0, "default_keep": 0}
    for s in rows:
        if s.get("missing"):
            lines.append(f"| R{s['round']} | — | — | — | — | — | — | — | — | missing |")
            continue
        ly = s["layers"]
        rate = s["agree_rate"]
        rate_s = f"{s['agree']}/{s['compared']} ({rate:.0%})" if rate is not None else "—"
        dk = s["default_keep_preplant"]
        dk_s = f"{dk['n']}/{dk['d']}" if dk["d"] else "n/a"
        cp = s["postplant_clutch"]
        if s.get("plant_tick"):
            cp_s = (
                f"{cp['pov']} {cp['keep']}/{cp['total']}"
                if cp["total"]
                else "no clutch signal"
            )
        else:
            cp_s = "no plant"
        lines.append(
            f"| R{s['round']} | {rate_s} | {ly['state']} | {ly['candidate']} | {ly['value']} | "
            f"{ly['hold']} | {ly['timing']} | {ly['latency']} | {dk_s} | {cp_s} |"
        )
        themes["candidate"] += ly["candidate"]
        themes["value"] += ly["value"]
        themes["hold"] += ly["hold"]
        if dk["d"] and dk["n"] / dk["d"] >= 0.5:
            themes["default_keep"] += 1

    lines.extend(
        [
            "",
            "## 失败模式 / 主题（跨回合）",
            "",
            f"1. **candidate 分歧**合计 {themes['candidate']}：两边守卫前建议的人不同且未汇合"
            "（开局 Early T / 接触 POV 选边、Jev Choice 与 Rule 事件 POV 不一致）。",
            f"2. **value 分歧**合计 {themes['value']}：建议同一人后在 Score/Noul 门槛或软守卫上分叉"
            "（一边 SWITCH 一边 KEEP）。",
            f"3. **hold + DEFAULT_KEEP 空窗**：hold 合计 {themes['hold']}；"
            f"pre-plant DEFAULT_KEEP≥50% 的回合数={themes['default_keep']} "
            f"（另见指标表中 R4/R5 的 DEFAULT_KEEP 计数）。",
            "",
            "## 逐回合笔记路径",
            "",
        ]
    )
    for s in rows:
        if s.get("missing"):
            lines.append(f"- R{s['round']}: missing `{s['dir']}`")
        else:
            lines.append(
                f"- R{s['round']}: `{s['dir']}/compare.md` · jev=`{s.get('jev_status')}`"
            )

    lines.extend(
        [
            "",
            "## 数据缺口",
            "",
            "本 map 的 `ticks.parquet` / `events.parquet` 覆盖全图 23 回合；R1–R6 边界均可从 "
            "`round_freeze_end` / `round_end` 提取。R2–R5 无 `bomb_planted`（无下包后 clutch 窗口）。",
            "",
            "## 复现",
            "",
            "```bash",
            "source /tmp/typesafe_env.sh",
            "python -m agentob.r1_compare \\",
            "  --derived data/derived/liquid-vs-nrg-m2-mirage \\",
            "  --rounds 1-6 --out-root data/derived/liquid-vs-nrg-m2-mirage \\",
            "  --out-suffix compare-v2 --jev-mode live",
            "```",
            "",
        ]
    )
    args.notes.parent.mkdir(parents=True, exist_ok=True)
    args.notes.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {args.notes}")
    metrics_path = args.notes.with_name("metrics.json")
    metrics_path.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(f"Wrote {metrics_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
