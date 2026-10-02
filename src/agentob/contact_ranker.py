"""Opt-in learned ranking for approaching-contact pairs (flag OFF by default).

``--contact-ranker=distance`` (default) leaves the director byte-identical:
nothing in this module runs. ``--contact-ranker=pair_gbdt_v3a`` scores each
T–CT pair that already passed the ``CONTACT_DISTANCE`` gate with the offline
v3 variant (a) model (GBDT, no damage features; see
``models/contact_ranker_pair_gbdt_v3a.md``) and orders the Top-K contact set
by that score instead of nearest-first.

Causality: every feature comes from the ``GameState`` at T. Velocity uses
``meta['lookback_positions']`` (alive positions at exactly frame − 32 ticks),
which ``StateBuilder(lookback_ticks=32)`` adds only when the ranker is on.
View angles are the players' yaw/pitch at T. Zones use the train-fitted
zone fill bundled in the artifact. No damage / event history is used.

The artifact is a pickle and is not committed. ``load_contact_ranker``
checks its sha256 against the committed model card before unpickling.
This module must stay importable without scikit-learn when the flag is off.
"""

from __future__ import annotations

import hashlib
import json
import math
import pickle
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from agentob.mirage_zones import check_zone_fill, label_zone_v1
from agentob.models import GameState, Player

DISTANCE_RANKER = "distance"
PAIR_GBDT_V3A = "pair_gbdt_v3a"
CONTACT_RANKERS = (DISTANCE_RANKER, PAIR_GBDT_V3A)
LOOKBACK_TICKS = 32
FACING_DEG = 30.0
LOS_PROXY_MAX_UNITS = 1500.0
TIME_BUCKET_S = 10.0
MODEL_CARD = Path(__file__).resolve().parents[2] / "models" / "contact_ranker_pair_gbdt_v3a.card.json"
CALIBRATION = Path(__file__).resolve().parents[2] / "models" / "contact_ranker_pair_gbdt_v3a.calibration.json"
# v5 policies (each OFF unless named): A ladder, B margin, C both.
CONTACT_POLICIES = ("off", "ladder", "margin", "ladder_margin")

# Copy of the offline weapon bucket (parity-tested in tests/test_contact_ranker.py).
_WEAPON_NAMES: dict[str, set[str]] = {
    "sniper": {"awp", "ssg08", "scar20", "g3sg1"},
    "rifle": {"ak47", "m4a1", "m4a1silencer", "m4a4", "famas", "galilar", "aug", "sg556", "sg553"},
    "smg": {"mp9", "mac10", "mp7", "mp5sd", "ump45", "p90", "bizon"},
    "shotgun": {"nova", "xm1014", "mag7", "sawedoff"},
    "heavy": {"m249", "negev"},
    "pistol": {"deagle", "elite", "fiveseven", "glock", "hkp2000", "p250", "tec9", "uspsilencer", "cz75a", "revolver"},
    "grenade": {"hegrenade", "flashbang", "smokegrenade", "molotov", "incgrenade", "decoy"},
    "c4": {"c4"},
}
_WEAPON_ALIASES = {
    "m4a1s": "m4a1silencer", "usps": "uspsilencer", "glock18": "glock", "deserteagle": "deagle",
    "galil": "galilar", "galilar": "galilar", "p2000": "hkp2000", "ppbizon": "bizon", "cz75auto": "cz75a",
    "r8revolver": "revolver", "dualberettas": "elite", "incendiarygrenade": "incgrenade",
    "decoygrenade": "decoy", "highexplosivegrenade": "hegrenade",
}


def weapon_bucket(name: str | None) -> str | None:
    """Coarse weapon bucket; None if the weapon field is missing."""
    if name is None:
        return None
    key = str(name).strip().lower()
    if not key:
        return None
    if key.startswith("weapon_"):
        key = key[len("weapon_"):]
    key = key.replace("-", "").replace(" ", "").replace("_", "")
    if "knife" in key or "bayonet" in key or key in {"karambit", "shadowdaggers"} or key.endswith("daggers"):
        return "knife"
    if key in {"c4explosive"}:
        return "c4"
    key = _WEAPON_ALIASES.get(key, key)
    for label, names in _WEAPON_NAMES.items():
        if key in names:
            return label
    return "unknown"


def _view_offsets(yaw: float | None, pitch: float | None, a: Sequence[float], b: Sequence[float]
                  ) -> tuple[float | None, float | None]:
    if a[0] == b[0] and a[1] == b[1]:
        return None, None
    bearing = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
    yaw_off = None if yaw is None else abs(((yaw - bearing + 180.0) % 360.0) - 180.0)
    need = -math.degrees(math.atan2(b[2] - a[2], math.hypot(b[0] - a[0], b[1] - a[1])))
    pitch_off = None if pitch is None else abs(pitch - need)
    return yaw_off, pitch_off


def _finite(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _velocity(player: Player, state: GameState) -> tuple[float, float, float] | None:
    """(pos at T − pos at T−32) / (32 / tick_rate); None without the lookback frame."""
    lookback = state.meta.get("lookback_positions")
    if not isinstance(lookback, dict):
        return None
    prev = lookback.get(player.id)
    if prev is None:
        return None
    rate = float(state.meta.get("tick_rate") or 64.0)
    dt = int(state.meta.get("lookback_ticks", LOOKBACK_TICKS)) / rate
    return ((player.x - prev[0]) / dt, (player.y - prev[1]) / dt, (player.z - prev[2]) / dt)


def pair_features(state: GameState, t: Player, ct: Player, zone_fill: dict[str, Any]) -> dict[str, Any]:
    """Raw causal pair features at T (same definitions as the offline v3 pair table)."""
    a, b = (t.x, t.y, t.z), (ct.x, ct.y, ct.z)
    va, vb = _velocity(t, state), _velocity(ct, state)
    closing = None
    if va is not None and vb is not None:
        r = [b[i] - a[i] for i in range(3)]
        norm = math.sqrt(sum(x * x for x in r))
        if norm > 0:
            closing = -sum(r[i] * (vb[i] - va[i]) for i in range(3)) / norm
    t_yaw, t_pitch = _view_offsets(_finite(t.yaw), _finite(t.pitch), a, b)
    ct_yaw, ct_pitch = _view_offsets(_finite(ct.yaw), _finite(ct.pitch), b, a)
    mutual = None if t_yaw is None or ct_yaw is None else int(t_yaw < FACING_DEG and ct_yaw < FACING_DEG)
    los = None if mutual is None else int(bool(mutual) and math.dist(a, b) < LOS_PROXY_MAX_UNITS)
    rate = float(state.meta.get("tick_rate") or 64.0)
    since = state.meta.get("since_freeze_end")
    elapsed = max(0.0, float(since) / rate) if since is not None else 0.0
    n_t = len(state.alive_players("T"))
    n_ct = len(state.alive_players("CT"))
    return {
        "distance_units": math.dist(a, b), "dz_units": abs(a[2] - b[2]),
        "closing_speed": closing,
        "t_speed": None if va is None else math.hypot(va[0], va[1]),
        "ct_speed": None if vb is None else math.hypot(vb[0], vb[1]),
        "t_yaw_off": t_yaw, "ct_yaw_off": ct_yaw, "t_pitch_off": t_pitch, "ct_pitch_off": ct_pitch,
        "mutual_facing_30": mutual, "los_proxy": los,
        "n_t": n_t, "n_ct": n_ct,
        "time_bucket": float(min(int(elapsed // TIME_BUCKET_S), 15)),
        "t_weapon": weapon_bucket(t.weapon) or "unknown", "ct_weapon": weapon_bucket(ct.weapon) or "unknown",
        "phase": state.phase or "live",
        "t_zone": label_zone_v1(t.x, t.y, t.z, zone_fill) or "unknown",
        "ct_zone": label_zone_v1(ct.x, ct.y, ct.z, zone_fill) or "unknown",
    }


def design_row(raw: dict[str, Any], spec: dict[str, Any]) -> list[float]:
    """Numeric block (scaled + missing flags) then categorical codes (NaN if unseen)."""
    d = raw.get("distance_units")
    miss = d is None
    d = float(spec["dist_fill"]) if miss else float(d)
    values: dict[str, float] = {"distance_k": d / 1000.0, "log_distance": math.log1p(d), "distance_missing": float(miss)}
    dz = raw.get("dz_units")
    values["dz"], values["dz_missing"] = (0.0, 1.0) if dz is None else (float(dz) / 100.0, 0.0)
    values["alive_t"], values["alive_ct"] = float(raw["n_t"]), float(raw["n_ct"])
    values["time_bucket"] = float(raw["time_bucket"])
    for c, (scale, fill) in spec["move_scale"].items():
        v = raw.get(c)
        values[c] = (fill / scale if scale else 0.0) if v is None else float(v) / scale
        values[c + "_missing"] = float(v is None)
    row = [values[n] for n in spec["numeric"]]
    for c in spec["categorical"]:
        code = spec["vocab"][c].get(raw[c])
        row.append(float("nan") if code is None else float(code))
    return row


@dataclass
class ContactRanker:
    name: str
    model: Any
    spec: dict[str, Any]
    sha256: str
    calibration_x: list[float] | None = None
    calibration_y: list[float] | None = None

    def calibrate(self, p: float) -> float:
        """Train-OOF isotonic map (linear between knots, clipped), as sklearn's predict."""
        if self.calibration_x is None or self.calibration_y is None:
            raise RuntimeError("contact policy needs a calibration (load_calibration)")
        xs, ys = self.calibration_x, self.calibration_y
        if p <= xs[0]:
            return float(ys[0])
        if p >= xs[-1]:
            return float(ys[-1])
        import bisect

        i = bisect.bisect_right(xs, p)
        x0, x1, y0, y1 = xs[i - 1], xs[i], ys[i - 1], ys[i]
        return float(y0 if x1 == x0 else y0 + (y1 - y0) * (p - x0) / (x1 - x0))

    def score_pairs(self, state: GameState, pairs: Sequence[tuple[Player, Player]]) -> list[float]:
        if not pairs:
            return []
        import numpy as np

        rows = [design_row(pair_features(state, t, ct, self.spec["zone_fill"]), self.spec) for t, ct in pairs]
        return [float(p) for p in self.model.predict_proba(np.asarray(rows, dtype=float))[:, 1]]


_REGISTRY: dict[str, ContactRanker] = {}


def register(ranker: ContactRanker) -> None:
    _REGISTRY[ranker.name] = ranker


def unregister(name: str) -> None:
    _REGISTRY.pop(name, None)


def ranker_for(state: GameState) -> ContactRanker | None:
    """The ranker named in ``state.meta['contact_ranker']``; None for the default."""
    name = state.meta.get("contact_ranker")
    if name in (None, DISTANCE_RANKER):
        return None
    ranker = _REGISTRY.get(str(name))
    if ranker is None:
        raise RuntimeError(f"contact ranker {name!r} requested but not loaded (load_contact_ranker)")
    return ranker


def card() -> dict[str, Any]:
    return json.loads(MODEL_CARD.read_text(encoding="utf-8"))


def load_contact_ranker(path: str | Path, *, expected_sha256: str | None = None) -> ContactRanker:
    """Verify the artifact hash against the model card, then unpickle and register it."""
    path = Path(path)
    blob = path.read_bytes()
    sha = hashlib.sha256(blob).hexdigest()
    want = expected_sha256 or card()["artifact_sha256"]
    if sha != want:
        raise ValueError(f"contact ranker artifact sha256 {sha} != model card {want}; refusing to unpickle")
    payload = pickle.loads(blob)  # noqa: S301 - hash-pinned local artifact only
    if payload.get("name") != PAIR_GBDT_V3A or payload.get("format_version") != 1:
        raise ValueError("unexpected contact ranker artifact")
    check_zone_fill(payload["zone_fill"])
    spec = {k: payload[k] for k in ("numeric", "categorical", "vocab", "dist_fill", "move_scale", "zone_fill")}
    if int(payload.get("lookback_ticks", LOOKBACK_TICKS)) != LOOKBACK_TICKS:
        raise ValueError("artifact lookback differs from the live lookback")
    ranker = ContactRanker(name=PAIR_GBDT_V3A, model=payload["model"], spec=spec, sha256=sha)
    register(ranker)
    return ranker


def load_calibration(path: str | Path | None = None, *, ranker: ContactRanker | None = None) -> dict[str, Any]:
    """Attach the train-OOF isotonic calibration to the loaded ranker; return the calibration doc."""
    doc = json.loads(Path(path or CALIBRATION).read_text(encoding="utf-8"))
    target = ranker or _REGISTRY.get(PAIR_GBDT_V3A)
    if target is None:
        raise RuntimeError("load the contact ranker before its calibration")
    target.calibration_x = [float(v) for v in doc["isotonic_x"]]
    target.calibration_y = [float(v) for v in doc["isotonic_y"]]
    return doc


def policy_taus(policy: str, doc: dict[str, Any], *, ladder_tau: float | None = None,
                margin_tau: float | None = None) -> dict[str, float | None]:
    """Thresholds for a policy: explicit overrides (research runs) else the train-selected values."""
    if policy not in CONTACT_POLICIES:
        raise ValueError(f"unknown contact policy {policy!r}")
    selected = doc.get("selected") or {}
    use_ladder = policy in ("ladder", "ladder_margin")
    use_margin = policy in ("margin", "ladder_margin")
    lt = ladder_tau if ladder_tau is not None else selected.get("ladder_tau")
    mt = margin_tau if margin_tau is not None else selected.get("margin_tau")
    if (use_ladder and lt is None) or (use_margin and mt is None):
        raise ValueError("policy threshold missing: no train-selected value and no override")
    return {"ladder_tau": float(lt) if use_ladder else None, "margin_tau": float(mt) if use_margin else None}
