#!/usr/bin/env python3
"""Prepare a source-verified fixed dual-POV recording request, not a CS2 executor."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq

REPO = Path(__file__).resolve().parents[2]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", default="FB_R2_9841_Grim")
    parser.add_argument("--audit", type=Path, default=REPO / "docs/visual-eval-v0/demo-event-audit.json")
    parser.add_argument("--parse-meta", type=Path, default=REPO / "data/derived/liquid-vs-nrg-m2-mirage/parse_meta.json")
    parser.add_argument("--out", type=Path, default=REPO / "docs/visual-eval-v0/native-probe-v0.json")
    args = parser.parse_args()
    if args.out.exists():
        raise ValueError("Preserve the existing probe; choose a fresh --out")
    audit = json.loads(args.audit.read_text())
    cases = [c for c in audit["cases"] if c["case_id"] == args.case]
    if len(cases) != 1:
        raise ValueError("Expected one existing case")
    case = cases[0]
    if case["event_type"] != "first_blood" or len(case["target_kills"]) != 1:
        raise ValueError("This minimal probe requires a single first-blood event")
    sources = {}
    for name in ("reference_cases", "raw_demo", "events", "ticks"):
        source = audit["sources"][name]
        path = Path(source["path"])
        digest = sha256(path)
        if digest != source["sha256"]:
            raise ValueError(f"Source changed since event audit: {name}")
        sources[name] = {"path": str(path.resolve()), "sha256": digest}
    sources["audit"] = {"path": str(args.audit.resolve()), "sha256": sha256(args.audit)}
    sources["parse_meta"] = {"path": str(args.parse_meta.resolve()), "sha256": sha256(args.parse_meta)}
    meta = json.loads(args.parse_meta.read_text())
    tick_rate = float(audit["method"]["tick_rate"])
    start = case["demo_window"]["start_tick"]
    end = case["demo_window"]["end_tick"]
    kill = case["target_kills"][0]
    players = [(kill["actor"], "killer"), (kill["victim"], "victim")]
    rows = pq.read_table(sources["ticks"]["path"], columns=["name", "steamid", "player_id", "tick", "round", "is_alive"]).to_pylist()
    jobs = []
    for name, role in players:
        player_rows = [r for r in rows if r["name"].casefold() == name.casefold()]
        ids = {(r["steamid"], r["player_id"]) for r in player_rows}
        if len(ids) != 1:
            raise ValueError(f"Player identity is not unique: {name}")
        steamid, player_id = ids.pop()
        if not steamid or not steamid.isdigit():
            raise ValueError("Expected a string SteamID")
        snapshots = [r for r in player_rows if r["round"] == case["round"] and r["tick"] <= start]
        if not snapshots:
            raise ValueError("No player snapshot before capture start")
        latest = max(snapshots, key=lambda r: r["tick"])
        if not latest["is_alive"]:
            raise ValueError("Fixed player must be alive at capture start")
        jobs.append({
            "job_id": f"{args.case}_{role}",
            "pov_name": name, "source_player_id": player_id, "steamid": steamid,
            "reference_role": role, "requested_camera": "fixed_first_person",
            "client_observer_entity_selector": None,
            "demo_start_tick": start, "demo_end_tick": end,
            "nominal_duration_s": (end - start) / tick_rate,
            "alive_snapshot_tick": latest["tick"],
            "output_filename_requested": f"{args.case}_{role}.mp4",
            "execution_status": "not_run", "actual_capture": None,
        })
    first_damage = case["pair_anchors"][0]["first_damage_in_round"]
    anchors = [
        {"kind": "first_bilateral_damage", "demo_tick": first_damage["tick"]},
        {"kind": "target_kill", "demo_tick": kill["tick"]},
    ]
    for anchor in anchors:
        anchor["nominal_seconds_from_capture_start"] = (anchor["demo_tick"] - start) / tick_rate
    result = {
        "kind": "native_fixed_dual_pov_readiness_probe",
        "status": "inputs_verified_execution_pending",
        "boundary": "Recording request only. No CS2 control or native capture has been executed. Killer/victim references are not Rule/learned comparison arms.",
        "case_id": args.case, "round": case["round"],
        "demo_filename": Path(sources["raw_demo"]["path"]).name,
        "demo_map_recorded": meta["map_name"],
        "demo_patch_version_recorded": meta["header"]["patch_version"],
        "tick_rate_from_event_audit": tick_rate,
        "source_tick_snapshot_stride": meta["tick_stride"],
        "sources": sources, "synchronization_anchors": anchors, "jobs": jobs,
        "capture_preferences_requested": {"width": 1920, "height": 1080, "fps": 60, "game_audio_if_available": True},
        "target_readiness": {
            "machine_available_user_reported": True,
            "activation_requested_now": False,
            "user_source": {"date": "2026-10-03", "speaker": "User", "quote": "我有，但是我懒得去打开。"},
            "os": None, "connection_method": None, "client_build": None,
            "installed_map_build": None, "playback_compatible": None,
            "recording_backend": None, "observer_identity_mapping": None,
            "automated_recording_verified": False,
        },
        "capture_receipt_required": [
            "demo_sha256", "actual_client_build", "actual_map_build", "pov_steamid_verified",
            "actual_start_tick", "actual_end_tick", "capture_fps_measured", "audio_status",
            "anchor_frame_pts", "synchronization_error_measured", "output_sha256",
        ],
        "acceptance": [
            "The demo hash is unchanged and playback compatibility is demonstrated.",
            "Both recordings identify the intended player by name and SteamID.",
            "Both use the same tick interval, with observed damage and kill synchronization anchors.",
            "Capture receipt records measured properties; requested settings are not acceptance evidence.",
        ],
        "stop_conditions": [
            "Do not batch capture before this single-case probe passes.",
            "If the demo cannot replay, retain the failure and stop without silently replacing the demo.",
            "Do not treat these two fixed reference views as an algorithm comparison.",
        ],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    assert json.loads(args.out.read_text()) == result
    print(json.dumps({"probe": str(args.out.resolve()), "jobs": len(jobs), "status": result["status"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
