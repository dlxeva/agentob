"""决策日志必须带 pov_options —— 否则「菜单提到了谁」只能用 participants 近似。

`participants` 是候选事件涉及的玩家；`pov_options[].player_id` 才是引擎
**真正允许切**的 POV 集合。两者对 contact 候选恰好相同，对其他候选类型不一定，
所以 `docs/menu-recall-attribution-v0.md` 里 80.5% 这个上限只是**近似值**。

`GeneratedCandidate.as_dict()` 已经包含 `pov_options`（`asdict(self)`），
是跑批工具写日志时把它裁掉了 —— 本测试锁住 `candidate_log_rows` 这一处，
并确认两个跑批工具都指向同一份定义（DRY：一份定义，不会漂移）。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools" / "arm-compare"))
sys.path.insert(0, str(ROOT / "tools" / "tree-b-attribution"))

from agentob.candidates import candidate_log_rows  # noqa: E402


def test_carries_pov_options():
    """pov_options 里每个 POV 的 player_id 都必须出现在日志行里。"""
    fake = [{
        "type": "approaching_contact", "player_id": "A", "participants": ["A", "B"],
        "pov_options": [{"player_id": "A", "expression": 0.70},
                        {"player_id": "B", "expression": 0.65}],
    }]
    out = candidate_log_rows(fake)
    assert len(out) == 1
    assert out[0]["player_id"] == "A"
    assert [o["player_id"] for o in out[0]["pov_options"]] == ["A", "B"]
    assert out[0]["participants"] == ["A", "B"]


def test_tolerates_missing_field():
    """老日志 / 不产生 POV 的候选类型：pov_options 缺省为空列表，不报错。"""
    out = candidate_log_rows([{"type": "plant", "player_id": "C", "participants": ["C"]}])
    assert out[0]["pov_options"] == []


def test_accepts_objects_not_only_dicts():
    """引擎有时传 pydantic 对象而非 dict —— 两种都要能取到。"""
    class Opt:
        player_id = "B"
        expression = 0.4

    class Cand:
        type = "approaching_contact"
        player_id = "A"
        participants = ["A", "B"]
        pov_options = [Opt()]

    out = candidate_log_rows([Cand()])
    assert out[0]["pov_options"] == [{"player_id": "B", "expression": 0.4}]


def test_uses_the_real_generated_candidate():
    """用引擎真实的 GeneratedCandidate/PovOption，而不是测试自己编的 dict。"""
    from agentob.candidates import GeneratedCandidate, PovOption

    cand = GeneratedCandidate(
        type="approaching_contact", player_id="A", participants=["A", "B"],
        area="proximity", evidence=[], valid_from_tick=0, valid_until_tick=10,
        score=0.7, decision_unit="approaching_contact", priority="P0-2",
        pov_options=[PovOption(player_id="A", expression=0.70, features={}),
                     PovOption(player_id="B", expression=0.65, features={})],
    )
    out = candidate_log_rows([cand.as_dict()])
    assert out[0]["player_id"] == "A"
    assert [o["player_id"] for o in out[0]["pov_options"]] == ["A", "B"]


def test_both_runners_share_one_definition():
    """两个跑批工具必须指向同一份定义 —— 各写一份 = 迟早漂移。"""
    import run_arms

    assert run_arms._candidate_rows is candidate_log_rows
