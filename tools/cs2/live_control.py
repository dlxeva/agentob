"""Send one explicit clock control to the local delayed director."""
import argparse
import json
import socket

from agentob.live_stream import ClockControl


def request(port, message):
    with socket.create_connection(("127.0.0.1", port), timeout=3) as conn:
        conn.sendall(message.model_dump_json(exclude_none=True).encode()+b"\n")
        with conn.makefile("rb") as stream:
            line = stream.readline(4096)
    if not line.endswith(b"\n"):
        raise ConnectionError("missing clock acknowledgement")
    reply = json.loads(line)
    if message.control == "restart":
        ok = reply.get("status") == "ready" and reply.get("match") == message.new_match
    else:
        ok = (reply.get("status") == "clock" and reply.get("match") == message.match
              and reply.get("seq") == message.seq and reply.get("control") == message.control)
    if not ok:
        raise ValueError("control rejected or mismatched acknowledgement")
    return reply


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True, help="LiveSession TCP port")
    parser.add_argument("--match", required=True)
    parser.add_argument("--seq", required=True, type=int)
    parser.add_argument("control", choices=("pause", "resume", "sample", "restart"))
    parser.add_argument("--tick", type=int)
    parser.add_argument("--new-match")
    args = vars(parser.parse_args())
    port = args.pop("port")
    try:
        print(json.dumps(request(port, ClockControl(**args))))
    except (OSError, ValueError) as error:
        parser.error(str(error))
