"""四组独立时序对照：baseline / P0 硬化 / closing_speed / 组合。

**每组独立运行完整导播时序**——各自的 ``current_pov``、停留历史、交战锁，
每 tick 从同一个只读 ``world`` 快照独立 ``decide``。这不是"在旧决策上替换动作"
（那种做法只能作诊断，见 ``docs/tree-b-jitter-findings-v0.md``）。

用法::

    python tools/tree-b-attribution/ab_runner.py \
      --derived data/derived/liquid-vs-nrg-m2-mirage \
      --out data/derived/liquid-vs-nrg-m2-mirage/ab-run \
      --match-id liquid-vs-nrg --every-n-ticks 16

每组写 ``decisions_<arm>.jsonl``。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from agentob.candidates import candidate_log_rows
from agentob.engines.rule_baseline import RuleBaselineConfig, RuleBaselineEngine
from agentob.r1_compare import _ArmMemory, _advance, _arm_state, r1_decision_ticks
from agentob.state_builder import StateBuilder
from agentob.tree_a import build_tree_a

# 软 P0（按 clear_p0 来源切；硬事件 global_clutch/defuse/plant 不在此列）
SOFT_P0 = frozenset({"local_anchor", "execute_handoff", "approaching_contact",
                     "early_round", "initiative"})
MIN_DWELL = 192
PING_PONG = 128

# arm -> (是否硬化软 P0, eta_mode)
ARMS: dict[str, tuple[bool, str | None]] = {
    "baseline": (False, None),
    "p0_hardened": (True, None),
    "closing_speed": (False, "closing_speed"),
    "p0_cs": (True, "closing_speed"),
}


def run_arm(harden: bool, eta_mode: str | None, ticks: list[int],
            builder: StateBuilder, match_id: str,
            candidate_k: int | None = None,
            dedup_mode: str | None = None,
            contact_rank: float | None = None) -> list[dict]:
    engine = RuleBaselineEngine(RuleBaselineConfig(
        min_dwell_ticks=MIN_DWELL,
        ping_pong_window_ticks=PING_PONG,
        p0_hardened_units=SOFT_P0 if harden else frozenset(),
    ))
    engine.reset()
    mem = _ArmMemory()
    out: list[dict] = []
    for tick in ticks:
        world = builder.at(tick)
        if eta_mode is not None:
            world.meta["eta_mode"] = eta_mode
        if candidate_k is not None:
            # 候选集容量：Top-K 接触候选集（默认 3，见 candidates.DEFAULT_CANDIDATE_K）
            world.meta["candidate_set_k"] = candidate_k
        if dedup_mode is not None:
            # 候选去重模式：strict（默认）/ allow_shared / none
            world.meta["candidate_dedup_mode"] = dedup_mode
        if contact_rank is not None:
            # 选择层：把 approaching_contact 的 ladder rank 提上来（默认 5）
            world.meta["contact_rank_override"] = contact_rank
        tree_a = build_tree_a(world, match_id=match_id, tick_rate=builder.tick_rate)
        state = _arm_state(world, tree_a, mem)
        decision = engine.decide(state)
        _advance(mem, decision)
        out.append({
            "tick": decision.tick,
            "t_sec": decision.t_sec,
            "action": decision.action,
            "target_player_id": decision.target_player_id,
            "reason_codes": list(decision.reason_codes),
            "winning_unit": ((decision.meta or {}).get("editorial") or {}).get("winning_unit"),
            "blocked_by": ((decision.meta or {}).get("final_action") or {}).get("blocked_by") or [],
            "desired_target": ((decision.meta or {}).get("final_action") or {}).get("desired_target"),
            # 归因需要 Tree A 候选集（哪一对进了候选）。`candidate_log_rows` 会带上
            # `pov_options` —— 那才是引擎**真正允许切**的 POV 集合。缺了它，评测
            # 只能用 `participants` 近似，上限只能是近似值
            # （见 docs/menu-recall-attribution-v0.md §7）。
            "candidates": candidate_log_rows(
                ((decision.meta or {}).get("editorial") or {}).get("candidate_event_set")),
            # ⚠️ `candidates` 只是 **Top-K 接触集**，是引擎可达集合的**子集**。
            # 引擎真正能从**所有类型**的候选里挑（`select_primary_event` 的池是
            # `generated`，不只 contact），所以只用 `candidates` 评"菜单漏没漏人"，
            # 会把引擎自己够得着的人算成"漏了"。另存全量以便把这两件事分开。
            "all_candidates": candidate_log_rows(
                (decision.meta or {}).get("generated_candidates")),
        })
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--derived", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--match-id", default="match")
    ap.add_argument("--every-n-ticks", type=int, default=16)
    ap.add_argument("--contact-rank", type=float, default=None,
                    help="覆盖 approaching_contact 的 ladder rank（默认 5，比 local_anchor 的 3 低）")
    ap.add_argument("--dedup-mode", default=None,
                    choices=["strict", "allow_shared", "none"],
                    help="候选去重模式（默认不设置 = 原行为 strict）")
    ap.add_argument("--candidate-k", type=int, default=None,
                    help="覆盖 Top-K 接触候选集容量（默认 3）")
    ap.add_argument("--arms", default="baseline,p0_hardened,closing_speed,p0_cs",
                    help="只跑指定 arm（逗号分隔）")
    ap.add_argument("--ticks-list", type=Path, default=None,
                    help="可选：json 文件，[tick,...]（复现旧实验时固定决策时点）")
    args = ap.parse_args()

    builder = StateBuilder.from_parquet(
        args.derived / "ticks.parquet", args.derived / "events.parquet")
    if args.ticks_list is not None:
        ticks = json.loads(args.ticks_list.read_text())
    else:
        # 整场：逐回合取决策时点后合并（r1_decision_ticks 是单回合的）
        import polars as pl
        ev = pl.read_parquet(args.derived / "events.parquet")
        n_rounds = ev.filter(pl.col("event_name") == "round_end").height
        ticks = []
        for r in range(1, n_rounds + 1):
            ticks.extend(r1_decision_ticks(builder, every_n_ticks=args.every_n_ticks,
                                           round_number=r))
        ticks = sorted(set(ticks))
    print(f"决策时点 {len(ticks)} 个（stride {args.every_n_ticks}）")

    args.out.mkdir(parents=True, exist_ok=True)
    summary = {}
    run_arms = {a: ARMS[a] for a in args.arms.split(",") if a in ARMS}
    for arm, (harden, eta) in run_arms.items():
        rows = run_arm(harden, eta, ticks, builder, args.match_id, args.candidate_k, args.dedup_mode, args.contact_rank)
        p = args.out / f"decisions_{arm}.jsonl"
        with p.open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        switches = sum(1 for i in range(1, len(rows)) if rows[i]["target_player_id"] != rows[i - 1]["target_player_id"])
        summary[arm] = {"n": len(rows), "switches": switches}
        print(f"  {arm:<15} {len(rows)} 决策, 切换 {switches}")
    (args.out / "arms_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
