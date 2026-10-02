#!/usr/bin/env python
"""把 scan_fields.py 的 JSON 变成可读的字段清查报告（markdown）。

用法：
  python make_report.py <scan.json> [-o docs/demo-field-inventory-v0.md]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

LAYER_ORDER = ["感知·可见性", "执行·枪法移动", "输入·按键", "经济·装备",
               "世界·回合", "物理·位置", "身份·玩家", "其它·未分类", "渲染·装饰"]

LAYER_NOTE = {
    "感知·可见性": "**对项目最关键的一层**：引擎自己算的可见性，可替代几何代理 `los_proxy`。",
    "执行·枪法移动": "射击/移动质量。本项目**从未使用**这一层。",
    "输入·按键": "玩家输入层（按键掩码、蹲跳、地面）。`buttons` 是瞬时按住状态，不是事件。",
    "经济·装备": "经济原始数值，比本项目自建的 pistol/full/force/eco 分类更准。",
    "世界·回合": "回合级世界状态（存活人数、连败、下包、比分、超时）。",
    "物理·位置": "位置/朝向/血量/武器 + 死亡瞬间几何。",
    "身份·玩家": "steamid / 名字 / 段位 / 音乐盒等身份与账号信息。",
    "其它·未分类": "未归入上述层的字段，需人工判读。",
    "渲染·装饰": "纯客户端渲染/动画/装饰。**与因果判断无关**，是清单里最大的噪音来源。",
}


def fmt_field(r: dict) -> str:
    name = r["field"]
    short = name.split(".")[-1]
    rate = r.get("nonnull_rate", 0) * 100
    nu = r.get("n_unique")
    sam = " / ".join(str(x)[:34] for x in (r.get("samples") or [])[:3])
    return f"| `{short}` | {name} | {rate:.0f}% | {nu if nu is not None else '数组'} | {sam} |"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("scan", type=Path)
    ap.add_argument("-o", "--out", type=Path, default=None)
    args = ap.parse_args()

    d = json.loads(args.scan.read_text(encoding="utf-8"))
    fields = d["fields"]
    by_layer: dict[str, list[dict]] = {}
    for r in fields:
        by_layer.setdefault(r["layer"], []).append(r)

    lines: list[str] = []
    A = lines.append
    A("# .dem 字段清查 v0 —— 到底哪些数据能服务「理解这场比赛的世界」\n")
    A(f"样本：`{d['demo']}` · 采样 {d['sampled_ticks']} tick × 10 人 = {d['rows']} 行 · step={d['step']}\n")
    A("> 复跑：`python tools/field-inventory/scan_fields.py <demo.dem> -o <out.json> --step 128`，\n"
      "> 再 `python tools/field-inventory/make_report.py <out.json> -o docs/demo-field-inventory-v0.md`\n")

    A("## 0. 总账\n")
    A("| | |")
    A("|---|---|")
    A(f"| 游戏网络架构里的字段（`list_updated_fields()`） | **{d['raw_field_count']}** |")
    A(f"| **真实存在于本 demo** | **{d['present_count']}** |")
    const = [r for r in fields if r.get("constant")]
    A(f"| 其中「有列但值恒定」= 无信息 | **{len(const)}** |")
    A(f"| **真正带信息** | **{d['present_count'] - len(const)}** |")
    A("")
    A("### 两个必须分开的概念（实测教训）\n")
    A("1. **列存在 ≠ 有数据。** 近一半字段的列虽然在，但整场取值恒定，等于没有信息。")
    A("2. **裸名 vs 限定路径 vs 友好名，三种写法都能用，但不能混。**")
    A("   - `m_angEyeAngles` ❌ / `CCSPlayerPawn.m_angEyeAngles` ✅ / `yaw` ✅")
    A("   - **未命中的字段会被静默丢弃**，返回的 DataFrame 里直接没有那一列，**不报错**。")
    A("")

    A("## 1. 分层总览\n")
    A("| 认知层 | 字段数 | 有值 | 说明 |")
    A("|---|---|---|---|")
    for layer in LAYER_ORDER:
        rs = by_layer.get(layer)
        if not rs:
            continue
        ok = sum(1 for r in rs if r.get("nonnull_rate", 0) > 0 and not r.get("constant"))
        A(f"| **{layer}** | {len(rs)} | {ok} | {LAYER_NOTE.get(layer, '')} |")
    A("")

    for layer in LAYER_ORDER:
        rs = [r for r in by_layer.get(layer, [])
              if r.get("nonnull_rate", 0) > 0 and not r.get("constant")]
        if not rs:
            continue
        A(f"## {layer}\n")
        if LAYER_NOTE.get(layer):
            A(LAYER_NOTE[layer] + "\n")
        rs.sort(key=lambda r: -r.get("nonnull_rate", 0))
        A("| 字段（短名） | 完整路径 | 非空 | 唯一值 | 样本 |")
        A("|---|---|---|---|---|")
        for r in rs:
            A(fmt_field(r))
        A("")

    if const:
        A("## 附：有列但值恒定（等于没信息）\n")
        A(f"共 **{len(const)}** 个。仅列前 30 个示例（多数集中在 `Weapon.CBodyComponentBaseAnimGraph.*` / "
          "`CCSPlayerPawn.CBodyComponentBaseAnimGraph.*` 这类渲染/动画管线字段）。\n")
        A("```")
        for r in const[:30]:
            A(r["field"])
        A("```")
        A("")

    A("---\n")
    A("## 怎样解读这份清单\n")
    A("- **要看因果**（导播/决策）：只用「感知」「输入」「世界」层，且必须确认 ≤T 可见。")
    A("- **要看观感/表现**：加「执行」「物理」层。")
    A("- **「渲染·装饰」整层与判断无关**，是清单里最大的噪音（204 个字段里只有 65 个有值，"
      "且多为实体渲染参数）。")
    A("- **「其它·未分类」需要人工判读**——工具只按名字关键字分层，不代表语义已确认。")

    text = "\n".join(lines) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"写出 {args.out}（{len(text)} 字符）")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
