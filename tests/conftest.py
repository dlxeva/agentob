from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentob.models import GameState

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES_DIR


def load_fixture(name: str) -> tuple[GameState, dict]:
    path = FIXTURES_DIR / name
    raw = json.loads(path.read_text(encoding="utf-8"))
    expected = raw.pop("expected", {})
    state_data = raw.get("state", raw)
    if isinstance(state_data, dict) and "expected" in state_data:
        expected = state_data.pop("expected")
    return GameState.model_validate(state_data if "tick" in state_data else raw), expected
