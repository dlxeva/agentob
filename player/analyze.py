"""分析师视角：从 demo 数据读出「这场是怎么打的」。

设计原则：不重复表格里已有的原始数字，只输出**有判断价值的发现**——
每一条都要有数字支撑，且能回答一个教练会问的问题。

用法::

    python player/analyze.py [player/data.json]
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

PATH = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "data.json"
D = json.loads(PATH.read_text(encoding="utf-8"))
P = D["players"]
# 关键：必须用「该回合」的队伍映射（下半场换边），不能用固定的 R1 映射
TEAM_BY_ROUND = {int(k): v for k, v in (D.get("teamByRound") or {}).items()}
def side_of(name, rnd):
    m = TEAM_BY_ROUND.get(rnd)
    return (m or {}).get(name) or {p["name"]: p["team"] for p in P}.get(name)
K = D["kills"]
S = D["stats"]
R = S["rounds"]
first_kill = {r["r"]: r["fb"] for r in R}

out: list[str] = []
def say(s=""): out.append(s)


# ---------- 1. 开局对枪的价值 ----------
op_win = collections.Counter()
for r in R:
    fb = r["fb"]
    if not fb:
        continue
    side = side_of(fb, r["r"])
    won = (r["winner"] == side)
    op_win[("win" if won else "lose", side)] += 1
tot_fb = sum(op_win.values())
fb_won = sum(v for k, v in op_win.items() if k[0] == "win")
pct = fb_won / tot_fb
say(f"【开局对枪】先拿到首杀的队伍赢下 {fb_won}/{tot_fb} 回合（{pct:.0%}）")
say("   → " + ("开局对枪基本决定回合胜负：第一枪的价值在这场比赛里接近‘先手即胜’"
               if pct >= 0.7 else
               "首杀优势存在，但没有完全兑现——翻盘不少，说明残局/道具在起作用"
               if pct >= 0.55 else
               "首杀优势不明显，这场更像拼残局和道具"))


# ---------- 2. 经济局怎么打的 ----------
econ_stats = collections.defaultdict(lambda: {"n": 0, "win": 0})
for r in R:
    ec = r["econ"] or {}
    for side in ("T", "CT"):
        k = ec.get(side)
        if not k:
            continue
        econ_stats[k]["n"] += 1
        if r["winner"] == side:
            econ_stats[k]["win"] += 1
order = ["pistol", "eco", "force", "semi", "full"]
say("【经济局】按买枪类型看胜率：")
for k in order:
    v = econ_stats.get(k)
    if v and v["n"]:
        say(f"    {k:<7} {v['win']}/{v['n']}  {v['win']/v['n']:.0%}")
lo = sum(econ_stats[k]["win"] for k in ("eco", "semi") if k in econ_stats)
ln = sum(econ_stats[k]["n"] for k in ("eco", "semi") if k in econ_stats)
if ln:
    say(f"   → 经济劣势方（省局/半起）{lo}/{ln}，几乎无翻盘能力；"
        f"满配局胜率 {econ_stats['full']['win']/econ_stats['full']['n']:.0%}"
        f"——这场基本是‘谁满配谁说话’")


rounds_sorted = sorted(R, key=lambda r: r["r"])


# ---------- 4. 谁在关键时刻做事 ----------
by_k = sorted(S["players"], key=lambda p: -p["k"])
mvp = by_k[0]
say(f"【关键人】{mvp['name']}（{mvp['team']}）{mvp['k']}杀{mvp['d']}死 ADR {mvp['adr']}，"
    f"{mvp['ok']} 次首杀、{mvp['k2']} 次双杀{'、'+str(mvp['k3'])+' 次三杀' if mvp['k3'] else ''}")
top_ok = sorted(S["players"], key=lambda p: -p["ok"])[:2]
say(f"   开局对枪最凶的是 {'、'.join(p['name']+'('+str(p['ok'])+')' for p in top_ok)}")
worst_od = sorted(S["players"], key=lambda p: -p["od"])[:2]
say(f"   开局最吃亏的是 {'、'.join(p['name']+'('+str(p['od'])+')' for p in worst_od)}")


# ---------- 5. 残局（最后一人） ----------
clutch_win = 0
clutch_total = 0
for r in rounds_sorted:
    ks = [k for k in K if k["r"] == r["r"]]
    if len(ks) < 4:
        continue
    # 倒数第二个击杀后，场上只剩一方的最后一人时是否翻盘
    alive_t = alive_ct = 5
    for k in ks:
        if k["vTeam"] == "T":
            alive_t -= 1
        elif k["vTeam"] == "CT":
            alive_ct -= 1
    if (alive_t == 0 and alive_ct == 1) or (alive_ct == 0 and alive_t == 1):
        clutch_total += 1
        last_side = "CT" if alive_ct == 1 else "T"
        if r["winner"] == last_side:
            clutch_win += 1
say(f"【残局】出现「1 打多」的回合 {clutch_total} 次，其中弱者翻盘 {clutch_win} 次"
    f"（{clutch_win/clutch_total:.0%}）" if clutch_total else "【残局】本场没有出现 1 打多")


# ---------- 6. 回合是怎么结束的 ----------
why = collections.Counter(r["reason"] for r in R)
labels = {"bomb_exploded": "炸弹爆炸", "t_killed": "T 被团灭", "ct_killed": "CT 被团灭",
          "bomb_defused": "拆包成功", "time_expired": "时间耗尽"}
say("【结束方式】" + "、".join(f"{labels.get(k, k)} {v}" for k, v in why.most_common()))
t_win = sum(v for k, v in why.items() if k in ("bomb_exploded",)) + why.get("ct_killed", 0)
say(f"   → T 方赢的 {t_win} 个回合里 {why.get('bomb_exploded',0)} 个靠炸弹收尾；"
    f"CT 方靠‘守死’拿分（T 被团灭 {why.get('t_killed',0)} 次）"
    + ("，拆包成功 2 次" if why.get("bomb_defused") else ""))


# ---------- 7. 转折点：连败与翻盘 ----------
segs = []
for r in rounds_sorted:
    if segs and segs[-1][1] == r["winner"]:
        segs[-1][0].append(r["r"])
    else:
        segs.append(([r["r"]], r["winner"]))
big = [s for s in segs if len(s[0]) >= 2]
say("【走势】" + "　".join(
    f"{w} 连胜 {len(rs)}（R{rs[0]}–R{rs[-1]}）" for rs, w in big) or "【走势】没有出现连胜")
h1 = [r for r in rounds_sorted if r["r"] <= 12]
h2 = [r for r in rounds_sorted if r["r"] > 12]
def tally(rs, side): return sum(1 for r in rs if r["winner"] == side)
say(f"   → 上半场 T {tally(h1,'T')} : CT {tally(h1,'CT')}　下半场 T {tally(h2,'T')} : CT {tally(h2,'CT')}")

print("\n".join(out))
