#!/usr/bin/env python
"""留出集验收 —— 只验收开发集已选定的一个方案（不在留出集上挑方案）。

协议（docs/ab-closure-v0.md §1/§3）：
  - 开发集选定方案、冻结参数之后，才用新留出比赛验收
  - 留出集上不反复挑方案；收益不确定就写"尚未证实"
  - 每组从开局独立运行完整导播时序（不用旧决策记录做动作替换）

验收对象：`rank28` = contact_rank_override 2.8（approaching_contact 优先级 5 → 2.8，
压过 local_anchor 的 3）。这是开发集上唯一在 validation / train 两个 split 都 +4 的改动。

对照：`orig`（不加任何 flag，逐字复现旧行为）。

用法：
  python holdout_verify.py            # 跑全部留出场
  python holdout_verify.py --limit 3  # 先试跑 3 场
"""
import json
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CORPUS = Path("/Volumes/ORICO/Projects/agentob-corpus")
VENV = REPO / ".venv/bin/python"
RUNNER = REPO / "tools/tree-b-attribution/ab_runner.py"

# 只跑两档：原样 与 开发集选定方案。不做其它扫描。
CFGS = {
    "orig": [],
    "rank28": ["--contact-rank", "2.8"],
}

LIMIT = None
if "--limit" in sys.argv:
    LIMIT = int(sys.argv[sys.argv.index("--limit") + 1])


def main() -> int:
    hold = json.loads((CORPUS / "hf-holdout-v2.json").read_text())
    names = [f"hltv{x['hltv_demo_id']}" for x in hold]
    if LIMIT:
        names = names[:LIMIT]

    todo = [n for n in names if (CORPUS / "derived-v2" / n / "parse_meta.json").exists()]
    print(f"留出集 {len(names)} 场，已解析 {len(todo)} 场 × {len(CFGS)} 配置", flush=True)

    for cfg, extra in CFGS.items():
        t0 = time.time()
        done = skip = 0
        for name in todo:
            d = CORPUS / "derived-v2" / name
            out = d / f"ab-holdout-{cfg}"
            if (out / "arms_summary.json").exists():
                skip += 1
                continue
            r = subprocess.run(
                [str(VENV), str(RUNNER),
                 "--derived", str(d), "--out", str(out), "--match-id", name,
                 "--every-n-ticks", "16", "--arms", "baseline", *extra],
                cwd=REPO, capture_output=True, text=True,
                env={"PYTHONPATH": str(REPO / "src"),
                     "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
            )
            if r.returncode != 0:
                print(f"  ! {name} {cfg} rc={r.returncode} {r.stderr[-200:]}", flush=True)
            else:
                done += 1
        print(f"{cfg}: 新跑 {done} 场，跳过已完成 {skip} 场，用时 {time.time()-t0:.0f}s", flush=True)
    print("DONE", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
