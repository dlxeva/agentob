# tools/real-mirage-corpus

这些是 real Mirage v0–v5 实验用过的语料脚本和评测脚本，原本放在本地语料目录里，没有提交。复制到这里时只做了一件事：把机器上的绝对路径换成环境变量。逻辑没有改，也没有重新整理。它们是研究脚本，不属于 `agentob` 包，测试也不覆盖。

```bash
export AGENTOB_REPO=/path/to/agentob          # 默认：本目录往上两级
export AGENTOB_CORPUS=/path/to/corpus          # 数据和输出根目录（原来是 /workspace/agentob-corpus）；Python 脚本默认用 "."
export PYTHON=$AGENTOB_REPO/.venv/bin/python   # .sh 脚本用它
cd "$AGENTOB_CORPUS"                            # 下载、选择、解析、manifest 这几个脚本用相对路径，需要在这里运行
```

依赖：`pip install -e "$AGENTOB_REPO[research,demo]"`（v5 用的是 Python 3.13.5、scikit-learn 1.9.1、numpy 2.5.3、polars 1.44.2）。下载另外需要 `curl_cffi` 和 `huggingface_hub`。

**跑重任务前务必设置**：`POLARS_MAX_THREADS=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1`，然后用 xargs 开多进程。在 8 核机器上不设的话，harness 会慢大约 10 倍。

| 脚本 | 原名 | 作用 |
| --- | --- | --- |
| `hltv_get.py`、`dl_hltv_demo.py` | `hltv.py`、`dl.py` | 用 curl_cffi 模拟浏览器指纹抓 HLTV 页面和 `/download/demo/<id>`（.rar 文件）。HLTV 现在会被 Cloudflare 拦（403 "Just a moment"）。 |
| `hf_select.py` | 同 | **冻结的 v2 选择规则**：HF `blanchon/cs2_dataset_demo` 元数据中 `map_name=de_mirage`、`stars>=1`，按 `match_date` 取最近 30 张；前 20 张做 train，后 10 张做 validation。输出 `hf-selection-v2.json`。 |
| `hf_dl.py` | 同 | 按选择结果下载 .dem 和 meta，存到 `hf/blanchon/`。 |
| `parse_v2.py` | 同 | 用 `parse_demo --tick-stride 32 --anchor-horizons 3 --anchor-tick-rate 64 --anchor-lookback-ticks 32` 解析，输出到 `derived-v2/<name>/`，并写入 `sha256.txt`。 |
| `build_manifest_v2.py` | 同 | 生成 `manifest-v2.json` 和 `corpus-v2-checks.json`（Sept 5 张图来自 `manifest-v1.json`，作为 test）。 |
| `geometry_check_v2.py` | 同 | 统计 64×64×96 格子的占用重叠（April train 对 Sept test）。 |
| `run_adapter_v2.sh` | `runs-v2/run_adapter.sh` | 逐场跑 `map_event_prior_adapter`（参数 `--zone-fill zone-fill-v2.json --motion-features --drop-pre-live-duels --targets kill --horizons 3`）。需要在 `$AGENTOB_CORPUS/runs-v2` 目录下运行。 |
| `anchor_eval.py`、`diag_attr.py` | 同 | v0：精确 −3s 锚点评测（后来进了 adapter），以及事件归属诊断。 |
| `summarize_v3.py` | 同 | 打印 `scorer-v3-*.json` 的摘要。 |
| `run_pre_v4.sh`、`run_arms_v4.sh` | `v4/run_pre.sh`、`v4/run_arms.sh` | v4：跑 f94eb1e 快照（`$AGENTOB_CORPUS/v4/src-f94eb1e`）以及 off/on 两组。 |
| `fb_rounds.py` | `v4/fb_rounds.py` | v4/v5 的回合规则：死亡归到 ≤ 死亡 tick 的最近一帧所在的 round；首杀指最早一次有归属的死亡。 |
| `v4_eval.py`、`v4_diag.py`、`v4_diag_ci.py`、`parity_live_vs_table.py` | `v4/…` | v4 评测、事后诊断，以及线上特征与离线表的一致性检查。 |
| `job_v5.sh` | `v5/job.sh` | 单次 harness 运行：`job_v5.sh OUT_DIR DERIVED_DIR [flags…]`（`--every-n-ticks 32 --engine rule`）。 |
| `jobs/{train,eval,eval_R}_jobs_v5.txt` | `v5/*.txt` | v5 的实际任务列表，里面的 `@CORPUS@` 是占位符。 |
| `v5_eval.py`、`v5_select_train.py`、`v5_final_eval.py`、`v5_summarize.py`、`v5_facts_pre.py` | `v5/…` | v5 的评测库、只用 train 的阈值选择、最终多 arm 评测、摘要，以及 clutch facts 缓存。 |

v5 任务列表的用法：

```bash
sed "s#@CORPUS@#$AGENTOB_CORPUS#g" jobs/eval_jobs_v5.txt | POLARS_MAX_THREADS=1 OMP_NUM_THREADS=1 xargs -P 7 -L 1 ./job_v5.sh
```

v4 的 f94eb1e 快照：

```bash
mkdir -p "$AGENTOB_CORPUS/v4/src-f94eb1e" && git -C "$AGENTOB_REPO" archive f94eb1e src | tar -x -C "$AGENTOB_CORPUS/v4/src-f94eb1e" --strip-components=1
```

下载用的 HLTV demo id（Sept iBUYPOWER Masters FML 2026）：111955 m80-vs-bestia、111971 bestia-vs-voca、111972 m80-vs-dendele、112013 wildcard-vs-nrg、112032 dendele-vs-wildcard（各自的 sha256 见 `docs/real-mirage-corpus/data/manifest-v1.json`）。Liquid–NRG（id 111966）在仓库 Release `demo-liquid-nrg-m2-mirage-v0` 里。
