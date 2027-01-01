"""Causal per-player features for short-horizon kill involvement.

One snapshot and its event delta go in, one row per living player comes out. The
same code feeds offline training and the live stream, so the two cannot drift.
Every value comes from packets already accepted. There is no lookahead argument.
"""
import math

import numpy as np

from agentob.window_stream import RATE, STEP

HISTORY = 8  # kept snapshots, 4 seconds
CAP = 20.0  # seconds, "long ago or never"
_RIFLE = {"ak47", "m4a1s", "m4a1silencer", "m4a4", "m4a1", "galilar", "famas", "aug", "sg553", "sg556"}
_SNIPER = {"awp", "ssg08", "scar20", "g3sg1"}
_SMG = {"mac10", "mp9", "mp7", "mp5sd", "ump45", "p90", "ppbizon", "bizon", "nova", "xm1014", "mag7",
        "sawedoff", "negev", "m249"}
_PISTOL = {"glock", "glock18", "usps", "uspsilencer", "p2000", "hkp2000", "p250", "deserteagle", "deagle",
           "fiveseven", "tec9", "cz75auto", "cz75a", "dualberettas", "elite", "r8revolver", "revolver"}
_THROW = {"smokegrenade", "flashbang", "highexplosivegrenade", "hegrenade", "molotov", "incendiarygrenade",
          "incgrenade", "decoygrenade", "decoy"}

PAIR = ("dist", "dz", "aim", "aimed_at", "closing", "enemy_gun", "enemy_fire_age", "enemy_speed", "enemy_hp")
FEATURES = (
    "hp", "armor", "is_t", "gun", "speed", "turn", "move1", "move2", "move4",
    "fire_age", "deal_age", "take_age", "throw_age", "kill_age", "taken2", "dealt2",
    *(f"near_{n}" for n in PAIR), *(f"duel_{n}" for n in PAIR),
    "second_dist", "within800", "within1500", "min_aim", "min_aimed_at", "ahead_dist",
    "mate_dist", "mate_fire_age", "mates_within800",
    "near_dist_rank", "duel_rank", "any_fire_age", "any_hurt_age", "any_kill_age",
    "alive_own", "alive_enemy", "round_time", "bomb_age",
)


def _token(weapon):
    return "".join(c for c in str(weapon or "").lower().removeprefix("weapon_") if c.isalnum())


def weapon_class(weapon):
    """0 knife, C4 or unknown, 1 thrown utility, 2 pistol, 3 SMG or heavy, 4 rifle, 5 sniper."""
    name = _token(weapon)
    for value, names in ((4, _RIFLE), (5, _SNIPER), (3, _SMG), (2, _PISTOL), (1, _THROW)):
        if name in names:
            return value
    return 0


def _pick(row, *names):
    for name in names:
        value = row.get(name)
        if value is not None:
            return value
    return None


def _num(value, default=math.nan):
    return default if value is None else float(value)


class KillFeatures:
    """Feed packets in order. accept() returns (names, matrix) for living players."""

    def __init__(self):
        self.round = None
        self._clear()

    def _clear(self):
        self.past = []  # (tick, {name: (x, y, yaw)})
        self.fire, self.deal, self.take, self.throw, self.kill = {}, {}, {}, {}, {}
        self.damage = []  # (tick, attacker, victim, amount)
        self.start = self.bomb = None

    def _event(self, e):
        kind, tick = e["event_name"], e["tick"]
        if kind in ("round_start", "round_freeze_end"):
            if kind == "round_start":
                self._clear()
            self.start = tick
        elif kind == "weapon_fire":
            cls = weapon_class(e.get("weapon"))
            if cls >= 2:
                self.fire[e.get("user_name")] = tick
            elif cls == 1:
                self.throw[e.get("user_name")] = tick
        elif kind == "player_hurt":
            a, v = e.get("attacker_name"), e.get("user_name")
            self.take[v] = tick
            if a is not None and a != v:
                self.deal[a] = tick
            self.damage.append((tick, a, v, float(e.get("dmg_health") or 0)))
        elif kind == "player_death":
            self.kill[e.get("attacker_name")] = tick
        elif kind == "bomb_planted":
            self.bomb = tick

    def accept(self, tick, players, events):
        for e in events:
            self._event(e)
        rows = {}
        for r in players:
            if r["tick"] == tick:
                name = r.get("player_id") or r.get("name")
                rows[name] = r
        rnd = next((r.get("round") for r in rows.values()), None)
        if rnd is not None and rnd != self.round:
            if self.round is not None and not any(e["event_name"] == "round_start" for e in events):
                self._clear()
            self.round = rnd
        names = sorted(n for n, r in rows.items()
                       if (_pick(r, "health") or 0) > 0 and r.get("is_alive") is not False)
        if not names:
            self.past = []
            return [], np.zeros((0, len(FEATURES)))
        x = self._matrix(tick, names, [rows[n] for n in names])
        self.past = self.past[-HISTORY:]
        return names, x

    def _ages(self, table, names, tick):
        return np.array([min(CAP, (tick - table[n]) / RATE) if n in table else CAP for n in names])

    def _matrix(self, tick, names, rows):
        n = len(names)
        pos = np.array([[_num(_pick(r, k, k.lower())) for k in "XYZ"] for r in rows])
        yaw = np.array([_num(r.get("yaw")) for r in rows])
        pitch = np.array([_num(r.get("pitch")) for r in rows])
        side = np.array([str(_pick(r, "team", "team_name")).upper()[0] == "T" for r in rows])
        hp = np.array([_num(r.get("health")) for r in rows])
        gun = np.array([weapon_class(_pick(r, "weapon", "active_weapon_name")) for r in rows], float)
        armor = np.array([_num(_pick(r, "armor", "armor_value")) for r in rows])
        self.past.append((tick, {m: (pos[i, 0], pos[i, 1], yaw[i]) for i, m in enumerate(names)}))

        def back(steps):
            """Displacement since an exact earlier snapshot, else NaN."""
            want = tick - steps * STEP
            old = next((s for t, s in self.past if t == want), {})
            gone = np.array([old.get(m, (math.nan,) * 3) for m in names])
            return pos[:, :2] - gone[:, :2], np.abs((yaw - gone[:, 2] + 180) % 360 - 180)
        step1, turn = back(1)
        vel = step1 * (RATE / STEP)
        speed = np.hypot(*vel.T)
        moved = [np.hypot(*back(k)[0].T) for k in (2, 4, 8)]

        fire = self._ages(self.fire, names, tick)
        self.damage = [d for d in self.damage if d[0] > tick - 2 * RATE]
        taken = np.array([sum(d[3] for d in self.damage if d[2] == m) for m in names])
        dealt = np.array([sum(d[3] for d in self.damage if d[1] == m and d[2] != m) for m in names])

        delta = pos[None] - pos[:, None]  # [i, j] points from i to j
        flat = np.hypot(delta[..., 0], delta[..., 1])
        dist = np.sqrt(flat ** 2 + delta[..., 2] ** 2)
        want_yaw = np.degrees(np.arctan2(delta[..., 1], delta[..., 0]))
        want_pitch = -np.degrees(np.arctan2(delta[..., 2], flat))
        aim = np.hypot(np.abs((want_yaw - yaw[:, None] + 180) % 360 - 180), want_pitch - pitch[:, None])
        v0 = np.nan_to_num(vel)
        rel = v0[None] - v0[:, None]
        closing = -(rel * delta[..., :2]).sum(-1) / np.maximum(dist, 1)
        ahead = np.sqrt(((delta[..., :2] + rel) ** 2).sum(-1) + delta[..., 2] ** 2)
        enemy = side[:, None] != side[None]
        mate = ~enemy & ~np.eye(n, dtype=bool)
        big = 9999.0
        foe = np.where(enemy, dist, np.inf)
        # A duel needs distance and at least one side looking at the other.
        duel_cost = np.where(enemy, dist / 1000 + np.minimum(aim, aim.T) / 30 + np.maximum(aim, aim.T) / 120, np.inf)
        duel_cost = np.where(np.isnan(duel_cost), foe / 1000, duel_cost)
        has = enemy.any(1)
        idx = np.arange(n)

        def pair(j):
            cols = np.stack([dist[idx, j], delta[idx, j, 2], aim[idx, j], aim[j, idx], closing[idx, j],
                             gun[j], fire[j], speed[j], hp[j]], 1)
            cols[~has] = math.nan
            return cols
        near_j, duel_j = foe.argmin(1), duel_cost.argmin(1)
        order = np.sort(foe, 1)
        second = np.minimum(order[:, 1], big) if n > 1 else np.full(n, big)
        nearest = np.minimum(order[:, 0], big)
        masked_aim = np.where(enemy & (dist < 3000), aim, 180.0)
        mates = np.where(mate, dist, np.inf)
        mate_j = mates.argmin(1)
        mate_d = np.minimum(mates.min(1), big)
        best = np.minimum(duel_cost.min(1), 99)

        def since(table):
            return min([CAP, *((tick - t) / RATE for t in table.values())])
        age = lambda t: CAP * 10 if t is None else min(CAP * 10, (tick - t) / RATE)  # noqa: E731
        own = np.array([(side == s).sum() for s in side])
        cols = [hp, armor, side, gun, speed, turn, *moved, fire, self._ages(self.deal, names, tick),
                self._ages(self.take, names, tick), self._ages(self.throw, names, tick),
                self._ages(self.kill, names, tick), taken, dealt, *pair(near_j).T, *pair(duel_j).T,
                second, (foe < 800).sum(1), (foe < 1500).sum(1), masked_aim.min(1),
                np.where(enemy & (dist < 3000), aim.T, 180.0).min(1),
                np.minimum(np.where(enemy, ahead, np.inf).min(1), big),
                mate_d, np.where(mate_d < big, fire[mate_j], CAP), (mates < 800).sum(1),
                (nearest[:, None] > nearest[None]).sum(1), (best[:, None] > best[None]).sum(1),
                np.full(n, since(self.fire)), np.full(n, since(self.take)), np.full(n, since(self.kill)),
                own, n - own, np.full(n, age(self.start)),
                np.full(n, CAP * 10 if self.bomb is None else age(self.bomb))]
        return np.stack([np.asarray(c, float) for c in cols], 1)
