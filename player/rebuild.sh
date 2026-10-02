#!/usr/bin/env bash
# 重建播放器：多 demo + 回合摘要，输出单文件 player/index.html。
#
# 用法：
#   bash player/rebuild.sh                    # 默认 default=liquid-nrg
#   bash player/rebuild.sh --default faceit   # 换默认打开的那场（额外参数透传给 build.py）
#
# 环境变量：
#   FACEIT_JSON   faceit 那场的数据 json 路径（默认临时目录，见下方警告）
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PY="$ROOT/.venv/bin/python"

# ⚠️ 这个路径在临时目录里，闲置 24h 会被清理。要长期用请挪到常驻位置并改这里。
FACEIT_JSON="${FACEIT_JSON:-$HOME/.hermes/cache/scratch/faceit/faceit_player.json}"
LN_DERIVED="$ROOT/data/derived/liquid-vs-nrg-m2-mirage"

echo "== 1/2 生成回合摘要（与 pick_key_rounds.py 共用同一套打分逻辑）=="
PYTHONPATH=src "$PY" tools/analysis-desk/build_summary.py "$LN_DERIVED" -o "$LN_DERIVED"

echo "== 2/2 构建单文件播放器 =="
args=(
  --demo "liquid-nrg=$ROOT/player/data.json"
  --summary "liquid-nrg=$LN_DERIVED/summary.json"
)
if [ -f "$FACEIT_JSON" ]; then
  args+=(--demo "faceit=$FACEIT_JSON")
else
  echo "  ! 找不到 faceit 数据：$FACEIT_JSON"
  echo "    → 只构建 liquid-nrg（页面仍可开，只是少一个 demo）"
fi
PYTHONPATH=src "$PY" player/build.py "${args[@]}" "$@"
echo "== 完成：$ROOT/player/index.html =="
