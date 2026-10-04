#!/usr/bin/env python3
"""Build a local review page from separate AI opinions; leave human ratings untouched."""
import argparse
import html
import json
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("--root", type=Path, required=True)
p.add_argument("--review", type=Path, required=True)
p.add_argument("--followup", type=Path)
a = p.parse_args()
a.root = a.root.resolve()
manifest = json.loads((a.root / "manifest.json").read_text())
review = json.loads(a.review.read_text())
items = {r["case_id"]: r for r in review["cases"]}
expected = {c["case_id"] for c in manifest["cases"]}
if set(items) != expected or len(items) != len(review["cases"]):
    raise SystemExit("Review case ids must match the reference manifest without duplicates")
followup = json.loads(a.followup.read_text()) if a.followup else None
overrides = {r["case_id"]: r for r in followup["cases"]} if followup else {}
if not set(overrides).issubset(expected) or (followup and len(overrides) != len(followup["cases"])):
    raise SystemExit("Followup cases must be a unique subset of the reference cases")
labels = {"good": "表达清楚", "acceptable": "可接受", "bad": "锚点表达差", "unclear": "待复查"}

def local_url(path):
    return html.escape(str(Path(path).resolve().relative_to(a.root)))

def observations(r):
    return "<ul>" + "".join("<li>" + html.escape(o) + "</li>" for o in r["observations"]) + "</ul>"

def sheets_and_frames(r):
    sheets = r.get("contact_sheets_reviewed", [r.get("contact_sheet_reviewed")])
    content = "".join(
        '<a href="' + local_url(f["path"]) + '">'
        + f'原帧 {f["actual_clip_pts_s"]:.3f}s</a> '
        for f in r.get("native_frame_evidence", [])
    )
    for sheet in sheets:
        if sheet:
            url = local_url(sheet["path"])
            content += f'<a href="{url}"><img loading="lazy" src="{url}" alt="采样帧"></a>'
    return content

cards, counts = [], {}
for case in manifest["cases"]:
    old = items[case["case_id"]]
    r = overrides.get(case["case_id"], old)
    rating = r["provisional_rating"]
    if rating not in labels:
        raise SystemExit("Unknown provisional rating")
    counts[rating] = counts.get(rating, 0) + 1
    ident = html.escape(case["case_id"])
    change = ""
    history = ""
    if case["case_id"] in overrides:
        change = f'<p class="pending">0.1秒采样复查；前轮意见：{labels[old["provisional_rating"]]}。</p>'
        history = ('<details><summary>第一轮记录与证据</summary><p>' + html.escape(old["judgment"])
                   + '</p>' + observations(old) + sheets_and_frames(old) + '</details>')
    cards.append(f'<article class="{rating}"><h2>{ident} · AI暂定：{labels[rating]}</h2>'
                 f'<video controls preload="metadata" src="{html.escape(case["clip_file"])}"></video>'
                 + change + f'<p>{html.escape(r["judgment"])}</p>' + observations(r)
                 + '<details><summary>查看当前采样证据</summary>' + sheets_and_frames(r) + '</details>'
                 + history + '<p class="pending">真人观感待验收；算法替代POV尚未渲染。</p></article>')
summary = "、".join(f"{counts.get(k, 0)}段{labels[k]}" for k in labels)
extra = ('<p>补充复查5例：每0.1秒采一帧，共105帧，覆盖各片4–6秒；部分帧与前轮重叠。'
         '另单独核看R5的4张1080p帧。R5由待复查改为锚点表达差，原意见保留。'
         '加密采样仍不等于连续播放，也不能排除更短的切镜。</p>') if followup else ""
downloads = '<a href="ai-review-v0.json">第一轮AI记录</a>'
if followup:
    downloads += ' · <a href="dense-review-v1.json">加密采样复查记录</a>'
context_link = ('<p><a href="context-v1/index.html">查看补齐前文的8组官方片段与200帧</a>；素材校验已通过，画面评价待复核。</p>'
                if (a.root / "context-v1/index.html").is_file() else "")
body = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>AgentOB · D参考画面初审</title><style>'
        'body{background:#15171c;color:#eee;font:16px system-ui;margin:28px auto;max-width:1100px;padding:0 16px}'
        'article{padding:20px;margin:20px 0;background:#22262e;border-radius:12px;border-left:4px solid #666}'
        '.good{border-color:#64c393}.acceptable{border-color:#80a8da}.bad{border-color:#e39383}.unclear{border-color:#dfc274}'
        'video,img{width:100%}p,li{line-height:1.65}h2{font-size:19px}.pending{color:#ffcf80}a{color:#99c6ff}summary{cursor:pointer}'
        '</style><h1>D · 官方转播参考画面初审</h1>'
        + context_link + '<p>第一轮12段转播、144张采样帧及6张单独1080p原帧，由主代理看图并与demo事件核对。'
        '没有完成连续播放、音频判断或真人验收；本轮非盲评。</p>'
        + extra + f'<p>当前暂定意见：{summary}。四对片段重叠，不能据此计算独立样本成功率。</p>'
        '<p>评分只评价转播对选定锚点的表达。无击杀的战术准备、受害者视角也可能有价值。</p>'
        '<p>Rule/learned替代POV尚未渲染；精确接触时间、提前量及切镜代价待验证。'
        '墙后或烟中X-ray不能当真实可见敌人；HUD变化时间不等于精确物理事件时间。</p>'
        + f'<p>{downloads} · 真人评分表仍保持待审</p>'
        + "".join(cards) + '</html>')
(a.root / "review.html").write_text(body)
print(json.dumps({"page": str(a.root / "review.html"), "cases": len(cards), "followup_cases": len(overrides),
                  "current_provisional_counts": counts}, ensure_ascii=False))
