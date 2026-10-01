"""Offline conditional-frequency experiment; never imported by the live director.

Input: complete T x CT pair sets at regularly sampled, causal snapshots.
Labels are attached separately from future events. No demo download or Jev call.
See docs/map-event-prior-v0.md for extraction and evaluation contracts.

The Mirage table adapter lives in ``map_event_prior_adapter`` and is also
outside the live director. ``--events`` adds a separate event-anchored
Recall@K; it does not replace fixed-snapshot Recall and it is not watch quality.
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

DEVELOPMENT_DEMO = "d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f"
SPLITS = {"train", "validation", "test", "development"}
HORIZONS = {1, 2, 3, 5}
# Only these current-state fields are available to the learner.
FEATURES = {"t_zone", "ct_zone", "t_weapon", "ct_weapon", "time_bucket", "phase", "distance_units"}
# Optional current-state geometry. Older samples without it stay valid.
# ``dz_units`` = |z_T - z_CT| at the snapshot (null when either z is missing).
# Optional causal motion/view features (adapter ``--motion-features``); each is
# computed only from state at or before the snapshot tick (see MOTION_FEATURES).
MOTION_FEATURES = {"closing_speed", "t_speed", "ct_speed", "t_yaw_off", "ct_yaw_off", "t_pitch_off",
                   "ct_pitch_off", "mutual_facing_30", "los_proxy", "since_pair_damage_s",
                   "since_t_damage_s", "since_ct_damage_s"}
MOTION_SIGNED = {"closing_speed"}
MOTION_BINARY = {"mutual_facing_30", "los_proxy"}
LOS_PROXY_MAX_UNITS = 1500.0
FACING_DEG = 30.0
OPTIONAL_FEATURES = {"dz_units"} | MOTION_FEATURES
# Fixed-cadence samples carry no ``sample_kind``. Exact event-anchor snapshots
# (one per labelled duel at event_tick - H * tick_rate) carry this value and
# are only an evaluation query set: never fitted, never mixed into fixed Recall.
EVENT_ANCHOR = "event_anchor"
META = ("match_id", "series_id", "demo_sha256", "map", "map_revision", "zone_schema", "played_at", "split", "source_kind")
DOMAIN = ("map", "map_revision", "zone_schema", "target", "horizon_s")
LEVELS = ((), ("time_bucket", "phase"), ("time_bucket", "phase", "t_zone", "ct_zone"),
          ("time_bucket", "phase", "t_zone", "ct_zone", "t_weapon", "ct_weapon"))


def _integer(value: Any, name: str, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")
    return value


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be nonempty text")
    return value


def _date(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError("played_at needs an explicit timezone")
    return parsed


def _position(player: dict[str, Any]) -> tuple[float, ...] | None:
    values = [player.get(axis) for axis in ("x", "y", "z")]
    if any(value is None for value in values):
        return None
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) for value in values):
        raise ValueError("positions must be finite numbers or null")
    return tuple(float(value) for value in values)


def _finite(value: Any) -> float | None:
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _velocity(player: dict[str, Any]) -> tuple[float, float, float] | None:
    values = [_finite(player.get(axis)) for axis in ("vx", "vy", "vz")]
    if any(value is None for value in values):
        return None
    return (values[0], values[1], values[2])  # type: ignore[return-value]


def _view_offsets(viewer: dict[str, Any], a: tuple[float, ...] | None,
                  b: tuple[float, ...] | None) -> tuple[float | None, float | None]:
    """Yaw offset (0..180 deg, 0 = facing the other) and |pitch offset| from viewer at a to b.

    Source convention: yaw is the heading in degrees (atan2(dy, dx)); positive
    pitch looks down. Foot positions are used for both players (no eye height).
    """
    yaw, pitch = _finite(viewer.get("yaw")), _finite(viewer.get("pitch"))
    if a is None or b is None or (a[0] == b[0] and a[1] == b[1]):
        return None, None
    bearing = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
    yaw_off = None if yaw is None else abs(((yaw - bearing + 180.0) % 360.0) - 180.0)
    need = -math.degrees(math.atan2(b[2] - a[2], math.hypot(b[0] - a[0], b[1] - a[1])))
    pitch_off = None if pitch is None else abs(pitch - need)
    return yaw_off, pitch_off


def motion_features(t: dict[str, Any], ct: dict[str, Any], a: tuple[float, ...] | None,
                    b: tuple[float, ...] | None) -> dict[str, Any]:
    """Causal motion/view pair features from snapshot player fields only.

    Player fields (all optional, set by the adapter from frames <= T):
    vx/vy/vz (u/s over the lookback window), yaw/pitch (deg), since_damage_s and
    damage_peers {peer_id: seconds} (last player_hurt involving the player in
    this round, capped by the adapter). Nothing here reads future events.
    """
    va, vb = _velocity(t), _velocity(ct)
    closing = None
    if a is not None and b is not None and va is not None and vb is not None:
        r = [b[i] - a[i] for i in range(3)]
        norm = math.sqrt(sum(x * x for x in r))
        if norm > 0:
            closing = -sum(r[i] * (vb[i] - va[i]) for i in range(3)) / norm
    t_yaw, t_pitch = _view_offsets(t, a, b)
    ct_yaw, ct_pitch = _view_offsets(ct, b, a)
    mutual = None if t_yaw is None or ct_yaw is None else int(t_yaw < FACING_DEG and ct_yaw < FACING_DEG)
    los = None
    if mutual is not None and a is not None and b is not None:
        los = int(bool(mutual) and math.dist(a, b) < LOS_PROXY_MAX_UNITS)
    peers = t.get("damage_peers") or {}
    return {
        "closing_speed": closing,
        "t_speed": None if va is None else math.hypot(va[0], va[1]),
        "ct_speed": None if vb is None else math.hypot(vb[0], vb[1]),
        "t_yaw_off": t_yaw, "ct_yaw_off": ct_yaw, "t_pitch_off": t_pitch, "ct_pitch_off": ct_pitch,
        "mutual_facing_30": mutual, "los_proxy": los,
        "since_pair_damage_s": _finite(peers.get(ct["id"])),
        "since_t_damage_s": _finite(t.get("since_damage_s")),
        "since_ct_damage_s": _finite(ct.get("since_damage_s")),
    }


def pair_features(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """All opposing pairs, including distant AWP lines and shared participants.

    zone_id and weapon_class must be supplied by a versioned causal adapter.
    Missing fields are unknown; no coordinates are invented for real maps.
    This function deliberately accepts no future-event input.
    """
    tick = _integer(snapshot["tick"], "tick")
    if _integer(snapshot.get("as_of_tick", tick), "as_of_tick") > tick:
        raise ValueError("snapshot contains a future as_of_tick")
    elapsed = snapshot["round_elapsed_s"]
    if isinstance(elapsed, bool) or not isinstance(elapsed, (int, float)) or not math.isfinite(elapsed) or elapsed < 0:
        raise ValueError("round_elapsed_s must be finite and nonnegative")
    sides: dict[str, list[dict[str, Any]]] = {"T": [], "CT": []}
    seen: set[str] = set()
    for player in snapshot["players"]:
        pid = _text(player["id"], "player id")
        if pid in seen:
            raise ValueError("duplicate player id")
        seen.add(pid)
        if type(player["alive"]) is not bool or player["team"] not in sides:
            raise ValueError("explicit alive boolean and T/CT team required")
        if player["alive"]:
            sides[player["team"]].append(player)
    if not all(1 <= len(side) <= 5 for side in sides.values()):
        raise ValueError("sample needs 1..5 alive players per side")
    output = []
    for t, ct in itertools.product(sides["T"], sides["CT"]):
        a, b = _position(t), _position(ct)
        features = {"t_zone": t.get("zone_id") or "unknown", "ct_zone": ct.get("zone_id") or "unknown",
                    "t_weapon": t.get("weapon_class") or "unknown", "ct_weapon": ct.get("weapon_class") or "unknown",
                    "time_bucket": str(int(elapsed // 10)), "phase": snapshot["phase"],
                    "distance_units": None if a is None or b is None else math.dist(a, b),
                    "dz_units": None if a is None or b is None else abs(a[2] - b[2])}
        if snapshot.get("motion"):
            features.update(motion_features(t, ct, a, b))
        output.append({"t_id": t["id"], "ct_id": ct["id"], "features": features})
    return sorted(output, key=lambda row: (row["t_id"], row["ct_id"]))


def make_sample(context: dict[str, Any], snapshot: dict[str, Any], events: Iterable[dict[str, Any]], *,
                target: str, horizon_s: int, tick_rate: int, observed_until_tick: int,
                round_end_tick: int, events_complete: bool) -> dict[str, Any]:
    """Attach retrospective labels on (T, T+H], restricted to the same round.

    Incomplete event exports or windows crossing round end are censored for
    every pair. Do not treat a missing event stream as negative evidence.
    Event contract: round, tick, type, attacker_id, victim_id; damage also has
    damage > 0. An unpaired weapon_fire cannot be labelled as a duel.
    """
    if target not in {"damage", "kill"} or type(horizon_s) is not int or horizon_s not in HORIZONS:
        raise ValueError("target is damage/kill; horizon_s is 1, 2, 3 or 5")
    _integer(tick_rate, "tick_rate", 1)
    _integer(observed_until_tick, "observed_until_tick")
    _integer(round_end_tick, "round_end_tick")
    if type(events_complete) is not bool:
        raise ValueError("events_complete must be boolean")
    pairs = pair_features(snapshot)
    tick, rnd = snapshot["tick"], _integer(snapshot["round"], "round", 1)
    if min(observed_until_tick, round_end_tick) < tick:
        raise ValueError("observation or round ends before the snapshot")
    end = tick + horizon_s * tick_rate
    observed = events_complete and end <= min(observed_until_tick, round_end_tick)
    hits: set[frozenset[str]] = set()
    if observed:
        for event in events:
            if event["round"] != rnd or not tick < event["tick"] <= end:
                continue
            wanted = event["type"] == ("player_death" if target == "kill" else "player_hurt")
            if wanted and (target == "kill" or event.get("damage", 0) > 0):
                attacker = _text(event["attacker_id"], "attacker_id")
                victim = _text(event["victim_id"], "victim_id")
                hits.add(frozenset((attacker, victim)))
    for pair in pairs:
        pair["label"] = int(frozenset((pair["t_id"], pair["ct_id"])) in hits) if observed else None
    return {**{key: context[key] for key in META}, "schema_version": 1,
            "round": rnd, "tick": tick, "tick_rate": tick_rate,
            "horizon_s": horizon_s, "target": target,
            "alive_t_ids": sorted({row["t_id"] for row in pairs}),
            "alive_ct_ids": sorted({row["ct_id"] for row in pairs}), "pairs": pairs}


def validate_samples(samples: list[dict[str, Any]]) -> None:
    """Validate complete risk sets and whole-series/demo split isolation."""
    if not samples:
        raise ValueError("empty dataset")
    identity: dict[tuple[str, str], str] = {}
    metadata: dict[str, tuple[Any, ...]] = {}
    demo_matches: dict[str, str] = {}
    keys: set[tuple[Any, ...]] = set()
    kinds: set[str] = set()
    for sample in samples:
        if type(sample.get("schema_version")) is not int or sample["schema_version"] != 1:
            raise ValueError("unsupported schema_version")
        for field in META:
            _text(sample[field], field)
        sha = sample["demo_sha256"]
        if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            raise ValueError("demo_sha256 must be lowercase SHA-256")
        if sha in demo_matches and demo_matches[sha] != sample["match_id"]:
            raise ValueError("one demo cannot masquerade as multiple matches")
        demo_matches[sha] = sample["match_id"]
        if "sample_kind" in sample and sample["sample_kind"] != EVENT_ANCHOR:
            raise ValueError("sample_kind must be absent (fixed cadence) or event_anchor")
        split = sample["split"]
        if split not in SPLITS or sample["source_kind"] not in {"real", "synthetic"}:
            raise ValueError("invalid split or source_kind")
        if sha == DEVELOPMENT_DEMO and split != "development":
            raise ValueError("Liquid-NRG development demo cannot enter train/validation/test")
        kinds.add(sample["source_kind"])
        _date(sample["played_at"])
        for field in ("match_id", "series_id", "demo_sha256"):
            group = (field, sample[field])
            if group in identity and identity[group] != split:
                raise ValueError(f"split leakage via {field}")
            identity[group] = split
        meta = tuple(sample[field] for field in META if field != "match_id") + (sample["tick_rate"],)
        if sample["match_id"] in metadata and metadata[sample["match_id"]] != meta:
            raise ValueError("match metadata changed")
        metadata[sample["match_id"]] = meta
        for field, lower in (("tick", 0), ("round", 1), ("tick_rate", 1)):
            _integer(sample[field], field, lower)
        if type(sample["horizon_s"]) is not int or sample["horizon_s"] not in HORIZONS or sample["target"] not in {"damage", "kill"}:
            raise ValueError("invalid target/horizon")
        key = (sample["match_id"], sample["round"], sample["tick"], sample["target"], sample["horizon_s"])
        if key in keys:
            raise ValueError("duplicate snapshot/target/horizon")
        keys.add(key)
        sides = []
        for field in ("alive_t_ids", "alive_ct_ids"):
            ids = sample[field]
            if not isinstance(ids, list) or not 1 <= len(ids) <= 5 or len(set(ids)) != len(ids):
                raise ValueError("invalid alive roster")
            for pid in ids:
                _text(pid, "player id")
            sides.append(set(ids))
        if sides[0] & sides[1]:
            raise ValueError("player appears on both sides")
        expected = set(itertools.product(*sides))
        pairs = sample["pairs"]
        actual = {(row["t_id"], row["ct_id"]) for row in pairs}
        if actual != expected or len(actual) != len(pairs):
            raise ValueError("complete T x CT pair set required; no nearest-pair pruning")
        labels = []
        for pair in pairs:
            features = pair["features"]
            if not FEATURES <= set(features) <= FEATURES | OPTIONAL_FEATURES:
                raise ValueError("feature allowlist mismatch; future or unknown fields refused")
            for field in FEATURES - {"distance_units"}:
                _text(features[field], field)
            for field in ("distance_units", "dz_units"):
                distance = features.get(field)
                if distance is not None and (isinstance(distance, bool) or not isinstance(distance, (int, float)) or not math.isfinite(distance) or distance < 0):
                    raise ValueError(f"{field} must be nonnegative finite or null")
            for field in MOTION_FEATURES & set(features):
                value = features[field]
                if value is None:
                    continue
                if field in MOTION_BINARY:
                    if type(value) is not int or value not in (0, 1):
                        raise ValueError(f"{field} must be 0, 1 or null")
                elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
                        or (field not in MOTION_SIGNED and value < 0):
                    raise ValueError(f"{field} must be finite (nonnegative unless signed) or null")
            label = pair["label"]
            if label is not None and (type(label) is not int or label not in (0, 1)):
                raise ValueError("label must be 0, 1 or null")
            labels.append(label)
        if any(label is None for label in labels) and not all(label is None for label in labels):
            raise ValueError("partial label coverage within snapshot")
    if len(kinds) != 1:
        raise ValueError("do not mix real and synthetic evidence")


def is_event_anchor(sample: dict[str, Any]) -> bool:
    return sample.get("sample_kind") == EVENT_ANCHOR


def validate_anchor_samples(samples: list[dict[str, Any]], anchors: list[dict[str, Any]]) -> None:
    """Anchor snapshots: same contract, flagged, and the same match identities/splits.

    Validated as their own set because an anchor tick may coincide with a
    fixed-cadence tick (same key, different query role).
    """
    validate_samples(anchors)
    if any(not is_event_anchor(row) for row in anchors):
        raise ValueError("anchor samples must carry sample_kind=event_anchor")
    if any(is_event_anchor(row) for row in samples):
        raise ValueError("fixed-cadence samples must not contain event_anchor rows")
    known = {row["match_id"]: tuple(row[field] for field in META) + (row["tick_rate"],) for row in samples}
    kinds = {row["source_kind"] for row in samples}
    for row in anchors:
        meta = tuple(row[field] for field in META) + (row["tick_rate"],)
        if row["match_id"] in known and known[row["match_id"]] != meta:
            raise ValueError("anchor sample metadata differs from its fixed-cadence match")
        if row["source_kind"] not in kinds:
            raise ValueError("do not mix real and synthetic evidence")


def _domain(sample: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(sample[field] for field in DOMAIN)


def _distance_key(pair: dict[str, Any]) -> tuple[Any, ...]:
    distance = pair["features"]["distance_units"]
    return (float("inf") if distance is None else distance, pair["t_id"], pair["ct_id"])


class FrequencyPrior:
    """Smoothed exposure frequencies, with explicit map-version-local backoff.

    Repeated snapshots count as exposures, never independent match evidence.
    The minimum distinct-match support applies at every backoff level.
    """
    def __init__(self, min_matches: int = 3) -> None:
        self.min_matches = _integer(min_matches, "min_matches", 1)
        self.table: dict[tuple[Any, ...], dict[str, Any]] = {}

    def fit(self, samples: list[dict[str, Any]]) -> FrequencyPrior:
        validate_samples(samples)
        if any(sample["split"] != "train" for sample in samples):
            raise ValueError("fit accepts train only")
        if any(is_event_anchor(sample) for sample in samples):
            raise ValueError("event-anchor snapshots are a query set, not training exposures")
        self.table = {}
        for sample in samples:
            for pair in sample["pairs"]:
                if pair["label"] is None:
                    continue
                for level, fields in enumerate(LEVELS):
                    key = (_domain(sample), level, *(pair["features"][field] for field in fields))
                    cell = self.table.setdefault(key, {"n": 0, "positive": 0, "matches": set()})
                    cell["n"] += 1
                    cell["positive"] += pair["label"]
                    cell["matches"].add(sample["match_id"])
        if not self.table:
            raise ValueError("no fully observed training labels")
        return self

    def predict(self, sample: dict[str, Any], pair: dict[str, Any]) -> dict[str, Any]:
        # Explicitly read features only. Test labels never affect ranking.
        for level in range(len(LEVELS) - 1, -1, -1):
            key = (_domain(sample), level, *(pair["features"][field] for field in LEVELS[level]))
            cell = self.table.get(key)
            if cell and len(cell["matches"]) >= self.min_matches:
                return {"probability_estimate": (cell["positive"] + 1) / (cell["n"] + 2),
                        "support_exposures": cell["n"], "support_matches": len(cell["matches"]),
                        "backoff_level": level, "calibrated": False}
        return {"probability_estimate": None, "support_exposures": 0, "support_matches": 0,
                "backoff_level": None, "calibrated": False}


def _orders(pairs: list[dict[str, Any]], predictions: list[dict[str, Any]]) -> tuple[list[int], list[int]]:
    """Distance order, then map-prior order.

    A single unknown probability falls the whole snapshot back to distance so
    known and unknown scores are never mixed in one ranking.
    """
    distance = sorted(range(len(pairs)), key=lambda i: _distance_key(pairs[i]))
    if any(prediction["probability_estimate"] is None for prediction in predictions):
        return distance, distance
    ranked = sorted(
        range(len(pairs)),
        key=lambda i: (-predictions[i]["probability_estimate"], *_distance_key(pairs[i])),
    )
    return distance, ranked


def evaluate(prior: FrequencyPrior, samples: list[dict[str, Any]]) -> dict[str, Any]:
    """Fixed-snapshot pair Recall@K; NOT event-anchored killer/victim pre-roll."""
    groups: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for sample in samples:
        groups[(sample["target"], sample["horizon_s"])].append(sample)
    reports = []
    for (target, horizon), group in sorted(groups.items()):
        positives = exposures = censored = known = 0
        brier = 0.0
        hits = {name: {k: 0 for k in (1, 3, 5)} for name in ("distance", "map_prior")}
        per_match: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
        backoffs: dict[str, int] = defaultdict(int)
        for sample in group:
            pairs = sample["pairs"]
            if pairs[0]["label"] is None:
                censored += 1
                continue
            predictions = [prior.predict(sample, pair) for pair in pairs]
            for pair, prediction in zip(pairs, predictions):
                p = prediction["probability_estimate"]
                exposures += 1
                backoffs[str(prediction["backoff_level"])] += 1
                if p is not None:
                    known += 1
                    brier += (p - pair["label"]) ** 2
            distance, ranked = _orders(pairs, predictions)
            n_pos = sum(pair["label"] for pair in pairs)
            positives += n_pos
            record = per_match[sample["match_id"]]
            record[0] += n_pos
            for name, ranking in (("distance", distance), ("map_prior", ranked)):
                for k in (1, 3, 5):
                    count = sum(pairs[i]["label"] for i in ranking[:k])
                    hits[name][k] += count
                    if k == 3:
                        record[1 if name == "distance" else 2] += count
        reports.append({"target": target, "horizon_s": horizon, "snapshots": len(group),
                        "censored_snapshots": censored, "pair_exposures": exposures, "positive_pair_windows": positives,
                        "recall_at_k": {name: {str(k): count / positives if positives else None for k, count in values.items()} for name, values in hits.items()},
                        "brier_on_supported_pairs": brier / known if known else None, "supported_pairs": known,
                        "backoff_counts": dict(backoffs),
                        "per_match_recall_at_3": {match: {"positive_pair_windows": n,
                            "distance": d / n if n else None, "map_prior": m / n if n else None}
                            for match, (n, d, m) in sorted(per_match.items())}})
    return {"metric": "fixed_snapshot_pair_recall", "calibrated": False, "results": reports}


def evaluate_event_anchored(prior: FrequencyPrior, samples: list[dict[str, Any]],
                            events: list[dict[str, Any]]) -> dict[str, Any]:
    """One query per duel at tick K, ranked on the snapshot at K − H·tick_rate.

    Metric name: ``event_anchored_pair_recall``. The snapshot tick must match
    exactly. Missing or censored anchors are excluded from the denominator and
    counted aside. This is not fixed-snapshot Recall@K and not First Blood
    pre-roll watch quality.
    """
    if not events:
        raise ValueError("event-anchored recall needs events")
    index = {
        (sample["match_id"], sample["round"], sample["tick"], sample["target"], sample["horizon_s"]): sample
        for sample in samples
    }
    rates = {sample["match_id"]: sample["tick_rate"] for sample in samples}
    kinds = {"kill": "player_death", "damage": "player_hurt"}
    results = []
    for target, horizon in sorted({(sample["target"], sample["horizon_s"]) for sample in samples}):
        anchored = unaligned = censored = pair_absent = 0
        hits = {name: {k: 0 for k in (1, 3, 5)} for name in ("distance", "map_prior")}
        for event in events:
            if event.get("type") != kinds[target] or event.get("match_id") not in rates:
                continue
            if target == "damage":
                damage = event.get("damage", 0)
                if isinstance(damage, bool) or not isinstance(damage, (int, float)) or damage <= 0:
                    continue
            anchor = _integer(event["tick"], "tick") - horizon * rates[event["match_id"]]
            sample = index.get((event["match_id"], _integer(event["round"], "round", 1), anchor, target, horizon))
            if sample is None:
                unaligned += 1
                continue
            if sample["pairs"][0]["label"] is None:
                censored += 1
                continue
            wanted = frozenset((_text(event["attacker_id"], "attacker_id"), _text(event["victim_id"], "victim_id")))
            found = [i for i, pair in enumerate(sample["pairs"]) if frozenset((pair["t_id"], pair["ct_id"])) == wanted]
            if len(found) != 1:
                pair_absent += 1
                continue
            predictions = [prior.predict(sample, pair) for pair in sample["pairs"]]
            distance, ranked = _orders(sample["pairs"], predictions)
            anchored += 1
            for name, order in (("distance", distance), ("map_prior", ranked)):
                for k in (1, 3, 5):
                    hits[name][k] += int(found[0] in order[:k])
        results.append({
            "target": target, "horizon_s": horizon,
            "anchored_events": anchored, "unaligned_events": unaligned,
            "censored_anchors": censored, "pair_absent": pair_absent,
            "recall_at_k": {name: {str(k): count / anchored if anchored else None for k, count in values.items()}
                            for name, values in hits.items()},
        })
    return {
        "metric": "event_anchored_pair_recall",
        "definition": "Rank the snapshot at event_tick - horizon_s * tick_rate. Exact tick only.",
        "not_proven": [
            "Not fixed_snapshot_pair_recall (overlapping windows can repeat one kill).",
            "Not First Blood pre-roll and not OB watch quality.",
        ],
        "results": results,
    }


def run_experiment(samples: list[dict[str, Any]], *, eval_split: str = "validation", min_matches: int = 3,
                   events: list[dict[str, Any]] | None = None,
                   anchor_samples: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if any(is_event_anchor(sample) for sample in samples):
        raise ValueError("pass event_anchor snapshots via anchor_samples, not samples")
    validate_samples(samples)
    if anchor_samples is not None:
        if events is None:
            raise ValueError("anchor_samples need events")
        validate_anchor_samples(samples, anchor_samples)
    if eval_split not in {"validation", "test"}:
        raise ValueError("eval_split must be validation or test")
    train = [sample for sample in samples if sample["split"] == "train"]
    held_out = [sample for sample in samples if sample["split"] == eval_split]
    if not train or not held_out:
        raise ValueError("both train and selected held-out split are required")
    if max(_date(sample["played_at"]) for sample in train) >= min(_date(sample["played_at"]) for sample in held_out):
        raise ValueError("training matches must precede held-out matches")
    prior = FrequencyPrior(min_matches).fit(train)
    report = evaluate(prior, held_out)
    if events is not None:
        if anchor_samples is not None:
            queries = [sample for sample in anchor_samples if sample["split"] == eval_split]
            report["event_anchored"] = evaluate_event_anchored(prior, queries, events)
            report["event_anchored"]["query_set"] = "exact_event_anchor_snapshots"
        else:
            report["event_anchored"] = evaluate_event_anchored(prior, held_out, events)
            report["event_anchored"]["query_set"] = "fixed_cadence_snapshots_exact_tick_only"
    report.update({"schema_version": 1, "eval_split": eval_split, "min_matches": min_matches,
                   "train_matches": sorted({sample["match_id"] for sample in train}),
                   "evaluation_matches": sorted({sample["match_id"] for sample in held_out}),
                   "evidence_level": "synthetic_chain_only" if train[0]["source_kind"] == "synthetic" else "offline_experiment_not_ob_quality",
                   "limitations": ["No LOS, navigation, utility visibility or multi-event Jev integration.",
                                   "Exposures and overlapping windows are correlated; no significance claim.",
                                   "Recall is pair-set retrieval, not camera quality or the 47-kill pre-roll metric."]})
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=Path, required=True, help="Normalized complete-snapshot JSONL")
    parser.add_argument("--events", type=Path, help="Optional duel JSONL for event-anchored Recall@K")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--eval-split", choices=("validation", "test"), default="validation")
    parser.add_argument("--min-matches", type=int, default=3)
    parser.add_argument("--anchor-samples", type=Path,
                        help="Optional exact event-anchor snapshot JSONL (adapter --anchor-out); needs --events")
    args = parser.parse_args(argv)
    try:
        if args.samples.resolve() == args.out.resolve() or args.out.exists():
            raise ValueError("choose a new output path; inputs and old runs are never overwritten")
        if args.events is not None and args.events.resolve() == args.out.resolve():
            raise ValueError("choose a new output path; inputs and old runs are never overwritten")
        raw = args.samples.read_bytes()
        samples = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
        events = None
        raw_events = b""
        if args.events is not None:
            raw_events = args.events.read_bytes()
            events = [json.loads(line) for line in raw_events.decode("utf-8").splitlines() if line.strip()]
        anchors = None
        raw_anchors = b""
        if args.anchor_samples is not None:
            if args.anchor_samples.resolve() == args.out.resolve():
                raise ValueError("choose a new output path; inputs and old runs are never overwritten")
            raw_anchors = args.anchor_samples.read_bytes()
            anchors = [json.loads(line) for line in raw_anchors.decode("utf-8").splitlines() if line.strip()]
        report = run_experiment(samples, eval_split=args.eval_split, min_matches=args.min_matches, events=events,
                                anchor_samples=anchors)
        if anchors is not None:
            report["anchor_samples_sha256"] = hashlib.sha256(raw_anchors).hexdigest()
        report["input_sha256"] = hashlib.sha256(raw).hexdigest()
        if args.events is not None:
            report["events_sha256"] = hashlib.sha256(raw_events).hexdigest()
        report["implementation_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2, allow_nan=False)
        print(f"Wrote {args.out}; {report['evidence_level']}")
        return 0
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"ERROR: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
