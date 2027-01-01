"""Pair kill events across the two sampled tracks. No raw Steam IDs in output."""
import argparse
from html import escape
import json
from pathlib import Path

from compare_stream_runs import compare, load_events, pov_at


def make_page(derived, h0, h20, output):
    data = compare(derived, h0, h20)
    maps = []
    blocks = []
    for key, path in (("H0", h0), ("H20", h20)):
        results = data["arms"][key]
        audit = results["audit"]
        metric = results["sampled_pov"]
        status = audit["statuses"]
        blocks.append(f"""<article><h2>{key}</h2>
        <strong>{metric['peak']} / {metric['kills']}</strong> 击杀时覆盖
        <div class="bar"><span style="width:{metric['peak']/metric['kills']*100:.2f}%"></span></div>
        <div>全程覆盖 {metric['full_action']} 次 · 采样 {audit['samples']} 次</div>
        <div>请求 {status.get('proposal_requires_manual_execution',0)} 次 · 确认 {status.get('confirmed_at_clock_sample',0)} 次</div>
        <div>目标死亡 {status.get('target_lost_reset',0)} 次 · 自由视角恢复 {audit['recovery_requests']} 次</div></article>""")
        rows = [json.loads(line) for line in (path / "live.jsonl").read_text(encoding="utf8").splitlines()]
        frames = {r["tick"]: r for r in rows}
        maps.append((frames, sorted(frames)))
    labels = {"gained":"H20 多抓", "lost":"H20 漏掉", "both":"都覆盖", "neither":"都漏掉"}
    table = []
    for event in load_events(derived):
        if event.tick in data["outside_common_grid"]:
            continue
        a, b = [pov_at(frames, ticks, event.tick) for frames, ticks in maps]
        label = {(False, True): "gained", (True, False): "lost",
                 (True, True): "both", (False, False): "neither"}[
            a["observed_name"] in event.party, b["observed_name"] in event.party]
        cells = [a["round_number"], event.tick, event.killer + " → " + event.victim,
                 a["observed_name"], b["observed_name"], event.tick - a["tick"],
                 event.tick - b["tick"], labels[label]]
        table.append('<tr class="' + label + '">' + "".join(
            "<td>" + escape(str(v)) + "</td>" for v in cells) + "</tr>")
    buttons = "".join(f'<button data-key="{k}">{v} {data["paired_peak"][k]}</button>'
                      for k,v in labels.items())
    skipped = "、".join(map(str,data["outside_common_grid"])) or "无"
    page = (Path(__file__).with_name("paired_review.html")).read_text(encoding="utf-8-sig")
    for slot, value in [("CARDS","".join(blocks)),("FILTERS",buttons),
                        ("EXCLUDED",skipped),("EVENTS","".join(table))]:
        page = page.replace("<!--"+slot+"-->", value)
    output.write_text(page, encoding="utf8")
    output.with_suffix(".json").write_text(json.dumps(data, indent=2), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("derived", "h0", "h20", "output"):
        parser.add_argument("--"+arg, type=Path, required=True)
    make_page(**vars(parser.parse_args()))
