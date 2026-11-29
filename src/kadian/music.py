"""Everything kadian knows about a piece of music: attacks, beat grid, the form bar by bar, and
which attacks matter most.

Accent tiers - what a cut or a visual hit should answer to:
  tier 1: structural hits - the first hit of a section or a drop, and the very strongest hits on
          beats. The biggest visual moments (a cut to a new scene, the title) belong here.
  tier 2: strong hits (kicks, snares, loud notes). Ordinary cuts and hits go here.
  tier 3: everything else (hats, ghost notes). Small things only, or nothing.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import media, onsets as onsets_mod, tempo as tempo_mod
from .onsets import Onsets
from .tempo import Grid

SR = 22050
RAMP = " .:-=+*#%@"


@dataclass
class Music:
    duration: float
    onsets: Onsets
    grid: Grid | None
    bars: list = field(default_factory=list)  # per bar: t, level, bass, highs, hits
    sections: list = field(default_factory=list)
    drops: list = field(default_factory=list)
    accents: list = field(default_factory=list)  # every attack with its tier
    source: str = ""

    def strong(self, max_tier: int = 2) -> list:
        return [a for a in self.accents if a["tier"] <= max_tier]

    def nearest(self, t: float, max_tier: int = 3, within: float = 1.0, min_strength: float = 0.0):
        best = None
        for a in self.accents:
            if a["tier"] <= max_tier and a["strength"] >= min_strength:
                d = a["t"] - t
                if abs(d) <= within and (best is None or abs(d) < abs(best["t"] - t)):
                    best = a
        return best


def load(path, sr: int = SR, offset: float = 0.0) -> np.ndarray:
    """Mono audio at sr. `offset` > 0 means the music starts that many seconds into the video:
    silence is put in front so times are on the video's clock."""
    x = media.load_audio(path, sr)
    if offset > 0:
        x = np.r_[np.zeros(int(round(offset * sr))), x]
    elif offset < 0:
        x = x[int(round(-offset * sr)) :]
    return x


def analyze(x: np.ndarray, sr: int = SR, bpm: float | None = None, meter: int = 4, bar_line: float | None = None, source: str = "") -> Music:
    on = onsets_mod.detect(x, sr)
    grid = tempo_mod.analyze(x, sr, on, bpm_hint=bpm, meter=meter, bar_line=bar_line)
    m = Music(duration=len(x) / sr, onsets=on, grid=grid, source=source)
    if grid is not None:
        _form(m)
    _tiers(m)
    return m


def analyze_file(path, bpm=None, meter=4, bar_line=None, offset: float = 0.0) -> Music:
    return analyze(load(path, SR, offset), SR, bpm, meter, bar_line, source=str(path))


# ---------------------------------------------------------------- form

def _form(m: Music) -> None:
    on, g = m.onsets, m.grid
    lines = list(g.bar_lines)
    if not len(lines):
        return
    # bars before the first bar line (pickup) are left out; the last bar may be partial
    bar_len = g.beat * g.meter
    edges = lines + [lines[-1] + bar_len]
    ft = on.frame_times
    p = 10 ** (on.rms_db / 10)
    pb = 10 ** (on.bass_db / 10)
    ph = 10 ** (on.highs_db / 10)
    bars = []
    for i in range(len(edges) - 1):
        a, b = edges[i], min(edges[i + 1], m.duration)
        if b - a < bar_len * 0.5:
            break
        sel = (ft >= a) & (ft < b)
        if not sel.any():
            break
        hits = int(((on.times >= a) & (on.times < b) & (on.strength >= 0.15)).sum())
        bars.append({
            "bar": i + 1,
            "t": round(float(a), 4),
            "level": round(_db(p[sel].mean()), 1),
            "bass": round(_db(pb[sel].mean()), 1),
            "highs": round(_db(ph[sel].mean()), 1),
            "hits": hits,
        })
    m.bars = bars
    if not bars:
        return
    top = max(b["level"] for b in bars)
    floor = top - 30  # differences between near-silent bands mean nothing
    raw = {k: np.array([b[k] for b in bars]) for k in ("level", "bass", "highs")}
    lev, bass, highs = (np.maximum(raw[k], floor) for k in ("level", "bass", "highs"))
    dens = np.array([b["hits"] for b in bars], float)
    for b in bars:
        b["energy"] = _energy(top, b["level"])

    # section boundaries: a bar that differs clearly from the bar before
    feat = np.stack([lev / 3.0, bass / 4.0, highs / 5.0, np.log1p(dens) * 0.8], axis=1)
    jump = np.r_[0, np.linalg.norm(np.diff(feat, axis=0), axis=1)]
    starts = [0] + [i for i in range(1, len(bars)) if jump[i] >= 1.5]
    secs = []
    for k, s0 in enumerate(starts):
        s1 = starts[k + 1] if k + 1 < len(starts) else len(bars)
        secs.append({
            "from_bar": bars[s0]["bar"], "bars": s1 - s0, "t": bars[s0]["t"],
            "end": round(float(bars[s1 - 1]["t"] + bar_len), 4),
            "level": round(_db((10 ** (raw["level"][s0:s1] / 10)).mean()), 1), "bass": round(_db((10 ** (raw["bass"][s0:s1] / 10)).mean()), 1),
            "highs": round(_db((10 ** (raw["highs"][s0:s1] / 10)).mean()), 1), "hits_per_bar": round(float(dens[s0:s1].mean()), 1),
        })
    # same letter for sections that sound alike
    protos: list[np.ndarray] = []
    for sc in secs:
        v = np.array([max(sc["level"], floor) / 3.0, max(sc["bass"], floor) / 4.0, max(sc["highs"], floor) / 5.0, np.log1p(sc["hits_per_bar"]) * 0.8])
        hit = next((i for i, pv in enumerate(protos) if np.linalg.norm(v - pv) < 1.0), None)
        if hit is None:
            protos.append(v)
            hit = len(protos) - 1
        sc["label"] = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[hit % 26]
        sc["energy"] = _energy(top, sc["level"])
    m.sections = secs

    # drops: the level and the bass jump up on a bar line after quieter bars, and stay up
    drops = []
    for i in range(1, len(bars)):
        rise = (lev[i] - lev[i - 1]) + 0.5 * (bass[i] - bass[i - 1])
        stays = lev[i : i + 2].mean() >= top - 6
        if rise >= 4.0 and stays:
            drops.append({"bar": bars[i]["bar"], "t": bars[i]["t"], "rise_db": round(float(rise), 1)})
    m.drops = drops



def _energy(top: float, level: float) -> str:
    d = top - level
    return "peak" if d <= 2.5 else "high" if d <= 6 else "mid" if d <= 12 else "low" if d <= 40 else "silent"


def _db(v: float) -> float:
    return float(10 * np.log10(max(float(v), 1e-12)))


# ---------------------------------------------------------------- accents

def _tiers(m: Music) -> None:
    on, g = m.onsets, m.grid
    acc = []
    for t, s, b, lv in zip(on.times, on.strength, on.band, on.level_db):
        a = {"t": round(float(t), 4), "strength": round(float(s), 3), "band": b, "db": round(float(lv), 1), "tier": 3, "why": ""}
        if g is not None:
            a["grid"] = g.grid_label(float(t))
            bar, beat = g.position(float(t))
            a["bar"], a["beat"] = bar, round(beat, 3)
        acc.append(a)
    if not acc:
        m.accents = acc
        return
    for a in acc:
        if a["strength"] >= 0.45:
            a["tier"] = 2
    # structural: the strongest hit right at the start of each section and each drop
    marks = [(sc["t"], "section") for sc in m.sections[1:]] + [(d["t"], "drop") for d in m.drops]
    if m.sections:
        marks.append((m.sections[0]["t"], "start"))
    for t0, why in marks:
        near = [a for a in acc if abs(a["t"] - t0) <= 0.06]
        if near:
            a = max(near, key=lambda e: e["strength"])
            if a["strength"] >= 0.2:
                a["tier"] = 1
                a["why"] = why if not a["why"] else a["why"]
    # and the strongest few on beats - only those that stand out from the beats around them
    # (inside a drop every beat is strong, and none of them is special)
    if g is not None:
        on_beat = [a for a in acc if a.get("grid") in ("bar", "beat")]
        bar_len = g.beat * g.meter
        k = max(3, len(m.bars) // 8)
        picked = 0
        for a in sorted(on_beat, key=lambda e: (-e["strength"], -e["db"])):
            if picked >= k:
                break
            around = [e["db"] for e in on_beat if abs(e["t"] - a["t"]) <= 2 * bar_len and e is not a]
            if around and a["db"] < max(around) + 1.5:
                continue
            picked += 1
            if a["tier"] != 1:
                a["tier"] = 1
                a["why"] = "strongest"
    m.accents = acc


# ---------------------------------------------------------------- text helpers

def spark(vals, lo, hi) -> str:
    out = ""
    for v in vals:
        k = int((v - lo) / (hi - lo + 1e-9) * (len(RAMP) - 1) + 0.5)
        out += RAMP[max(0, min(len(RAMP) - 1, k))]
    return out
