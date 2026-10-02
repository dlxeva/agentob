#!/usr/bin/env python
"""清点 .dem 里**真正可用**的字段：存在性 + 非空率 + 取值分布 + 认知层归类。

背景：`DemoParser.list_updated_fields()` 返回 973 个"游戏网络架构里存在"的字段名，
但**不等于这份 demo 里真有**——而且未命中的字段会被静默丢弃（返回的列里就没有），
不报错。本项目此前一直只用一手工程直觉挑出的 14 个字段。

本工具回答：*到底有哪些字段是真的能用的，它们各自属于认知世界的哪一层。*

两个必须分开的概念（实测教训）：
  1. **列存在** ≠ **有数据**：`m_arrForceSubtickMoveWhen` / `m_vLookTargetPosition`
     实测列在、值全是 0，等于没信息。
  2. **裸名 vs 限定路径**：`m_angEyeAngles` 失败，`CCSPlayerPawn.m_angEyeAngles` 成功。
     友好名（`X` / `buttons` / `health`）也能用。三者混称。

用法：
  python scan_fields.py <demo.dem> -o <out.json> [--step 128]
  python scan_fields.py <demo.dem> -o <out.json> --step 256 --max-fields 200
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

# ---------------------------------------------------------------- 认知层分类
# 按"服务理解这个世界"的用途分层，而不是按实体/类名分。
LAYERS: list[tuple[str, str]] = [
    ("感知·可见性",   r"Spotted|LookTarget|LookAt|DeathEye|bFlashing|FlashMax|FlashDuration|flash_duration"),
    ("执行·枪法移动", r"totalHitsOnServer|AccuracyPenalty|ShotsFired|shots_fired|Recoil|VelocityModifier|"
                     r"NextAttack|Clip|ReserveAmmo|InReload|Silencer|zoomLevel|IronSight|Burst|"
                     r"LastLanded|FallVelocity|Stamina|DuckTime|JumpTime|LastJump|OldJumpPressed|"
                     r"ForceSubtickMove|WaitForNoAttack|NextSpray|WeaponMode|PostponeFireReady|"
                     r"nextPrevOwnerUseTime|WeaponActionPlayback|WeaponGameplayAnimState"),
    ("输入·按键",     r"buttons|Button|duck_amount|ducking|move_type|is_walking|is_scoped|"
                     r"DesiresDuck|DuckOverride|Ducked|BJumpApex|WasSurfing|Grounded|GroundEntity|"
                     r"m_fFlags|BlockingUseAction|is_defusing|is_grabbing_hostage"),
    ("经济·装备",     r"Money|Cash|Account|EquipmentValue|BuyServices|PrevArmor|PrevHelmet|"
                     r"RetakesOffering|HasHelmet|has_defuser|PawnArmor|KillReward|"
                     r"LiveTime|MoneySaved|EnemiesFlashed|UtilityDamage|Objective"),
    ("世界·回合",     r"GameRules|CCSTeam|RoundStats|ActionTracking|PawnLifetime|PlayerDominat|"
                     r"recentKillQueue|FirstKill|KillCount|MVP|Score|TeamNum|Surrender|ClanTeamname|"
                     r"TeamMatchStat|FirstHalf|SecondHalf|Overtime|NumMapVictories"),
    ("身份·玩家",     r"steamID|AccountID|iszPlayerName|m_name|Persona|Commend|Competitive|rank$|"
                     r"XP|MusicKit|Disconnection|connected|CoachingTeam|TeammateColor|PlayerState"),
    ("渲染·装饰",     r"Render|Glow|clrRender|colorPrimary|colorSecondary|ColorScale|Fade|Fog|"
                     r"SkyBox|skybox|Blend|blendto|Mesh|cell|BodyGroup|Cloth|Material|Model|"
                     r"Sequence|Pose|Anim|Gravity|Elasticity|Capsule|Shadow|Tonemap|ColorCorrection|"
                     r"PostProcessing|ViewPunch|HDR|detailLayer|Interacts|SolidType|CollisionGroup|"
                     r"Surround|ObjectCulling|EntityLevel|EntityQuality|BloodType|RenderFX|RenderMode|"
                     r"HierarchyId|OwnerId|EntityId|nextThink|NextThink|FadeScale|FadeMin|FadeMax|"
                     r"Scale|scattering|density|triggerBloat|InterpolationFrame|ClothCreation"),
    ("物理·位置",     r"^(X|Y|Z|x|y|z)$|vec[XYZ]|angEyeAngles|pitch|yaw|velocity|health|armor_value|"
                     r"lifeState|KilledByHeadshot|HitBodyPart|Ragdoll|DeathTime|TimeOfLastInjury|"
                     r"HitHeading|MaxHealth|is_alive|inventory|active_weapon_name|weapon"),
]


def classify(field: str) -> str:
    for name, pat in LAYERS:
        if re.search(pat, field, re.I):
            return name
    return "其它·未分类"


# ---------------------------------------------------------------- 字段存在性
def batch_present(p, candidates: list[str], ticks: list[int]) -> list[str]:
    """一次调用批量试探；parser 会静默丢掉查不到的名字，回来的列就是存在的。"""
    try:
        d = p.parse_ticks(list(candidates), ticks=ticks)
    except Exception as e:  # 名字非法可能导致整批失败，退化为分批
        out: list[str] = []
        for i in range(0, len(candidates), 200):
            chunk = candidates[i:i + 200]
            try:
                dd = p.parse_ticks(chunk, ticks=ticks)
                out += [c for c in dd.columns if c not in ("tick", "steamid", "name")]
            except Exception:
                pass
        sys.stderr.write(f"  ! 批量失败，退化分批: {type(e).__name__}\n")
        return out
    return [c for c in d.columns if c not in ("tick", "steamid", "name")]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("demo", type=Path)
    ap.add_argument("-o", "--out", type=Path, required=True)
    ap.add_argument("--step", type=int, default=128, help="采样步长（tick）")
    ap.add_argument("--max-fields", type=int, default=0, help="只统计前 N 个字段（调试用）")
    args = ap.parse_args()

    from demoparser2 import DemoParser

    p = DemoParser(str(args.demo))
    raw = list(p.list_updated_fields())
    print(f"网络架构字段: {len(raw)}")

    total_ticks = None
    try:
        h = p.parse_header()
        row = h.iloc[0] if hasattr(h, "iloc") else h
        total_ticks = int(row.get("last_tick") or row.get("playback_ticks") or 0) or None
    except Exception:
        pass
    if not total_ticks:
        total_ticks = 150_000

    probe_ticks = list(range(0, min(total_ticks, 60_000), max(args.step, 64)))
    present = batch_present(p, raw, probe_ticks)
    print(f"真实存在: {len(present)}")
    if args.max_fields:
        present = present[: args.max_fields]

    sample_ticks = list(range(0, total_ticks, args.step))
    print(f"全 demo 采样: {len(sample_ticks)} 个 tick（step={args.step}）")
    df = p.parse_ticks(present, ticks=sample_ticks)
    print(f"解析 {len(df)} 行 × {len(df.columns)} 列")

    meta_cols = {"tick", "steamid", "name"}
    stats = []
    for f in present:
        if f not in df.columns:
            stats.append({"field": f, "layer": classify(f), "present": False})
            continue
        s = df[f]
        n = len(s)
        nn = int(s.notna().sum())
        row = {"field": f, "layer": classify(f), "present": True,
               "nonnull": nn, "n": n, "nonnull_rate": round(nn / n, 4) if n else 0.0}
        vals = s.dropna()
        try:
            uniq = vals.nunique()
            row["n_unique"] = int(uniq)
        except TypeError:  # 数组型（如 m_bSpottedByMask）
            row["n_unique"] = None
            uniq = None
        samples, seen = [], set()
        for v in vals.head(400):
            try:
                key = repr(v)[:60]
            except Exception:
                key = "?"
            if key not in seen:
                seen.add(key); samples.append(key)
            if len(samples) >= 4:
                break
        row["samples"] = samples
        # 二值/低基数字段特别有用（布尔状态位）
        if uniq is not None and uniq <= 12:
            try:
                row["value_counts"] = {str(k)[:40]: int(c) for k, c in
                                       Counter(vals.tolist()).most_common(12)}
            except TypeError:
                pass
        # 常量字段 = 有列无信息
        if uniq == 1:
            row["constant"] = True
        stats.append(row)

    by_layer: dict[str, list[str]] = {}
    for r in stats:
        by_layer.setdefault(r["layer"], []).append(r["field"])

    out = {
        "demo": args.demo.name,
        "raw_field_count": len(raw),
        "present_count": len(present),
        "sampled_ticks": len(sample_ticks),
        "rows": len(df),
        "step": args.step,
        "layer_summary": {k: len(v) for k, v in sorted(by_layer.items(), key=lambda kv: -len(kv[1]))},
        "fields": stats,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    print("\n=== 按认知层 ===")
    for k, v in out["layer_summary"].items():
        usable = sum(1 for r in stats if r["layer"] == k and r.get("nonnull_rate", 0) > 0
                     and not r.get("constant"))
        print(f"  {k:<14} {v:>4} 个字段，其中有值的 {usable}")
    const = [r["field"] for r in stats if r.get("constant")]
    print(f"\n=== 有列但值恒定的（等于没信息）: {len(const)} 个 ===")
    for c in const[:20]:
        print("   ", c)
    print(f"\n写出: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
