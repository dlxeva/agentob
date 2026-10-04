"""Real loopback requests with a fake asynchronous pipeline; no models run."""
import http.client
import json
from pathlib import Path
import sys
import threading

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "player"))
from director_server import DemoLibrary, DirectorHTTPServer


class FakePipeline:
    def __init__(self, cache):
        self.cache = cache.resolve()
        self.entered = threading.Event()
        self.release = threading.Event()
        self.count = 0

    def process(self, demo, notify):
        self.count += 1
        self.entered.set()
        notify({"state": "running", "stage": "parse", "message": "正在解析", "completed_stages": 0})
        assert self.release.wait(5)
        out = self.cache / "verified" / "product"
        out.mkdir(parents=True, exist_ok=True)
        (out / "director.html").write_text("verified director")
        (out / "director-player.html").write_text("verified player")
        result = {"state": "complete", "stage": "build", "completed_stages": 6,
                  "message": "完成", "result_dir": str(out)}
        notify(result)
        return result


@pytest.fixture
def service(tmp_path):
    demos = tmp_path / "allowed"
    demos.mkdir()
    (demos / "match.dem").write_bytes(b"demo")
    pipe = FakePipeline(tmp_path / "cache")
    library = DemoLibrary((demos,), pipe)
    server = DirectorHTTPServer(("127.0.0.1", 0), library)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server, library, pipe
    pipe.release.set()
    server.shutdown()
    server.server_close()
    library.close()
    thread.join(2)


def request(server, method="GET", path="/api/demos", value=None, headers=None):
    client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
    payload = None if value is None else json.dumps(value)
    h = {"Content-Type": "application/json"} if value is not None else {}
    h.update(headers or {})
    client.request(method, path, body=payload, headers=h)
    result = client.getresponse()
    status, body = result.status, result.read()
    client.close()
    return status, json.loads(body) if body.startswith(b"{") else body


def test_loopback_binding_is_mandatory(tmp_path):
    library = DemoLibrary((), FakePipeline(tmp_path))
    with pytest.raises(ValueError, match="127.0.0.1"):
        DirectorHTTPServer(("0.0.0.0", 0), library)
    library.close()


def test_demo_catalog_has_opaque_ids_without_absolute_paths(service):
    server, _, _ = service
    status, data = request(server)
    assert status == 200 and data["default_policy"] == "rule"
    demo = data["demos"][0]
    assert len(demo["id"]) == 24 and demo["name"] == "match.dem"
    assert "path" not in demo and not demo["folder"].startswith("/")


def test_http_start_returns_before_processing_and_deduplicates_active_job(service):
    server, _, pipe = service
    _, catalog = request(server)
    identity = catalog["demos"][0]["id"]
    status, started = request(server, "POST", "/api/process", {"demo_id": identity})
    assert status == 202 and pipe.entered.wait(2) and not pipe.release.is_set()
    status, progress = request(server, path=started["status_url"])
    assert status == 200 and progress["state"] == "running" and progress["stage"] == "parse"
    assert "result_dir" not in progress
    status, duplicate = request(server, "POST", "/api/process", {"demo_id": identity})
    assert status == 202 and duplicate["job_id"] == started["job_id"] and pipe.count == 1


@pytest.mark.parametrize("payload", [
    {"demo_id": "/etc/passwd"}, {"demo_id": "../match.dem"}, {"path": "/etc/passwd"},
    {"demo_id": "unknown", "path": "/etc/passwd"}, {"demo_id": 7}, [],
])
def test_arbitrary_path_unknown_id_and_extra_payload_fields_fail(service, payload):
    server, _, pipe = service
    status, _ = request(server, "POST", "/api/process", payload)
    assert status == 400 and pipe.count == 0


def test_cross_origin_and_rebinding_host_fail(service):
    server, _, _ = service
    for headers in ({"Origin": "https://malicious.example"}, {"Host": "malicious.example"}):
        assert request(server, headers=headers)[0] == 403
        assert request(server, "POST", "/api/process", {"demo_id": "unknown"}, headers)[0] == 403


@pytest.mark.parametrize("path", ["/artifacts/unknown/../../etc/passwd", "/artifacts/unknown/status.json",
                                 "/artifacts/%2e%2e/director.html", "/api/jobs/../secret", "/data/demos/match.dem"])
def test_artifact_path_traversal_and_unlisted_files_are_not_served(service, path):
    server, _, _ = service
    assert request(server, path=path)[0] == 404


def test_symlink_outside_whitelist_is_not_discovered_or_started(tmp_path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "private.dem"
    outside.write_bytes(b"private")
    (allowed / "linked.dem").symlink_to(outside)
    pipe = FakePipeline(tmp_path / "cache")
    library = DemoLibrary((allowed,), pipe)
    assert library.refresh() == []
    own = allowed / "real.dem"
    own.write_bytes(b"own")
    identity = library.refresh()[0]["id"]
    own.unlink()
    own.symlink_to(outside)
    with pytest.raises(ValueError):
        library.start(identity)
    assert pipe.count == 0
    library.close()


def test_changed_file_requires_catalog_refresh(service):
    _, library, pipe = service
    demo = library.refresh()[0]
    library.files[demo["id"]].write_bytes(b"changed demo")
    with pytest.raises(ValueError, match="改变"):
        library.start(demo["id"])
    assert pipe.count == 0


def test_artifact_access_requires_completed_pipeline_owned_directory(service):
    server, library, pipe = service
    demo = library.refresh()[0]
    job = library.start(demo["id"])
    assert pipe.entered.wait(2)
    assert request(server, path=f"/artifacts/{job}/director.html")[0] == 404
    pipe.release.set()
    library.executor.shutdown(wait=True)
    assert library.status(job)["url"] == f"/artifacts/{job}/director.html"
    assert request(server, path=f"/artifacts/{job}/director.html") == (200, b"verified director")
    with library.lock:
        library.jobs[job]["result_dir"] = str(library.roots[0])
    assert request(server, path=f"/artifacts/{job}/director.html")[0] == 404
