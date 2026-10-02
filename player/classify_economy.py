"""经济局分类 v0（full / force / eco / semi）——计划识别提案的第一步最小验证。

判据：用 freeze_end 快照（loadout.json 的 inventory + armor + balance）按固定武器价格表算
每队装备价值，再按可机械规则分类。这是启发式 v0，阈值需在预注册里冻结；只做分类输出，
不改任何引擎/默认行为。
"""
from __future__ import annotations

import json
from pathlib import Path

DERIVED = Path("data/derived/liquid-vs-nrg-m2-mirage")
LOADOUT = DERIVED / "loadout.json"

# CS2 武器价格（美元，固定表）。刀/皮肤不计价。
WEAPON_PRICE = {
    # 步枪
    "ak-47": 2700, "m4a4": 3100, "m4a1-s": 2900, "famas": 2050, "galil": 1800,
    "aug": 3300, "sg 553": 3000, "sg553": 3000,
    # 狙击
    "awp": 4750, "ssg 08": 1700, "scout": 1700, "scar-20": 5000, "g3sg1": 5000,
    # SMG
    "mp9": 1250, "mp7": 1500, "mp5-sd": 1500, "ump-45": 1200, "p90": 2350,
    "pp-bizon": 1400, "mac-10": 1050,
    # 霰弹
    "nova": 1050, "xm1014": 2000, "mag-7": 1300, "sawed-off": 1100,
    # 重武
    "m249": 5200, "negev": 1700,
    # 手枪
    "glock-18": 200, "usp-s": 200, "p2000": 200, "p250": 300, "desert eagle": 700,
    "dual berettas": 400, "five-seven": 500, "tec-9": 500, "cz75-auto": 500, "r8 revolver": 600,
    # 道具
    "smoke": 300, "flashbang": 200, "he grenade": 300, "molotov": 400, "incendiary": 600, "decoy": 50,
}
ARMOR = 650   # 保守：armor_value 只有 0/100，无法区分半甲(650)/全甲(1000)，统一按 650
DEFUSER = 400

LONG_GUNS = ("ak", "m4", "famas", "galil", "aug", "sg", "awp", "ssg", "scout", "scar", "g3sg1",
             "mp", "p90", "bizon", "mac-10", "nova", "xm1014", "mag-7", "sawed", "m249", "negev")


def norm(name: str) -> str:
    s = name.lower().strip()
    for a, b in (("high explosive grenade", "he grenade"), ("galil ar", "galil"),
                 ("m4a1-s", "m4a1-s"), ("m4a4", "m4a4")):
        s = s.replace(a, b)
    return s


def weapon_price(name: str) -> int:
    n = norm(name)
    for key, price in WEAPON_PRICE.items():
        if key in n:
            return price
    return 0


def is_long_gun(name: str) -> bool:
    n = norm(name)
    return any(k in n for k in LONG_GUNS)


def classify_team(n_long, n_armor, avg_bal):
    """v0 规则（阈值固定，待预注册冻结）。pistol 在回合级判定（双方都无长枪）。"""
    if n_long == 0:
        return "force" if n_armor >= 3 else "eco"        # 买甲+手枪强起 vs 纯省
    if n_long >= 4 and n_armor >= 4:
        return "full"
    if avg_bal < 1500:
        return "force"                                   # 买了长枪但没买满，钱见底 → 强起
    return "semi"                                        # 其余 → 半起/bonus


def main() -> int:
    loadout = json.loads(LOADOUT.read_text(encoding="utf-8"))
    rows = []
    for rnd in sorted(loadout, key=int):
        players = loadout[rnd]
        teams = {"T": [], "CT": []}
        for name, d in players.items():
            inv = [w for w in d["weapons"] if "knife" not in w.lower()
                   and "bayonet" not in w.lower() and "karambit" not in w.lower()
                   and "c4" not in w.lower()]
            equip = sum(weapon_price(w) for w in inv) + (ARMOR if d["armor"] > 0 else 0) + (DEFUSER if d["defuser"] else 0)
            n_long = sum(1 for w in inv if is_long_gun(w))
            teams[d["team"]].append({"name": name, "equip": equip, "bal": d["balance"],
                                     "long": n_long, "armor": d["armor"] > 0, "inv": inv})
        out = {}
        for team in ("T", "CT"):
            ps = teams[team]
            n_long = sum(p["long"] for p in ps)
            n_armor = sum(p["armor"] for p in ps)
            avg_bal = sum(p["bal"] for p in ps) / len(ps)
            avg_equip = sum(p["equip"] for p in ps) / len(ps)
            out[team] = {"kind": "", "n_long": n_long, "n_armor": n_armor,
                         "avg_bal": round(avg_bal), "avg_equip": round(avg_equip)}
        # 回合级 pistol 判定：双方都无长枪（半场手枪局）
        if out["T"]["n_long"] == 0 and out["CT"]["n_long"] == 0:
            out["T"]["kind"] = out["CT"]["kind"] = "pistol"
        else:
            for team in ("T", "CT"):
                out[team]["kind"] = classify_team(out[team]["n_long"], out[team]["n_armor"],
                                                  out[team]["avg_bal"])
        rows.append((int(rnd), out))
    # 输出 JSON 供播放器内联
    econ = {str(rnd): {"T": out["T"]["kind"], "CT": out["CT"]["kind"]} for rnd, out in rows}
    (Path(__file__).resolve().parent / "economy.json").write_text(
        json.dumps(econ, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{'R':>3} | {'T 类型':^8} {'长/甲':>5} {'$':>5} | {'CT 类型':^8} {'长/甲':>5} {'$':>5}")
    print("-" * 62)
    for rnd, out in rows:
        t, ct = out["T"], out["CT"]
        print(f"{rnd:>3} | {t['kind']:^8} {str(t['n_long'])+'/'+str(t['n_armor']):>5} {t['avg_bal']:>5} | "
              f"{ct['kind']:^8} {str(ct['n_long'])+'/'+str(ct['n_armor']):>5} {ct['avg_bal']:>5}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
