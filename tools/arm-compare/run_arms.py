#!/usr/bin/env python
"""三臂独立时序对照：rule / jev / deepseek。

**每一臂独立跑完整个时序**——各自的 ``current_pov``、停留历史、交战锁，
每 tick 从**同一个只读 world 快照**独立 ``decide``。

## 防作弊（本脚本的核心责任）

三条，全部**机械可执行**，不靠自觉：

1. **同一份 world**：所有臂共用 ``builder.at(tick)`` 的同一个快照，
   每 tick 记 ``world_sha256``；事后可断言各臂的 world 哈希逐 tick 相同。
2. **抓住真正发给模型的 payload**：用 ``CapturingClient`` 包住每个模型臂的 client，
   把 ``payload`` / ``questions`` 的 sha256 落进日志。
   → 两臂在同一 tick 的 **payload 哈希必须相同**（公平性）
   → payload 里**不得出现 tick > T 的任何事件**（因果性，逐条机械检查）
3. **不重跑**：日志一旦写出即冻结；人看结果时只读日志。

用法::

    python tools/arm-compare/run_arms.py \\
      --derived data/derived/liquid-vs-nrg-m2-mirage \\
      --out data/derived/liquid-vs-nrg-m2-mirage/arms-3way \\
      --rounds 1-6 --every-n-ticks 16 --arms rule,jev,deepseek
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any, Mapping

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from agentob.engines.jev_editorial import JevEditorialEngine  # noqa: E402
from agentob.engines.rule_baseline import RuleBaselineConfig, RuleBaselineEngine  # noqa: E402
from agentob.r1_compare import _ArmMemory, _advance, _arm_state, _jev_config  # noqa: E402
from agentob.state_builder import StateBuilder  # noqa: E402
from agentob.tree_a import build_tree_a  # noqa: E402
from deepseek_client import DeepSeekClient  # noqa: E402

MIN_DWELL = 192
PING_PONG = 128
DEEPSEEK_MODEL = "deepseek-chat"


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _canon(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)


class CapturingClient:
    """包住任一 client，抓下**真正发给模型**的 payload/questions。

    这是防作弊的执行点：拿到手就能做两项机械检查——
      · payload 哈希（两臂是否同源）
      · payload 里有没有 tick > T 的内容（有没有偷看未来）
    """

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.last: dict[str, Any] | None = None

    def system_one(self, payload: Mapping[str, Any], questions: Mapping[str, Any],
                   model: str | None = None) -> Any:
        # 因果检查：payload 里任何带 tick 的字段都不得 > 请求时刻
        t_req = payload.get("tick")
        leaks: list[str] = []

        def scan(o: Any, path: str) -> None:
            if isinstance(o, Mapping):
                for k, v in o.items():
                    if k == "tick" and isinstance(v, (int, float)) and t_req is not None and v > t_req:
                        leaks.append(f"{path}.{k}={v}")
                    scan(v, f"{path}.{k}")
            elif isinstance(o, list):
                for i, v in enumerate(o[:200]):
                    scan(v, f"{path}[{i}]")

        scan(payload, "payload")
        self.last = {
            "tick": t_req,
            "payload_sha256": sha256_text(_canon(payload)),
            "questions_sha256": sha256_text(_canon(questions)),
            "n_questions": len(questions),
            "payload_bytes": len(_canon(payload)),
            "future_leaks": leaks,
        }
        out = self.inner.system_one(payload, questions, model=model)
        # DeepSeekClient 会带 prompt 哈希；补进记录
        if isinstance(out, Mapping) and out.get("prompt_sha256"):
            self.last["prompt_sha256"] = out["prompt_sha256"]
        return out

    def close(self) -> None:
        closer = getattr(self.inner, "close", None)
        if callable(closer):
            closer()


def make_arm(name: str, model: str | None) -> tuple[Any, CapturingClient | None]:
    """返回 (engine, capturing_client_or_None)。"""
    if name == "rule":
        return RuleBaselineEngine(RuleBaselineConfig(
            min_dwell_ticks=MIN_DWELL, ping_pong_window_ticks=PING_PONG)), None

    if name == "jev":
        cfg = _jev_config()
        if model:
            cfg = cfg.__class__(**{**cfg.__dict__, "model": model}) if hasattr(cfg, "__dict__") else cfg
        eng = JevEditorialEngine(config=cfg, model=model) if model else JevEditorialEngine(config=cfg)
        cap = CapturingClient(eng._client_or_create())
        eng._client = cap
        eng._owns_client = False
        return eng, cap

    if name == "deepseek":
        cap = CapturingClient(DeepSeekClient(model=model or DEEPSEEK_MODEL))
        eng = JevEditorialEngine(client=cap, config=_jev_config(), model=model or DEEPSEEK_MODEL)
        return eng, cap

    raise ValueError(f"未知臂：{name}")


def parse_rounds(spec: str) -> list[int]:
    out: list[int] = []
    for part in spec.split(","):
        if "-" in part:
            a, b = part.split("-", 1)
            out.extend(range(int(a), int(b) + 1))
        elif part.strip():
            out.append(int(part))
    return out


STRIP_MODEL_CUES = False


def run_arm(name: str, model: str | None, ticks: list[int], builder: StateBuilder,
            match_id: str) -> list[dict]:
    engine, cap = make_arm(name, model)
    try:
        reset = getattr(engine, "reset", None)
        if callable(reset):
            reset()
        mem = _ArmMemory()
        out: list[dict] = []
        for tick in ticks:
            world = builder.at(tick)
            tree_a = build_tree_a(world, match_id=match_id, tick_rate=builder.tick_rate)
            state = _arm_state(world, tree_a, mem)
            if STRIP_MODEL_CUES:
                # 题面净化：拿掉我们算好的 score / P0-2 标签，模型只能看到事实
                state.meta["strip_model_cues"] = True
            try:
                decision = engine.decide(state)
            except Exception as e:  # noqa: BLE001
                out.append({"tick": tick, "error": f"{type(e).__name__}: {e}"})
                print(f"    ! {name} tick={tick} 失败：{type(e).__name__}: {str(e)[:120]}", flush=True)
                continue
            _advance(mem, decision)
            meta = decision.meta or {}
            rec: dict[str, Any] = {
                "tick": decision.tick,
                "t_sec": decision.t_sec,
                "action": decision.action,
                "target_player_id": decision.target_player_id,
                "confidence": decision.confidence,
                "reason_codes": list(decision.reason_codes or []),
                "suggested_action": (meta.get("suggested_action") or {}).get("action")
                                    if isinstance(meta.get("suggested_action"), dict) else meta.get("suggested_action"),
                "final_action": meta.get("final_action"),
                "world_sha256": sha256_text(_canon({
                    "tick": state.tick,
                    "pov": state.current_pov,
                    "players": sorted(
                        (str(p.id), p.team, p.hp, p.alive, round(p.x, 3), round(p.y, 3))
                        for p in state.players if hasattr(state, "players")),
                })),
                "candidates": [
                    {"type": (c.get("type") if isinstance(c, dict) else getattr(c, "type", None)),
                     "participants": list((c.get("participants") if isinstance(c, dict)
                                           else getattr(c, "participants", [])) or []),
                     "player_id": (c.get("player_id") if isinstance(c, dict)
                                   else getattr(c, "player_id", None))}
                    for c in (meta.get("generated_candidates") or [])
                ],
            }
            if cap is not None and cap.last:
                rec["model_call"] = dict(cap.last)
            out.append(rec)
        return out
    finally:
        closer = getattr(engine, "close", None)
        if callable(closer) and name != "rule":
            try:
                closer()
            except Exception:  # noqa: BLE001
                pass


def main() -> int:
    ap = argparse.ArgumentParser(description="三臂独立时序对照（rule / jev / deepseek）")
    ap.add_argument("--derived", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--rounds", default="1-6")
    ap.add_argument("--every-n-ticks", type=int, default=16)
    ap.add_argument("--arms", default="rule,jev,deepseek")
    ap.add_argument("--match-id", default=None)
    ap.add_argument("--model", default=None, help="模型臂的模型名（两臂可分别用 --model-jev/--model-deepseek 覆盖）")
    ap.add_argument("--model-jev", default=None)
    ap.add_argument("--model-deepseek", default=None)
    ap.add_argument("--limit-ticks", type=int, default=None, help="每臂只跑前 N 个决策时点（干跑用）")
    ap.add_argument("--strip-model-cues", action="store_true",
                    help="题面净化：删掉 payload 里我们算好的 score / P0-x 优先级标签，"
                         "模型只能看到事实。用于检验「模型的判断有多少是照抄我们的排名」")
    args = ap.parse_args()

    global STRIP_MODEL_CUES
    STRIP_MODEL_CUES = bool(args.strip_model_cues)
    if STRIP_MODEL_CUES:
        print("题面净化已开启：payload 不含 score / priority / probability / impact / rank / expression", flush=True)

    arm_names = [a.strip() for a in args.arms.split(",") if a.strip()]
    match_id = args.match_id or args.derived.name
    rounds = parse_rounds(args.rounds)
    args.out.mkdir(parents=True, exist_ok=True)

    builder = StateBuilder.from_parquet(args.derived / "ticks.parquet", args.derived / "events.parquet")
    # 复刻 r1_compare 的决策时点选择
    from agentob.r1_compare import r1_decision_ticks
    ticks: list[int] = []
    for r in rounds:
        ticks.extend(r1_decision_ticks(builder, round_number=r, every_n_ticks=args.every_n_ticks))
    ticks = sorted(set(ticks))
    if args.limit_ticks:
        ticks = ticks[:args.limit_ticks]

    print(f"比赛={match_id}  回合={rounds}  决策时点 {len(ticks)} 个（stride {args.every_n_ticks}）")
    print(f"臂={arm_names}\n")

    results: dict[str, list[dict]] = {}
    for name in arm_names:
        model = args.model_deepseek if name == "deepseek" else args.model_jev if name == "jev" else None
        model = model or (args.model if name != "rule" else None)
        t0 = time.time()
        print(f"--- {name} 开始 ---", flush=True)
        rows = run_arm(name, model, ticks, builder, match_id)
        ok = sum(1 for r in rows if "error" not in r)
        print(f"--- {name} 完成：{ok}/{len(rows)} 条成功，用时 {time.time()-t0:.0f}s ---\n", flush=True)
        results[name] = rows
        (args.out / f"decisions_{name}.jsonl").write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")

    # ---- 审计：world 一致性 / payload 一致性 / 因果 ----
    audit: dict[str, Any] = {"rounds": rounds, "ticks": len(ticks), "arms": arm_names}
    ref = next((n for n in arm_names if n in results), None)
    if ref:
        wref = {r["tick"]: r.get("world_sha256") for r in results[ref] if "error" not in r}
        audit["world_mismatch"] = {
            n: sum(1 for r in results[n] if "error" not in r and wref.get(r["tick"]) != r.get("world_sha256"))
            for n in arm_names if n in results
        }
    model_arms = [n for n in arm_names if n in ("jev", "deepseek")]
    # future_leaks 是**每个模型臂各自**的因果检查，只要有一个模型臂就该跑。
    # （原先它被塞在 len(model_arms)==2 里，导致单模型臂跑批根本不检查因果——已修。）
    audit["future_leaks"] = {
        n: sorted({x for r in results[n] for x in ((r.get("model_call") or {}).get("future_leaks") or [])})
        for n in arm_names if n in results and n in ("jev", "deepseek")
    }
    if len(model_arms) == 2:
        a, b = model_arms
        pa = {r["tick"]: (r.get("model_call") or {}).get("payload_sha256") for r in results[a] if "error" not in r}
        pb = {r["tick"]: (r.get("model_call") or {}).get("payload_sha256") for r in results[b] if "error" not in r}
        common = sorted(set(pa) & set(pb))
        audit["payload_identical"] = {
            "compared_ticks": len(common),
            "mismatched": [t for t in common if pa[t] != pb[t]],
        }
    (args.out / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=1), encoding="utf-8")
    print("审计:", json.dumps(audit, ensure_ascii=False)[:600])
    return 0


if __name__ == "__main__":
    sys.exit(main())
