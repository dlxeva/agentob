# 默认输出历史快照

`golden.json` 保留原 f94eb1e 的 glibc 环境快照。`golden.darwin-arm64.json` 是同一历史源码在原生 macOS arm64 上的固定快照。测试只按 `platform.system()` / `platform.machine()` 选择文件，继续严格比较全部 7 项 SHA-256 与字节数；不会按当前输出挑选能通过的快照。其他平台继续使用原文件，新环境产生差异时测试会失败。

## 来源与复现

- 历史运行代码：`f94eb1ee99b2e442b5cf0c5304f1171373a5164d` 的 `src/`、`tests/` 与 Liquid–NRG R1 fixture。
- 快照驱动脚本：`0106612c83dd81106b8df78ba72c3f471e2bdfd8:tests/default_output_golden.py`，SHA-256 `802de4ee9a612a1058757f0425ccb8dde55f26ec6d854ffdd6e4c42337e9102e`。该脚本在 f94eb1e 尚不存在；隔离重跑时从此提交复制，脚本运行的模块全部来自 f94eb1e。
- Mac 环境：macOS 26.5 arm64，CPython 3.11.15，Pydantic 2.13.5，Polars 1.44.2；生成日期 2026-10-03。
- 在 ORICO 临时目录解包历史源码后，完整 7 项原始 JSON 与当前代码输出逐字节一致（`cmp`），新 Mac 快照仅由历史源码输出生成。

在独立临时目录复现（使用项目已有 Python 环境，无远程模型）：

```sh
mkdir -p "$baseline_dir"
git archive f94eb1e src tests data/fixtures/liquid-nrg-mirage-r1 | tar -x -C "$baseline_dir"
git show 0106612:tests/default_output_golden.py > "$baseline_dir/tests/default_output_golden.py"
mkdir -p "$baseline_dir/tests/fixtures/default_output_golden"
PYTHONPATH="$baseline_dir/src" /absolute/path/to/agentob/.venv/bin/python "$baseline_dir/tests/default_output_golden.py" --write
```

请将 `baseline_dir` 设为挂载后的 ORICO 临时目录。生成文件用于核对固定快照，不应直接覆盖当前快照。

## 根因证据

glibc 与 Apple libm 的 `atan2` 结果存在末位差异。诊断中下载 glibc 2.39 官方源码 `sysdeps/ieee754/dbl-64/e_atan2.c` 及其表/头文件，在临时目录用 Clang `-O2 -ffp-contract=off` 编译，替换本轮运行的 `math.atan2` 后，7 项 SHA-256 和字节数全部精确恢复原 `golden.json`。此替换只用于诊断，产品代码和测试均使用原生 libm。

源码：[glibc 2.39 e_atan2.c](https://github.com/bminor/glibc/blob/release/2.39/master/sysdeps/ieee754/dbl-64/e_atan2.c)，SHA-256 `d0dcea030cfa9054d5daeecd19531bc18ee33fa93714b28bae4dca474d290463`。诊断文件保存在 `/Volumes/ORICO/Transfer/agentob-golden-diagnosis-20261003/`；运行测试不依赖该目录、网络或编译器。

所有结构差异仅在 frame index 66、tick 2176，ct3 对 t1 的朝向读取上：

| 字段值 | macOS arm64 | glibc 2.39 |
| --- | --- | --- |
| POV nearest_facing | 0.890356757660948 | 0.8903567576609478 |
| approaching_contact expression | 0.6821188275768768 | 0.6821188275768767 |
| local_anchor expression / score / decision confidence | 0.9487854942435435 | 0.9487854942435434 |

`synthetic_candidates` 中 5 个浮点字段、`synthetic_rule` 中 9 个派生/重复浮点字段受影响；字节数分别相差 2 和 3。该帧两边均 `SWITCH` 至 ct3。候选类型、顺序、玩家、镜头动作、解释文本及其他所有帧/输出完整相同。两份快照均保留这些浮点末位，任何平台内输出改变仍会触发严格 hash 失败。
