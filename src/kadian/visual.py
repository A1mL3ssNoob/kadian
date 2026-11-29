"""What the picture does, frame by frame: how much it changes from the frame before, where the
hard cuts are and where something else jumps out (a flash, an element popping in, a fast move).

The change score of frame i is the mean absolute difference from frame i-1 on a small grey copy
(0-255 scale) plus a third of the biggest change inside any one block of a 6 x 8 grid, so a small
element that appears still counts. An event is a frame whose change stands out from the frames
around it; its strength is that prominence on a fixed scale (40 = 1.0, about a full cut), so
numbers mean the same thing from one video to the next.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import media

STRENGTH_SCALE = 40.0


@dataclass
class Picture:
    fps: float
    n: int
    width: int
    height: int
    change: np.ndarray  # per frame
    diff: np.ndarray
    local: np.ndarray
    luma: np.ndarray
    variable_rate: bool = False
    events: list = field(default_factory=list)

    @property
    def duration(self) -> float:
        return self.n / self.fps

    def frame(self, t: float) -> int:
        return int(round(t * self.fps))

    def around(self, f: int, before: int | None = None, after: int | None = None):
        """(frame with the biggest change near f, its prominence-based strength). By default it
        looks a quarter of a second back (a move that eases into the beat peaks early) and a
        tenth of a second ahead."""
        before = int(round(0.27 * self.fps)) if before is None else before
        after = max(2, int(round(0.1 * self.fps))) if after is None else after
        lo, hi = max(1, f - before), min(self.n - 1, f + after)
        if hi < lo:
            return f, 0.0
        j = lo + int(np.argmax(self.change[lo : hi + 1]))
        return j, _strength(self.change, j)


def _baseline(s: np.ndarray, i: int, half: int = 6) -> float:
    lo, hi = max(0, i - half), min(len(s), i + half + 1)
    ring = np.r_[s[lo : max(lo, i - 1)], s[min(hi, i + 2) : hi]]
    return float(np.median(ring)) if len(ring) else 0.0


def _strength(s: np.ndarray, i: int) -> float:
    return float(np.clip((s[i] - _baseline(s, i)) / STRENGTH_SCALE, 0, 1.5))


def analyze(path, fps: float | None = None) -> Picture:
    f = media.video_features(path, fps=fps)
    diff, local = f["diff"], f["local"]
    change = diff + local / 3.0
    pic = Picture(fps=f["fps"], n=f["n"], width=f["width"], height=f["height"], change=change, diff=diff,
                  local=local, luma=f["luma"], variable_rate=f["variable_rate"])
    pic.events = find_events(pic)
    return pic


def find_events(pic: Picture, min_strength: float = 0.06) -> list[dict]:
    s, d = pic.change, pic.diff
    out = []
    for i in range(1, len(s)):
        nxt = s[i + 1] if i + 1 < len(s) else -1.0
        if not (s[i] >= s[i - 1] and s[i] > nxt):
            continue
        st = _strength(s, i)
        if st < min_strength:
            continue
        base_d = _baseline(d, i)
        neighbours = max(d[i - 1], d[i + 1] if i + 1 < len(d) else 0.0)
        cut = d[i] >= max(8.0, 4 * base_d + 3) and d[i] >= 2.5 * neighbours
        out.append({"frame": i, "t": round(i / pic.fps, 4), "kind": "cut" if cut else "change", "strength": round(st, 3),
                    "change": round(float(s[i]), 2)})
    return out


def table(pic: Picture, t0: float, t1: float) -> list[dict]:
    i0, i1 = max(0, pic.frame(t0)), min(pic.n - 1, pic.frame(t1))
    return [{"frame": i, "t": round(i / pic.fps, 4), "change": round(float(pic.change[i]), 2), "luma": round(float(pic.luma[i]), 1)}
            for i in range(i0, i1 + 1)]
