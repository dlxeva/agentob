"""Score living players by how likely they are to be in a kill within 4 seconds.

Runs next to Rule on the sending side and sees only accepted packets. The camera
choice itself is made by score_picker.ScorePicker, where the real camera is known.
"""
import json
from pathlib import Path

import numpy as np

from agentob.kill_features import FEATURES, KillFeatures

MODEL = Path(__file__).with_name("kill_model.json")
CLUTCH = 2.  # added to the lone survivor, so that no probability outranks it


class TreeModel:
    """Plain-number gradient boosted trees exported by scripts/train_kill_model.py."""

    def __init__(self, path=MODEL):
        spec = json.loads(Path(path).read_text(encoding="utf8"))
        if spec["features"] != list(FEATURES):
            raise ValueError("model and feature code do not match")
        self.base = spec["baseline"]
        self.roots = np.array(spec["roots"])
        self.feature, self.left, self.right = (np.array(spec[k]) for k in ("feature", "left", "right"))
        self.value = np.array(spec["value"])  # threshold, or the output of a leaf
        self.missing_left = np.array(spec["missing_left"], dtype=bool)

    def predict(self, x):
        x = np.asarray(x, dtype=np.float32).astype(float)
        node = np.tile(self.roots, (len(x), 1))
        rows = np.arange(len(x))[:, None]
        while (inner := self.feature[node] >= 0).any():
            v = x[rows, np.maximum(self.feature[node], 0)]
            go_left = np.where(np.isnan(v), self.missing_left[node], v <= self.value[node])
            node = np.where(inner, np.where(go_left, self.left[node], self.right[node]), node)
        return 1 / (1 + np.exp(-(self.base + self.value[node].sum(1))))


class KillScorer:
    """Packets in, {living player: score} out."""

    def __init__(self, model=None):
        self.model = model or TreeModel()
        self.features = KillFeatures()
        self.solo = None

    def accept(self, packet):
        names, x = self.features.accept(packet["tick"], packet["players"], packet["events"])
        if not names:
            self.solo = None
            return {}
        scores = dict(zip(names, self.model.predict(x).tolist()))
        side = dict(zip(names, x[:, FEATURES.index("is_t")]))
        groups = [[n for n in names if side[n] == s] for s in (0, 1)]
        if self.solo not in names or not all(groups):
            self.solo = None
        if self.solo is None and len(names) >= 3 and min(map(len, groups)) == 1:
            self.solo = min(groups, key=len)[0]  # one against several, kept through 1v1
        if self.solo is not None:
            scores[self.solo] += CLUTCH
        return scores
