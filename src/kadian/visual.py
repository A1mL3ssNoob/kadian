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
    hist_diff: np.ndarray = field(default_factory=lambda: np.zeros(0))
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
                  local=local, luma=f["luma"], hist_diff=f.get("hist_diff", np.zeros_like(diff)),
                  variable_rate=f["variable_rate"])
    pic.events = find_events(pic)
    return pic


def find_events(pic: Picture, min_strength: float = 0.06) -> list[dict]:
    s, d = pic.change, pic.diff
    h = pic.hist_diff if len(pic.hist_diff) == len(s) else np.zeros_like(s)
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
        pixel_cut = d[i] >= max(8.0, 4 * base_d + 3) and d[i] >= 2.5 * neighbours
        base_h = _baseline(h, i)
        h_neigh = max(h[i - 1], h[i + 1] if i + 1 < len(h) else 0.0)
        hist_cut = h[i] >= max(30.0, 4 * base_h + 12.0) and h[i] >= 2.2 * h_neigh and d[i] >= 6.0
        cut = pixel_cut or hist_cut
        out.append({"frame": i, "t": round(i / pic.fps, 4), "kind": "cut" if cut else "change", "strength": round(st, 3),
                    "change": round(float(s[i]), 2), "hist_diff": round(float(h[i]), 1)})
    return out


def inspect_clip(path, fps: float | None = None, top_peaks: int = 8) -> dict:
    """Analyze a source video clip BEFORE cutting it into a montage:
    finds usable active bounds (skipping leading/trailing black or frozen frames),
    hidden internal hard cuts (common in stock/AI-generated clips), and top motion/action peaks
    whose frames can be aligned to a beat."""
    pic = analyze(path, fps=fps)
    n = pic.n
    # Usable range: frames that are neither near-black nor dead-frozen at head/tail
    active = [i for i in range(n) if pic.luma[i] >= 8.0 and (i == 0 or pic.change[i] >= 0.35 or (i + 1 < n and pic.change[i + 1] >= 0.35))]
    if active:
        a0, a1 = active[0], active[-1]
    else:
        a0, a1 = 0, max(0, n - 1)

    internal_cuts = [e for e in pic.events if e["kind"] == "cut" and 1 < e["frame"] < n - 1]
    # Motion / action peaks (non-cut peaks or big visual shifts spaced >= 0.35s apart)
    min_gap = max(1, int(round(0.35 * pic.fps)))
    cands = sorted(pic.events, key=lambda e: -e["strength"])
    peaks = []
    for e in cands:
        if e["kind"] == "cut":
            continue
        if len(peaks) >= top_peaks:
            break
        if all(abs(e["frame"] - p["frame"]) >= min_gap for p in peaks):
            peaks.append(e)
    peaks.sort(key=lambda e: e["frame"])

    # Segments bounded by internal cuts so AI can pick a clean cut-free sub-clip
    bounds = [a0] + [c["frame"] for c in internal_cuts if a0 < c["frame"] < a1] + [a1 + 1]
    segments = []
    for s0, s1 in zip(bounds, bounds[1:]):
        dur = (s1 - s0) / pic.fps
        if dur >= 0.1:
            seg_d = pic.change[s0:s1]
            segments.append({
                "start_frame": int(s0), "end_frame": int(s1),
                "start_t": round(s0 / pic.fps, 4), "end_t": round(s1 / pic.fps, 4),
                "duration": round(dur, 4),
                "mean_motion": round(float(seg_d.mean()) if len(seg_d) else 0.0, 2),
            })

    return {
        "path": str(path),
        "fps": pic.fps,
        "frames": n,
        "duration": round(pic.duration, 4),
        "width": pic.width,
        "height": pic.height,
        "variable_rate": pic.variable_rate,
        "active": {"start_frame": int(a0), "end_frame": int(a1), "start_t": round(a0 / pic.fps, 4), "end_t": round(a1 / pic.fps, 4)},
        "internal_cuts": internal_cuts,
        "segments": segments,
        "action_peaks": peaks,
    }


def table(pic: Picture, t0: float, t1: float) -> list[dict]:
    i0, i1 = max(0, pic.frame(t0)), min(pic.n - 1, pic.frame(t1))
    return [{"frame": i, "t": round(i / pic.fps, 4), "change": round(float(pic.change[i]), 2), "luma": round(float(pic.luma[i]), 1)}
            for i in range(i0, i1 + 1)]
