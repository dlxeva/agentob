#!/usr/bin/env python3
"""Local, read-only CS2 GSI probe. Uses only the Python standard library."""
from __future__ import annotations

import argparse
import copy
import hmac
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

MAX_BODY_BYTES = 1024 * 1024
ROSTER_FIELDS = ("name", "observer_slot", "team", "state", "position", "forward", "weapons")


def without_auth(value):
    """Do not persist authentication objects, including nested ones."""
    if isinstance(value, dict):
        return {key: without_auth(item) for key, item in value.items() if key != "auth"}
    if isinstance(value, list):
        return [without_auth(item) for item in value]
    return value


class ProbeStore:
    def __init__(self, output: Path):
        self.output = Path(output)
        self.output.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._count = 0
        self._last_received = None
        self._payload = {}

    def accept(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            raise ValueError("GSI payload must be an object")
        sanitized = without_auth(payload)
        with self._lock:
            now = time.monotonic()
            record = {"received_monotonic": now, "payload": sanitized}
            with self.output.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
            self._payload = sanitized
            self._last_received = now
            self._count += 1
            return self._status_unlocked()

    def status(self) -> dict:
        with self._lock:
            return self._status_unlocked()

    def _status_unlocked(self):
        data = self._payload
        player = data.get("player") if isinstance(data.get("player"), dict) else {}
        allplayers = data.get("allplayers") if isinstance(data.get("allplayers"), dict) else {}
        roster = [{"steamid": sid, "name": entry.get("name"),
                   "observer_slot": entry.get("observer_slot"), "health": (entry.get("state") or {}).get("health") if isinstance(entry.get("state"), dict) else None}
                  for sid, entry in sorted(allplayers.items()) if isinstance(entry, dict)]
        observed_id = player.get("steamid")
        roster_player = allplayers.get(str(observed_id), {}) if observed_id else {}
        if not isinstance(roster_player, dict):
            roster_player = {}
        provider = data.get("provider") if isinstance(data.get("provider"), dict) else {}
        phase = data.get("phase_countdowns") if isinstance(data.get("phase_countdowns"), dict) else {}
        coverage = {field: {"present": sum(field in entry for entry in allplayers.values()
                                         if isinstance(entry, dict)), "total": len(roster)}
                    for field in ROSTER_FIELDS}
        missing = [key for key in ("provider", "map", "round", "player", "allplayers", "phase_countdowns")
                   if not isinstance(data.get(key), dict) or not data.get(key)]
        if observed_id is None:
            missing.append("player.steamid")
        for field, count in coverage.items():
            if count["present"] < count["total"] or not count["total"]:
                missing.append("allplayers.*." + field)
        return copy.deepcopy({
            "received_count": self._count, "last_received_monotonic": self._last_received,
            "observed": {"steamid": observed_id,
                         "name": player.get("name", roster_player.get("name")),
                         "observer_slot": player.get("observer_slot", roster_player.get("observer_slot"))},
            "roster": roster, "map": data.get("map"), "round": data.get("round"),
            "phase_countdowns": phase, "allplayers_field_coverage": coverage,
            "clock": {"provider_timestamp": provider.get("timestamp"),
                      "phase_ends_in": phase.get("phase_ends_in"), "exact_demo_tick": None},
            "missing_fields": missing,
            # Only present when fed by tools/cs2/replay_sim.py; real CS2 never sends it.
            "simulation": data.get("agentob_sim") if isinstance(data.get("agentob_sim"), dict) else None,
        })


PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AgentOB CS2 数据探测</title><style>body{background:#17191c;color:#eee;font:16px system-ui;max-width:1000px;margin:32px auto;padding:16px}pre{white-space:pre-wrap;background:#25282d;padding:18px}strong{color:#ffcc80}</style>
<h1>CS2 实时数据探测</h1><p>这里只接收并记录游戏状态，不执行切人指令。</p>
<p><strong>provider 时间戳不是 demo tick。此页不能证明 demo 播放进度已对齐。</strong></p>
<p id="summary">等待游戏推送。请将生成的 cfg 放入 CS2 的 game/csgo/cfg，再启动游戏。</p>
<pre id="status"></pre><script>
async function refresh(){try{const r=await fetch('/api/status',{cache:'no-store'});if(!r.ok)throw Error(r.status);const s=await r.json();document.getElementById('summary').textContent='收到 '+s.received_count+' 次状态；当前观战：'+(s.observed.name||'未知')+'；槽位：'+(s.observed.observer_slot??'未知');document.getElementById('status').textContent=JSON.stringify(s,null,2)}catch(e){document.getElementById('summary').textContent='本地接收服务暂不可用：'+e.message}}refresh();setInterval(refresh,1000);
</script></html>"""


def make_server(store: ProbeStore, token: str, port: int = 8799,
                host: str = "127.0.0.1", on_accept: Callable[[dict], None] | None = None):
    if host != "127.0.0.1":
        raise ValueError("This probe only binds to 127.0.0.1")
    if not token:
        raise ValueError("A nonempty local token is required")
    ingest_lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def reply(self, status, data, mime="application/json; charset=utf-8"):
            body = data.encode("utf-8") if isinstance(data, str) else json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/api/status":
                self.reply(200, store.status())
            elif self.path == "/":
                self.reply(200, PAGE, "text/html; charset=utf-8")
            else:
                self.reply(404, {"error": "not_found"})

        def do_POST(self):
            if self.path != "/gsi":
                self.reply(404, {"error": "not_found"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self.reply(400, {"error": "invalid_length"})
                return
            if length <= 0 or length > MAX_BODY_BYTES:
                self.close_connection = True
                self.reply(413, {"error": "body_size"})
                return
            self.connection.settimeout(5)
            try:
                payload = json.loads(self.rfile.read(length), parse_constant=lambda _v: (_ for _ in ()).throw(ValueError("nonfinite")))
                if not isinstance(payload, dict):
                    raise ValueError("object required")
            except (ValueError, UnicodeError, TimeoutError, RecursionError):
                self.reply(400, {"error": "invalid_json"})
                return
            auth = payload.get("auth")
            supplied = auth.get("token") if isinstance(auth, dict) else None
            if not isinstance(supplied, str) or not hmac.compare_digest(supplied.encode(), token.encode()):
                self.reply(403, {"error": "invalid_auth"})
                return
            try:
                # Preserve accept/callback order when GSI posts overlap.
                with ingest_lock:
                    store.accept(payload)
                    if on_accept is not None:
                        on_accept(without_auth(payload))
            except Exception:
                self.reply(500, {"error": "local_processing_failed"})
                return
            self.reply(200, {"accepted": True})

    return ThreadingHTTPServer((host, port), Handler)


def write_cfg(path: Path, port: int, token: str):
    if not 1 <= port <= 65535:
        raise ValueError("Invalid port")
    if not token or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for char in token):
        raise ValueError("Use a URL-safe local token")
    text = f'''"AgentOB Local Probe"
{{
    "uri" "http://127.0.0.1:{port}/gsi"
    "timeout" "5.0"
    "buffer" "0.1"
    "throttle" "0.1"
    "heartbeat" "1.0"
    "auth" {{ "token" "{token}" }}
    "data"
    {{
        "provider" "1"
        "map" "1"
        "round" "1"
        "player_id" "1"
        "player_state" "1"
        "player_weapons" "1"
        "player_position" "1"
        "allplayers_id" "1"
        "allplayers_state" "1"
        "allplayers_weapons" "1"
        "allplayers_position" "1"
        "phase_countdowns" "1"
        "bomb" "1"
        "allgrenades" "1"
    }}
}}
'''
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(text)
    try:
        path.chmod(0o600)
    except OSError:
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(description="CS2 本地 GSI 探测；不执行游戏命令")
    parser.add_argument("--port", type=int, default=8799)
    parser.add_argument("--out", type=Path, required=True, help="去除 auth 的本地 JSONL 文件")
    parser.add_argument("--cfg", type=Path, required=True, help="新建 gamestate_integration_agentob.cfg 的路径")
    args = parser.parse_args(argv)
    token = secrets.token_urlsafe(32)
    store = ProbeStore(args.out)
    server = make_server(store, token, args.port)
    try:
        write_cfg(args.cfg, server.server_address[1], token)
        print(f"接收页面：http://127.0.0.1:{server.server_address[1]}/")
        print(f"配置已写入：{args.cfg}；复制到 CS2 的 game/csgo/cfg 后启动游戏。")
        print("provider timestamp 不是 demo tick；按 Ctrl+C 停止。")
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
