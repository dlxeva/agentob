"""Probe transport tests do not claim CS2 runtime compatibility."""
import importlib.util
import json
import threading
from http.client import HTTPConnection
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / "tools/cs2/phase2_probe.py"
spec = importlib.util.spec_from_file_location("phase2_probe", MODULE_PATH)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def payload(token="local-test-token"):
    return {"auth": {"token": token}, "provider": {"timestamp": 12345},
            "player": {"steamid": "s1"}, "map": {"name": "de_mirage", "round": 2},
            "round": {"phase": "live"},
            "phase_countdowns": {"phase_ends_in": "32.1"},
            "allplayers": {"s1": {"name": "观战选手", "observer_slot": 3,
                                  "team": "CT", "position": "1, 2, 3"}}}


def test_store_strips_secrets_and_retains_clock_boundary(tmp_path):
    store = probe.ProbeStore(tmp_path / "gsi.jsonl")
    incoming = payload()
    incoming["nested"] = {"auth": {"token": "nested-secret"}}
    result = store.accept(incoming)
    assert result["observed"] == {"steamid": "s1", "name": "观战选手", "observer_slot": 3}
    assert result["clock"] == {"provider_timestamp": 12345, "phase_ends_in": "32.1", "exact_demo_tick": None}
    assert result["allplayers_field_coverage"]["position"] == {"present": 1, "total": 1}
    assert "allplayers.*.weapons" in result["missing_fields"]
    raw = store.output.read_text()
    assert "auth" not in raw and "secret" not in raw and "local-test-token" not in raw
    incoming["allplayers"]["s1"]["name"] = "mutated"
    result["roster"][0]["name"] = "mutated"
    assert store.status()["roster"][0]["name"] == "观战选手"


def test_store_empty_and_malformed_optional_components(tmp_path):
    store = probe.ProbeStore(tmp_path / "gsi.jsonl")
    assert store.status()["received_count"] == 0
    assert store.status()["last_received_monotonic"] is None
    store.accept({"player": None, "allplayers": {"invalid": False}, "provider": []})
    assert store.status()["observed"]["steamid"] is None
    assert store.status()["roster"] == []
    with pytest.raises(ValueError):
        store.accept([])


def test_concurrent_posts_are_atomic_records(tmp_path):
    store = probe.ProbeStore(tmp_path / "gsi.jsonl")
    threads = [threading.Thread(target=store.accept, args=(payload(),)) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    rows = [json.loads(row) for row in store.output.read_text().splitlines()]
    assert len(rows) == store.status()["received_count"] == 12
    assert all("auth" not in row["payload"] for row in rows)


def test_cfg_is_local_and_refuses_overwrite(tmp_path):
    path = tmp_path / "gamestate_integration_agentob.cfg"
    probe.write_cfg(path, 8799, "local-test-token")
    text = path.read_text()
    assert '"uri" "http://127.0.0.1:8799/gsi"' in text
    assert '"allplayers_position" "1"' in text
    with pytest.raises(FileExistsError):
        probe.write_cfg(path, 8799, "another-token")
    assert path.read_text() == text
    with pytest.raises(ValueError):
        probe.write_cfg(tmp_path / "bad.cfg", 8799, 'bad"token')


def test_server_rejects_public_bind_and_missing_token(tmp_path):
    store = probe.ProbeStore(tmp_path / "gsi.jsonl")
    with pytest.raises(ValueError):
        probe.make_server(store, "token", host="0.0.0.0")
    with pytest.raises(ValueError):
        probe.make_server(store, "")


def test_local_http_auth_limits_readonly_status_and_hook(tmp_path):
    store = probe.ProbeStore(tmp_path / "gsi.jsonl")
    accepted = []
    server = probe.make_server(store, "local-test-token", port=0, on_accept=accepted.append)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(method, path, body=None, headers=None):
        connection = HTTPConnection("127.0.0.1", server.server_address[1], timeout=3)
        try:
            connection.request(method, path, body, headers or {})
            response = connection.getresponse()
            return response.status, response.read().decode()
        finally:
            connection.close()

    try:
        assert request("POST", "/gsi", json.dumps(payload("wrong")))[0] == 403
        assert request("POST", "/gsi", "[]")[0] == 400
        assert request("POST", "/gsi", "{broken")[0] == 400
        assert request("POST", "/gsi", '{"value":NaN}')[0] == 400
        assert request("POST", "/gsi", "", {"Content-Length": str(probe.MAX_BODY_BYTES + 1)})[0] == 413
        assert request("POST", "/switch", "{}")[0] == 404
        assert request("POST", "/gsi", json.dumps(payload()))[0] == 200
        status, text = request("GET", "/api/status")
        assert status == 200 and json.loads(text)["received_count"] == 1
        assert "auth" not in accepted[0]
        assert request("GET", "/")[0] == 200
        assert "不是 demo tick" in request("GET", "/")[1]
        assert len(store.output.read_text().splitlines()) == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
