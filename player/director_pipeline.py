"""Local demo → cached, precomputed Rule / experimental 2D directing.

This pipeline never trains a model or contacts a service. Each failed attempt
is preserved; completed stages are reused only after their byte hashes match.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import threading
from typing import Callable
import uuid

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = ROOT / "data/derived/algorithm-inputs-v0/frozen-ranking"
DEFAULT_CACHE = ROOT / "data/derived/director-library"
STAGES = ("parse", "infer", "replay", "evaluate", "export", "build")
CONFIG = {"schema_version": 1, "map": "de_mirage", "tick_rate": 64,
          "tick_stride": 8, "decision_stride": 32, "menu_level": "engine",
          "selection_policy": "event_preserving", "default_track": "rule"}
_locks: dict[str, threading.Lock] = {}
_lock_guard = threading.Lock()


def fingerprint(path: Path) -> dict:
    path = path.resolve()
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": h.hexdigest()}


def atomic_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def code_inventory(root: Path = ROOT) -> dict:
    paths = list((root / "src/agentob").rglob("*.py"))
    paths += [root / "player" / name for name in (
        "director_pipeline.py", "director_server.py", "generic_director.py", "build_director.py",
        "director_results.py", "world_context.py", "build_comparison.py", "prepare_comparison.py", "build.py",
        "index.template.html", "director.template.html", "library.template.html", "playback_clock.js")]
    paths += [root / "tools/visual-eval" / name for name in (
        "infer_frozen_model.py", "export_algorithm_inputs.py", "replay_frozen_policy.py", "evaluate_frozen_policy.py")]
    paths += [root / "tools/judge/event_window.py"]
    paths += [root / "tools/tree-b-attribution/ab_runner.py", root / "tools/oracle/viewing_value.py",
              root / "tools/oracle/learned_value.py"]
    result = {str(p.relative_to(root)): fingerprint(p)["sha256"] for p in sorted(set(paths)) if p.is_file()}
    for package in ("demoparser2", "polars", "scikit-learn", "numpy", "pyarrow", "pandas", "joblib", "threadpoolctl"):
        try:
            result["dependency:" + package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            result["dependency:" + package] = "missing"
    return result


def cache_key(demo_sha: str, model_sha: str, manifest_sha: str, code: dict, config: dict = CONFIG) -> str:
    value = {"demo_sha": demo_sha, "model_sha": model_sha, "model_manifest_sha": manifest_sha,
             "code": code, "config": config}
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def validate_clock(samples: list[dict], declared_rate=None) -> dict:
    """Require actual game-time deltas, rather than assuming CS2's usual rate."""
    if declared_rate is not None and float(declared_rate) != 64:
        raise ValueError(f"不支持的 tick rate：{declared_rate}；本模型要求 64")
    ordered = sorted(samples, key=lambda row: row["tick"])
    unique = {}
    for row in ordered:
        tick, seconds = row.get("tick"), row.get("game_time")
        if type(tick) is not int or not isinstance(seconds, (float, int)) or not math.isfinite(seconds):
            raise ValueError("无法验证 tick 与 game_time 的换算")
        if tick in unique and abs(unique[tick] - float(seconds)) > 1e-4:
            raise ValueError("同一 tick 的 game_time 不一致")
        unique[tick] = float(seconds)
    values = sorted(unique.items())
    if len(values) < 3:
        raise ValueError("缺少验证 tick rate 的三个游戏时间点")
    measured = []
    for (a, ta), (b, tb) in zip(values, values[1:]):
        if tb <= ta:
            raise ValueError("game_time 不递增，无法验证时钟")
        rate = (b - a) / (tb - ta)
        if abs(rate - 64) > .1:
            raise ValueError(f"实测 tick rate {rate:.3f}，本模型只支持 64")
        measured.append(rate)
    return {"tick_rate": 64, "verified": True, "method": "sampled game_time deltas",
            "samples": [{"tick": t, "game_time": s} for t, s in values], "measured_rates": measured}


def inspect_demo(demo: Path) -> dict:
    from demoparser2 import DemoParser
    parser = DemoParser(str(demo))
    header = dict(parser.parse_header() or {})
    if header.get("map_name") != "de_mirage":
        raise ValueError(f"当前只支持 Mirage；这场地图为 {header.get('map_name') or '未知'}")
    freezes = parser.parse_event("round_freeze_end")
    if freezes is None or len(freezes) == 0:
        raise ValueError("缺少有效回合边界，无法验证时钟")
    first = int(freezes["tick"].min())
    frame = parser.parse_ticks(["game_time"], ticks=[first + 8, first + 72, first + 136])
    if "game_time" not in frame.columns:
        raise ValueError("解析器未提供 game_time，无法验证时间换算")
    rows = frame[["tick", "game_time"]].drop_duplicates().to_dict("records")
    rows = [{"tick": int(r["tick"]), "game_time": r["game_time"]} for r in rows]
    clock = validate_clock(rows, header.get("tick_rate", header.get("tickrate")))
    return {"map": "de_mirage", "header": header, "clock": clock}


class DirectorPipeline:
    def __init__(self, *, cache: Path = DEFAULT_CACHE, source_frozen: Path = DEFAULT_MODEL,
                 inspector: Callable = inspect_demo, stage_runner: Callable | None = None,
                 code: dict | None = None):
        self.cache, self.source_frozen = cache.resolve(), source_frozen.resolve()
        self.inspector, self.stage_runner = inspector, stage_runner or self._run_stage
        self.code = code

    def _command(self, arguments: list[str], output: Path) -> None:
        output.mkdir(parents=True, exist_ok=True)
        with (output / "process.log").open("a", encoding="utf-8") as log:
            subprocess.run([sys.executable, *arguments], cwd=ROOT,
                           env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
                           stdout=log, stderr=subprocess.STDOUT, check=True)

    def _run_stage(self, stage: str, demo: Path, dependencies: dict[str, Path], out: Path, evidence: dict) -> Path:
        product = out / (demo.stem if stage == "parse" else "product")
        if stage == "parse":
            from agentob.parse_demo import parse_demo
            props = ["X", "Y", "Z", "health", "armor_value", "pitch", "yaw", "team_name",
                     "active_weapon_name", "is_alive", "has_defuser", "is_defusing", "flash_duration", "balance", "game_time"]
            parse_demo(demo, product, tick_props=props, tick_stride=CONFIG["tick_stride"])
            meta = json.loads((product / "parse_meta.json").read_text())
            meta["tick_rate"] = evidence["clock"]["tick_rate"]
            meta["tick_rate_evidence"] = evidence["clock"]
            meta["raw_demo"] = fingerprint(demo)
            atomic_json(product / "parse_meta.json", meta)
            from world_context import parse_context
            parse_context(demo, product)
        elif stage == "infer":
            self._command([str(ROOT / "tools/visual-eval/infer_frozen_model.py"), "--source-frozen", str(self.source_frozen),
                           "--derived", str(dependencies["parse"]), "--target-demo", str(demo), "--out", str(product)], out)
        elif stage == "replay":
            self._command([str(ROOT / "tools/visual-eval/replay_frozen_policy.py"), "--frozen", str(dependencies["infer"] / "frozen"),
                           "--rule-decisions", str(dependencies["infer"] / "rule/decisions_baseline.jsonl"),
                           "--derived", str(dependencies["parse"]), "--out", str(product),
                           "--menu-level", "engine", "--selection-policy", "event_preserving"], out)
        elif stage == "evaluate":
            self._command([str(ROOT / "tools/visual-eval/evaluate_frozen_policy.py"), "--derived", str(dependencies["parse"]),
                           "--replay", str(dependencies["replay"]), "--out", str(product)], out)
        elif stage == "export":
            from generic_director import export_generic
            export_generic(dependencies["parse"], dependencies["replay"], dependencies["evaluate"], demo, product)
        elif stage == "build":
            self._command([str(ROOT / "player/build_director.py"), "--input", str(dependencies["export"]),
                           "--out", str(product), "--without-human-reference"], out)
        else:
            raise ValueError(f"Unknown stage: {stage}")
        return product

    def process(self, demo: Path, notify: Callable[[dict], None] | None = None) -> dict:
        demo = demo.resolve()
        if not demo.is_file() or demo.suffix.casefold() != ".dem":
            raise ValueError("请选择已存在的 .dem 文件")
        publish = notify or (lambda _: None)
        publish({"state": "running", "stage": "validate", "message": "校验文件、地图与时钟", "completed_stages": 0})
        source = fingerprint(demo)
        model = fingerprint(self.source_frozen / "model.joblib")
        manifest = fingerprint(self.source_frozen / "manifest.json")
        code = self.code if self.code is not None else code_inventory()
        key = cache_key(source["sha256"], model["sha256"], manifest["sha256"], code)
        location = self.cache / key
        with _lock_guard:
            lock = _locks.setdefault(str(location), threading.Lock())
        with lock:
            location.mkdir(parents=True, exist_ok=True)
            status_file = location / "status.json"
            status = json.loads(status_file.read_text()) if status_file.is_file() else {
                "schema_version": 1, "cache_key": key, "demo": source, "model": model,
                "model_manifest": manifest, "code": code, "config": CONFIG, "stages": {}, "created_at": now()}
            dependencies = {}
            active_stage = "validate"
            def save(state: str, message: str) -> None:
                status.update(state=state, stage=active_stage, message=message, updated_at=now(),
                              completed_stages=len(dependencies), total_stages=len(STAGES))
                atomic_json(status_file, status)
                publish(dict(status))
            try:
                evidence = self.inspector(demo)
                status["validation"] = evidence
                for stage in STAGES:
                    active_stage = stage
                    previous = status["stages"].get(stage)
                    valid = previous and previous.get("state") == "complete"
                    if valid:
                        valid = bool(previous.get("files"))
                        for fact in previous.get("files", []):
                            path = Path(fact["path"])
                            if not path.is_file() or fingerprint(path) != fact:
                                valid = False
                                break
                    if valid:
                        dependencies[stage] = Path(previous["product"])
                        save("running", f"复用已校验阶段：{stage}")
                        continue
                    # A corrupted stage invalidates all its downstream stages.
                    for later in STAGES[STAGES.index(stage):]:
                        status["stages"].pop(later, None)
                    attempt = location / stage / uuid.uuid4().hex
                    attempt.mkdir(parents=True)
                    status["stages"][stage] = {"state": "running", "attempt": str(attempt), "started_at": now()}
                    save("running", f"处理阶段：{stage}")
                    product = self.stage_runner(stage, demo, dependencies.copy(), attempt, evidence)
                    files = [fingerprint(p) for p in sorted(product.rglob("*")) if p.is_file()]
                    if not files:
                        raise ValueError(f"阶段 {stage} 没有生成产物")
                    dependencies[stage] = product
                    status["stages"][stage].update(state="complete", product=str(product), files=files, completed_at=now())
                    save("running", f"已完成阶段：{stage}")
                active_stage = "integrity"
                if fingerprint(demo) != source:
                    raise ValueError("处理期间 demo 内容发生变化，请重新处理")
                if (fingerprint(self.source_frozen / "model.joblib") != model
                        or fingerprint(self.source_frozen / "manifest.json") != manifest):
                    raise ValueError("处理期间冻结模型或来源清单发生变化，请重新处理")
                if (self.code if self.code is not None else code_inventory()) != code:
                    raise ValueError("处理期间源码或运行依赖发生变化，请重新处理")
                status["result_dir"] = str(dependencies["build"])
                status.pop("error", None)
                save("complete", "预计算完成，可以播放；默认使用规则导播")
                return status
            except Exception as exc:
                status["error"] = {"type": type(exc).__name__, "message": str(exc), "stage": active_stage}
                if active_stage in status["stages"]:
                    status["stages"][active_stage]["state"] = "error"
                save("error", f"{active_stage} 失败：{exc}")
                raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("demo", type=Path, nargs="+", help="One or more existing local demos")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--source-frozen", type=Path, default=DEFAULT_MODEL)
    args = parser.parse_args()
    pipeline = DirectorPipeline(cache=args.cache, source_frozen=args.source_frozen)
    failed = False
    for demo in args.demo:
        try:
            result = pipeline.process(demo, lambda row: print(row.get("message"), flush=True))
            print(Path(result["result_dir"]) / "director.html")
        except Exception as exc:
            print(f"{demo.name}: {exc}", file=sys.stderr, flush=True)
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
