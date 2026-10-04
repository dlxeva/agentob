"""Loopback-only demo library. Opaque IDs map to whitelisted local demos.

No upload, remote request, arbitrary file path, CS2 client or model training.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
from urllib.parse import urlsplit
import uuid

from director_pipeline import DEFAULT_CACHE, DEFAULT_MODEL, DirectorPipeline, ROOT

DEFAULT_DEMO_ROOTS = (ROOT / "data/demos", ROOT.parent / "agentob-corpus/hf")
ARTIFACTS = {"director.html", "director-player.html"}


class DemoLibrary:
    def __init__(self, roots: tuple[Path, ...], pipeline: DirectorPipeline):
        self.roots = tuple(path.resolve() for path in roots)
        self.pipeline = pipeline
        self.files: dict[str, Path] = {}
        self.jobs: dict[str, dict] = {}
        self.active: dict[str, str] = {}
        self.lock = threading.Lock()
        # Parsing and model replay are expensive: one job at a time per server.
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="director")

    def refresh(self) -> list[dict]:
        found = {}
        rows = []
        for root in self.roots:
            if not root.is_dir():
                continue
            for source in sorted(root.rglob("*.dem")):
                path = source.resolve()
                if not path.is_file() or not path.is_relative_to(root) or path in found.values():
                    continue
                stat = path.stat()
                identity = hashlib.sha256(f"{path}\0{stat.st_size}\0{stat.st_mtime_ns}".encode()).hexdigest()[:24]
                found[identity] = path
                rows.append({"id": identity, "name": path.name, "folder": str(source.parent.relative_to(root)),
                             "root_label": root.name, "bytes": stat.st_size,
                             "modified_ns": stat.st_mtime_ns})
        with self.lock:
            self.files = found
        return rows

    def start(self, identity: str) -> str:
        with self.lock:
            path = self.files.get(identity)
            if (path is None or not path.is_file() or path.resolve() != path
                    or not any(path.is_relative_to(root) for root in self.roots)):
                raise ValueError("未知或不再可用的 demo ID")
            stat = path.stat()
            current = hashlib.sha256(f"{path}\0{stat.st_size}\0{stat.st_mtime_ns}".encode()).hexdigest()[:24]
            if current != identity:
                raise ValueError("demo 已改变，请刷新列表")
            if identity in self.active:
                return self.active[identity]
            job = uuid.uuid4().hex
            self.jobs[job] = {"id": job, "demo_id": identity, "name": path.name,
                              "state": "queued", "stage": "queued", "completed_stages": 0,
                              "total_stages": 6, "message": "等待本机处理"}
            self.active[identity] = job
        self.executor.submit(self._process, identity, job, path)
        return job

    def _process(self, identity: str, job: str, path: Path) -> None:
        def progress(value: dict) -> None:
            keys = ("state", "stage", "message", "completed_stages", "total_stages", "error", "cache_key", "result_dir")
            with self.lock:
                self.jobs[job].update({key: value[key] for key in keys if key in value})
                if value.get("state") == "complete":
                    self.jobs[job]["url"] = f"/artifacts/{job}/director.html"
        try:
            progress(self.pipeline.process(path, progress))
        except Exception as exc:
            progress({"state": "error", "message": str(exc), "error": {"type": type(exc).__name__, "message": str(exc)}})
        finally:
            with self.lock:
                self.active.pop(identity, None)

    def status(self, job: str) -> dict:
        with self.lock:
            if job not in self.jobs:
                raise KeyError(job)
            return {key: value for key, value in self.jobs[job].items() if key != "result_dir"}

    def artifact(self, job: str, filename: str) -> Path:
        if filename not in ARTIFACTS:
            raise KeyError(filename)
        with self.lock:
            record = self.jobs.get(job)
            if not record or record.get("state") != "complete":
                raise KeyError(job)
            directory = Path(record["result_dir"]).resolve()
        # The pipeline, rather than the HTTP request, supplies this directory.
        if not directory.is_relative_to(self.pipeline.cache):
            raise KeyError(job)
        path = (directory / filename).resolve()
        if path.parent != directory or not path.is_file():
            raise KeyError(filename)
        return path

    def close(self) -> None:
        self.executor.shutdown(wait=True)


class DirectorHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], library: DemoLibrary):
        if address[0] != "127.0.0.1":
            raise ValueError("Director server must bind 127.0.0.1")
        self.library = library
        super().__init__(address, DirectorHandler)


class DirectorHandler(BaseHTTPRequestHandler):
    server: DirectorHTTPServer

    def log_message(self, *_args) -> None:
        pass

    def _trusted_request(self) -> bool:
        expected = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get("Host") != expected:
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin != "http://" + expected:
            return False
        return True

    def _send(self, status: int, payload: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self' data:; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-src 'self'; connect-src 'self'; frame-ancestors 'self'")
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, status: int, value: dict) -> None:
        self._send(status, json.dumps(value, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def do_GET(self) -> None:
        if not self._trusted_request():
            self._json(403, {"error": "只允许本机同源访问"})
            return
        route = urlsplit(self.path).path
        try:
            if route == "/":
                self._send(200, (ROOT / "player/library.template.html").read_bytes(), "text/html; charset=utf-8")
            elif route == "/api/demos":
                self._json(200, {"demos": self.server.library.refresh(), "map": "de_mirage",
                                 "mode": "precomputed", "default_policy": "rule"})
            elif route.startswith("/api/jobs/") and len(route.split("/")) == 4:
                self._json(200, self.server.library.status(route.split("/")[-1]))
            elif route.startswith("/artifacts/") and len(route.split("/")) == 4:
                _, _, job, filename = route.split("/")
                path = self.server.library.artifact(job, filename)
                self._send(200, path.read_bytes(), "text/html; charset=utf-8")
            else:
                self._json(404, {"error": "找不到此页面"})
        except (KeyError, ValueError, FileNotFoundError):
            self._json(404, {"error": "未知资源或本地文件已不可用"})

    def do_POST(self) -> None:
        if not self._trusted_request():
            self._json(403, {"error": "只允许本机同源访问"})
            return
        if self.path != "/api/process":
            self._json(404, {"error": "未知接口"})
            return
        try:
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                raise ValueError("请求须为 JSON")
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 1024:
                raise ValueError("请求大小不合法")
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict) or set(payload) != {"demo_id"} or not isinstance(payload["demo_id"], str):
                raise ValueError("只能提交列表中的 demo_id")
            job = self.server.library.start(payload["demo_id"])
            self._json(202, {"job_id": job, "status_url": f"/api/jobs/{job}"})
        except (ValueError, json.JSONDecodeError):
            self._json(400, {"error": "请选择本地列表中的有效 demo"})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--demo-root", type=Path, action="append", help="Whitelisted local directory; repeatable")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--source-frozen", type=Path, default=DEFAULT_MODEL)
    args = parser.parse_args()
    library = DemoLibrary(tuple(args.demo_root or DEFAULT_DEMO_ROOTS), DirectorPipeline(cache=args.cache, source_frozen=args.source_frozen))
    library.refresh()
    server = DirectorHTTPServer(("127.0.0.1", args.port), library)
    print(f"AgentOB demo library: http://127.0.0.1:{server.server_port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        library.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
