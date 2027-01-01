"""Build a standalone local review page from the verified offline run."""
import argparse
import json
from pathlib import Path

from verify_demo_run import verify


def build(path):
    summary = verify(path)
    rows = []
    with (path / "live.jsonl").open(encoding="utf8") as f:
        for line in f:
            r = json.loads(line)
            rows.append([r["tick"], r["round_number"], r["observed_name"],
                         r["status"], r.get("target_name"), r["packet"]])
    data = json.dumps([summary, rows], ensure_ascii=False).replace("<", r"\u003c")
    page = Path(__file__).with_name("review.html").read_text(encoding="utf8")
    destination = path / "review.html"
    destination.write_text(page.replace("/*RUN_DATA*/", data), encoding="utf8")
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    print(build(parser.parse_args().directory))
