import json
from tools.cs2.audit_probe import audit


def test_only_contiguous_roster_matched_changes():
    def row(t, sid, **extra):
        data = dict(player={"steamid": sid}, map={"name": "de_mirage"},
                    allplayers={"1": {}, "2": {}})
        data.update(extra)
        return json.dumps(dict(received_monotonic=t, payload=data))

    rows = [row(0, 1), row(1, 2), row(2, 1), row(3, 2, agentob_sim={}),
            row(4, 2), row(8, 1), row(9, 2, allplayers={"2": {}}),
            row(10, 2), row(11, 1, map=None), row(12, 1), row(13, 9)]
    result = audit(rows, {"1", "2"}, "de_mirage")
    assert result == dict(messages=11, simulated=1, matching_roster=8,
                          observed=7, changes=2, longest_sequence_changes=2,
                          distinct_observed=2)
