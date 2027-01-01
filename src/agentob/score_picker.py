"""Choose a camera from per-player scores, without lookahead or player state."""
MIN_DWELL = 128  # ticks. A living target is never left earlier (D-025)
MARGIN = .2  # score gain needed to leave a living target


class ScorePicker:
    def __init__(self, margin=MARGIN, min_dwell=MIN_DWELL):
        self.margin, self.min_dwell = margin, min_dwell
        self.current = self.entered = self.round = None

    def observe(self, name, since, round_id):
        """Replace the assumed camera with the one confirmed on screen."""
        self.current, self.entered, self.round = name, since, round_id

    def decide(self, tick, round_id, scores):
        if round_id != self.round:
            self.current, self.round = None, round_id
        if not scores:
            self.current = None
            return None
        best = max(sorted(scores), key=scores.get)
        if self.current not in scores or (
                tick - self.entered >= self.min_dwell
                and scores[best] > scores[self.current] + self.margin):
            if best != self.current:
                self.current, self.entered = best, tick
        return self.current
