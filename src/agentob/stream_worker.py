"""Pipe-only camera process. No demo, parquet path, or outcome labels in its API."""
import json
import sys


def guard(event, args):
    if event == "open" and str(args[0]).lower().endswith((".dem", ".parquet", ".jsonl")):
        raise PermissionError("worker input must come from stdin")


def main():
    sys.addaudithook(guard)
    kind = sys.argv[1]
    if kind == "rule":
        from agentob.rule_stream import RuleStream
        worker = RuleStream()
    else:
        from agentob.window_stream import WindowStream
        worker = WindowStream(int(kind))
    for line in sys.stdin:
        print(json.dumps(worker.accept(json.loads(line)), allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
