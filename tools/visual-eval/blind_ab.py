"""Small blind A/B of two recorded live runs. Protocol: docs/visual-eval-v0/blind-ab-v1.md

  python tools/visual-eval/blind_ab.py build --derived D --nodelay RUN --delayed RUN --out DIR [--batch 2]
  python tools/visual-eval/blind_ab.py score --key DIR/key.json [KEY2] --answers A.json [A2]

build writes DIR/review (give this to the reviewer) and DIR/key.json (do not).
"""
import argparse
from bisect import bisect_left, bisect_right
import hashlib
import json
from math import comb
from pathlib import Path
import random
import shutil
import subprocess
import sys

import polars as pl

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.judge.event_window import load_events  # noqa: E402

# Frozen before any recording existed. Changing one after seeing clips voids the result.
SEED = 20270101
RATE = 64
STEP = 32
CORE = 16 * RATE        # the part used for selection and metrics
PAD = 2 * RATE          # played before and after the core
MIN_DIFFERENT = 4 * RATE
MAX_GAP = 2 * RATE
BATCH = 12
REPEATS = 2
ARMS = ("nodelay", "delayed")


class Run:
    def __init__(self, directory, need_video=True):
        directory = Path(directory)
        self.video = directory / "recording.mkv"
        with (directory / "live.jsonl").open(encoding="utf8") as file:
            self.rows = [json.loads(line) for line in file]
        self.ticks = [r["tick"] for r in self.rows]
        if not self.rows or any(b <= a for a, b in zip(self.ticks, self.ticks[1:])):
            raise ValueError(f"{directory}: empty or unordered live.jsonl")
        if any(r.get("speed", 1) != 1 for r in self.rows):
            raise ValueError(f"{directory}: normal speed required")
        # Visible interruptions caused by the test rig, not by directing.
        self.glitches = [r["tick"] for r in self.rows if r["clock_source"] == "console_pair"]
        recovery = directory / "live.recoveries.jsonl"
        if recovery.exists():
            packets = [r["packet"] for r in self.rows]
            for line in recovery.read_text(encoding="utf8").splitlines():
                i = bisect_left(packets, json.loads(line)["packet"])
                self.glitches += self.ticks[max(0, i - 1):i + 1]
        self.glitches.sort()
        self.clock = None
        if need_video:
            with (directory / "record-clock.jsonl").open(encoding="utf8") as file:
                self.clock = [json.loads(line) for line in file]
            if not self.clock or not self.video.is_file():
                raise ValueError(f"{directory}: no usable recording")

    def pov(self, tick):
        return self.rows[bisect_right(self.ticks, tick) - 1]["observed_name"]

    def video_time(self, tick):
        """Screen tick to seconds in recording.mkv, None when not covered."""
        i = bisect_right(self.ticks, tick)
        if not 0 < i < len(self.rows):
            return None
        a, b = self.rows[i - 1], self.rows[i]
        now = a["clock_read"] + (b["clock_read"] - a["clock_read"]) * (tick - a["tick"]) / (b["tick"] - a["tick"])
        near = [c["monotonic"] - c["video"] for c in self.clock if abs(c["monotonic"] - now) < 15]
        if not near:
            return None
        at = now - min(near)  # progress lines can arrive late, never early
        return at if 0 <= at <= self.clock[-1]["video"] else None

    def usable(self, start, end):
        i, j = bisect_right(self.ticks, start) - 1, bisect_left(self.ticks, end)
        if i < 0 or j >= len(self.ticks):
            return False
        span = self.ticks[i:j + 1]
        if max(b - a for a, b in zip(span, span[1:])) > MAX_GAP:
            return False
        k = bisect_left(self.glitches, start)
        if k < len(self.glitches) and self.glitches[k] <= end:
            return False
        if self.clock is None:
            return True
        a, b = self.video_time(start), self.video_time(end)
        # Recording and game must have run at the same speed across the clip.
        return a is not None and b is not None and abs((b - a) - (end - start) / RATE) < .5


def live_spans(derived):
    """Freeze end to round end. Returns (number in order, start, end)."""
    events = pl.read_parquet(Path(derived) / "events.parquet")
    at = {name: sorted(events.filter(pl.col("event_name") == name)["tick"].unique().to_list())
          for name in ("round_freeze_end", "round_end")}
    spans = []
    for i, start in enumerate(at["round_freeze_end"]):
        following = at["round_freeze_end"][i + 1] if i + 1 < len(at["round_freeze_end"]) else float("inf")
        ends = [t for t in at["round_end"] if start < t < following]
        if ends:
            spans.append((i + 1, start, ends[0]))
    return spans


def candidates(spans, runs):
    """Fixed 16 s tiles where the two cameras differ. Kills are not consulted."""
    found, counts = {}, dict(tiles=0, unusable=0, too_similar=0, eligible=0)
    for number, start, end in spans:
        for s in range(start, end - CORE + 1, CORE):
            counts["tiles"] += 1
            if not all(run.usable(s - PAD, s + CORE + PAD) for run in runs.values()):
                counts["unusable"] += 1
                continue
            grid = range(s, s + CORE, STEP)
            if sum(len({run.pov(t) for run in runs.values()}) > 1 for t in grid) * STEP < MIN_DIFFERENT:
                counts["too_similar"] += 1
                continue
            counts["eligible"] += 1
            found.setdefault(number, []).append(s)
    return found, counts


def draw(found):
    """Random order, at most one tile per round until every round has been used."""
    rng = random.Random(SEED)
    left = {number: rng.sample(tiles, len(tiles)) for number, tiles in sorted(found.items())}
    order = []
    while left:
        numbers = sorted(left)
        rng.shuffle(numbers)
        order += [dict(round=n, start=left[n].pop()) for n in numbers]
        left = {n: tiles for n, tiles in left.items() if tiles}
    return order


def describe(run, start, kills):
    """Facts shown only after unblinding."""
    end = start + CORE
    cuts = [t for t, name, before in
            ((t, run.pov(t), run.pov(t - STEP)) for t in range(start + STEP, end, STEP)) if name != before]
    holds = [b - a for a, b in zip(cuts, cuts[1:])]
    inside = [k for k in kills if start <= k.tick < end]
    return dict(cuts=len(cuts), shortest_hold_seconds=min(holds) / RATE if holds else None,
                kills=len(inside), kills_on_camera=sum(run.pov(k.tick) in k.party for k in inside))


def cut(ffmpeg, run, start, output):
    at = run.video_time(start - PAD)
    subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-ss", f"{at:.3f}", "-i", str(run.video),
                    "-t", str((CORE + 2 * PAD) / RATE), "-an", "-map_metadata", "-1",
                    "-vf", "scale=-2:min(1080\\,ih),fps=30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
                    "-maxrate", "6M", "-bufsize", "12M", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                    str(output)], check=True)


def build(derived, nodelay, delayed, out, batch):
    runs = dict(nodelay=Run(nodelay), delayed=Run(delayed))
    spans = live_spans(derived)
    found, counts = candidates(spans, runs)
    picks = draw(found)[(batch - 1) * BATCH:batch * BATCH]
    if len(picks) < BATCH:
        raise ValueError(f"only {len(picks)} clips for batch {batch}: {counts}")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found")
    kills = load_events(Path(derived))
    rng = random.Random(f"{SEED}-{batch}")
    first = [ARMS[i % 2] for i in range(BATCH)]
    rng.shuffle(first)
    names = rng.sample(range(100, 1000), 2 * BATCH)
    review = Path(out) / "review"
    review.mkdir(parents=True)
    pairs = []
    for i, pick in enumerate(picks):
        order = [first[i], ARMS[1 - ARMS.index(first[i])]]
        files = []
        for arm in order:
            files.append(f"{names.pop()}.mp4")
            cut(ffmpeg, runs[arm], pick["start"], review / files[-1])
            print(f"clip {len(pairs) * 2 + len(files)}/{2 * BATCH}", flush=True)
        pairs.append(dict(pick, order=order, files=files, repeat_of=None,
                          facts={arm: describe(runs[arm], pick["start"], kills) for arm in ARMS}))
    for i in rng.sample(range(BATCH // 3), REPEATS):  # early pairs, shown again swapped at the end
        pairs.append(dict(pairs[i], order=pairs[i]["order"][::-1], files=pairs[i]["files"][::-1], repeat_of=i))
    sources = {arm: hashlib.sha256((Path(p) / "live.jsonl").read_bytes()).hexdigest()
               for arm, p in (("nodelay", nodelay), ("delayed", delayed))}
    body = dict(version="blind-ab-v1", batch=batch, seed=SEED, sources=sources, candidates=counts, pairs=pairs)
    body["pack"] = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:12]
    (Path(out) / "key.json").write_text(json.dumps(body, indent=2, ensure_ascii=False), encoding="utf8")
    page = Path(__file__).with_name("blind_ab.html").read_text(encoding="utf8")
    data = json.dumps(dict(pack=body["pack"], pairs=[p["files"] for p in pairs]))
    (review / "index.html").write_text(page.replace("/*PACK*/null", data), encoding="utf8")
    return body


def needed(n):
    """Fewest wins out of n with a two-sided sign-test p of at most .05, None if impossible."""
    for k in range(n // 2 + 1, n + 1):
        if 2 * sum(comb(n, i) for i in range(k, n + 1)) / 2 ** n <= .05:
            return k
    return None


def score(keys, answers):
    """Ties stay in the denominator, so they can only make a claim harder."""
    keys = sorted(keys, key=lambda k: k["batch"])
    if [k["batch"] for k in keys] != list(range(1, len(keys) + 1)) or len(keys) > 2:
        raise ValueError("score batch 1, or batches 1 and 2 together")
    if len({json.dumps(k["sources"], sort_keys=True) for k in keys}) != 1:
        raise ValueError("batches come from different runs")
    by_pack = {a["pack"]: a["answers"] for a in answers}
    if set(by_pack) != {k["pack"] for k in keys} or len(answers) != len(keys):
        raise ValueError("answers do not belong to these packs")
    wins = dict.fromkeys(ARMS, 0)
    tally = dict(same=0, broken=0, first_shown=0, second_shown=0)
    problems = {arm: {} for arm in ARMS}
    unacceptable = dict.fromkeys(ARMS, 0)
    repeats = dict(consistent=0, inconsistent=0)
    coverage = dict(agree=0, disagree=0, no_difference=0)
    table = []
    for key in keys:
        rows = by_pack[key["pack"]]
        if len(rows) != len(key["pairs"]):
            raise ValueError("unfinished answers")
        seen = []
        for pair, row in zip(key["pairs"], rows):
            choice = row["choice"]
            if choice not in ("1", "2", "same", "broken"):
                raise ValueError("unknown choice")
            arm = pair["order"][int(choice) - 1] if choice in "12" else None
            seen.append((choice, arm))
            if pair["repeat_of"] is not None:
                before = seen[pair["repeat_of"]]
                if "broken" not in (choice, before[0]):
                    repeats["consistent" if before[1] == arm else "inconsistent"] += 1
                continue
            bad = row.get("unacceptable") or []
            table.append(dict(batch=key["batch"], round=pair["round"], start=pair["start"], preferred=arm or choice,
                              problem=row.get("problem"), unacceptable=[pair["order"][int(i) - 1] for i in bad],
                              facts=pair["facts"]))
            if choice == "broken":
                tally["broken"] += 1
                continue
            for i in bad:
                unacceptable[pair["order"][int(i) - 1]] += 1
            if arm is None:
                tally["same"] += 1
                continue
            wins[arm] += 1
            tally["first_shown" if choice == "1" else "second_shown"] += 1
            if row.get("problem"):
                worse = problems[ARMS[1 - ARMS.index(arm)]]
                worse[row["problem"]] = worse.get(row["problem"], 0) + 1
            shown = {a: pair["facts"][a]["kills_on_camera"] for a in ARMS}
            if shown["nodelay"] == shown["delayed"]:
                coverage["no_difference"] += 1
            else:
                coverage["agree" if max(shown, key=shown.get) == arm else "disagree"] += 1
    n = len(table) - tally["broken"]
    goal = needed(n)
    winner = next((arm for arm in ARMS if goal and wins[arm] >= goal), None)
    if winner:
        verdict, next_step = winner, "stop"
    else:
        final = needed(n + BATCH)
        reachable = len(keys) == 1 and max(wins.values()) + BATCH >= final
        verdict, next_step = "undecided", "batch 2 is optional" if reachable else "stop"
    return dict(verdict=verdict, next_step=next_step, judged=n, wins_needed=goal, wins=wins, **tally,
                repeats=repeats, unacceptable=unacceptable, problems_of_the_worse_clip=problems,
                preference_vs_kill_coverage=coverage, pairs=table)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build")
    for name in ("derived", "nodelay", "delayed", "out"):
        b.add_argument("--" + name, type=Path, required=True)
    b.add_argument("--batch", type=int, choices=(1, 2), default=1)
    s = sub.add_parser("score")
    s.add_argument("--key", type=Path, nargs="+", required=True)
    s.add_argument("--answers", type=Path, nargs="+", required=True)
    args = vars(parser.parse_args())
    if args.pop("command") == "build":
        body = build(**args)
        print(json.dumps(body["candidates"]), "Open", args["out"] / "review/index.html")
    else:
        load = [[json.loads(p.read_text(encoding="utf8")) for p in args[k]] for k in ("key", "answers")]
        print(json.dumps(score(*load), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
