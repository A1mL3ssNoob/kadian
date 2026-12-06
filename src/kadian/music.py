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
from pathlib import Path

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
    breaks: list = field(default_factory=list)  # quiet dips / pre-drop cutouts
    buildups: list = field(default_factory=list)  # rising spans preceding drops/peaks
    endings: list = field(default_factory=list)  # hard stops and clean phrase endings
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


def analyze_file(path, bpm=None, meter=4, bar_line=None, offset: float = 0.0, stems=None) -> Music:
    m = analyze(load(path, SR, offset), SR, bpm, meter, bar_line, source=str(path))
    if stems:
        attach_stems(m, stems, offset=offset)
    return m


def attach_stems(m: Music, stem_dir, offset: float = 0.0) -> None:
    """Enrich accents with exact stem roles (kick / snare / hat / bass / other / vocals) when
    Demucs or other stem wavs are available."""
    d = Path(stem_dir)
    if not d.is_dir() or not m.accents:
        return
    stem_hits: dict[str, list[tuple[float, float, str]]] = {}
    for name in ("drums", "bass", "vocals", "other"):
        p = d / f"{name}.wav"
        if not p.is_file():
            continue
        x = load(p, SR, offset)
        on = onsets_mod.detect(x, SR)
        items = []
        for t, s, b in zip(on.times, on.strength, on.band):
            if s < 0.15:
                continue
            if name == "drums":
                role = "kick" if b == "low" else ("snare" if b == "mid" else "hat")
            else:
                role = name
            items.append((float(t), float(s), role))
        if items:
            stem_hits[name] = items
    if not stem_hits:
        return
    # Match each accent to stem hits within 25 ms; drums take priority over harmonic stems
    # for percussion roles, while keeping secondary roles in `roles`.
    prio = {"kick": 5, "snare": 4, "bass": 3, "vocals": 2, "other": 2, "hat": 1}
    for a in m.accents:
        t0 = a["t"]
        matched = []
        for items in stem_hits.values():
            best = None
            for t, s, role in items:
                dt = abs(t - t0)
                if dt <= 0.025 and (best is None or s > best[1]):
                    best = (t, s, role)
            if best is not None:
                matched.append(best)
        if not matched:
            continue
        matched.sort(key=lambda item: (prio.get(item[2], 0), item[1]), reverse=True)
        a["role"] = matched[0][2]
        roles = []
        for _, _, r in matched:
            if r not in roles:
                roles.append(r)
        a["roles"] = roles
        if a["role"] == "kick":
            a["band"] = "low"
        elif a["role"] == "snare":
            a["band"] = "mid"
        elif a["role"] == "hat" and len(roles) == 1:
            a["band"] = "high"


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
        # Per-section beat trust: measure how strongly attacks in this section adhere to the beat grid
        # AND confirm real percussive transient flux exists (pure ambient pads normalize FFT ripples).
        sec_env_mask = (ft >= sc["t"]) & (ft < sc["end"])
        sec_flux_q98 = float(np.quantile(on.env[sec_env_mask], 0.98)) if sec_env_mask.any() else 0.0
        percussive = sec_flux_q98 >= 2.5
        sec_mask = (on.times >= sc["t"]) & (on.times < sc["end"]) & (on.strength >= 0.15)
        sec_times = on.times[sec_mask]
        if len(sec_times) > 0:
            on_grid_cnt = sum(1 for t in sec_times if g.grid_label(float(t)) in ("bar", "beat", "8th", "16th"))
            on_grid_ratio = on_grid_cnt / len(sec_times)
        else:
            on_grid_ratio = 0.0
        if not percussive:
            on_grid_ratio = min(on_grid_ratio, 0.25)
        sc["beat_confidence"] = round(float(on_grid_ratio), 2)
        sc["mode"] = (
            "phrase_flow"
            if (not percussive) or sc["hits_per_bar"] < 2.0 or sc["energy"] in ("low", "silent") or (on_grid_ratio < 0.45 and sc["hits_per_bar"] < 4.0)
            else "beat_cut"
        )
    m.sections = secs

    # drops: the level and the bass jump up on a bar line after quieter bars, and stay up
    drops = []
    for i in range(1, len(bars)):
        rise = (lev[i] - lev[i - 1]) + 0.5 * (bass[i] - bass[i - 1])
        stays = lev[i : i + 2].mean() >= top - 6
        if rise >= 4.0 and stays:
            drops.append({"bar": bars[i]["bar"], "t": bars[i]["t"], "rise_db": round(float(rise), 1)})
    m.drops = drops

    # breaks / cutouts: bars where energy dips sharply after louder bars (especially right before a drop)
    drop_bars = {d["bar"] for d in drops}
    breaks = []
    i = 1
    while i < len(bars):
        dip = (lev[i - 1] - lev[i]) + 0.4 * (bass[i - 1] - bass[i])
        quiet = bars[i]["hits"] <= 2 or bars[i]["energy"] in ("low", "silent")
        if dip >= 4.5 and (quiet or lev[i] <= top - 8):
            j = i
            while j + 1 < len(bars) and lev[j + 1] <= lev[i] + 2.5 and bars[j + 1]["bar"] not in drop_bars:
                j += 1
            end_bar = bars[j]["bar"]
            breaks.append({
                "from_bar": bars[i]["bar"],
                "bars": j - i + 1,
                "t": bars[i]["t"],
                "end": round(float(bars[j]["t"] + bar_len), 4),
                "drop_db": round(float(lev[i - 1] - lev[i : j + 1].min()), 1),
                "before_drop": (end_bar + 1) in drop_bars,
            })
            i = j + 1
        else:
            i += 1
    # Also detect half-bar cutouts right before a drop (the beat stops for 1-2 beats before impact)
    for d in drops:
        t_drop = d["t"]
        t_pre0, t_pre1 = t_drop - g.beat * 1.5, t_drop - 0.04
        if t_pre0 > 0 and not any(abs(b["end"] - t_drop) < g.beat for b in breaks):
            sel_pre = (ft >= t_pre0) & (ft < t_pre1)
            sel_bar = (ft >= t_drop - bar_len) & (ft < t_pre0)
            if sel_pre.any() and sel_bar.any():
                dip_db = float(_db(p[sel_bar].mean()) - _db(p[sel_pre].mean()))
                if dip_db >= 8.0:
                    breaks.append({
                        "from_bar": d["bar"] - 1,
                        "bars": 0.5,
                        "t": round(float(t_pre0), 4),
                        "end": round(float(t_drop), 4),
                        "drop_db": round(dip_db, 1),
                        "before_drop": True,
                        "kind": "cutout",
                    })
    breaks.sort(key=lambda b: b["t"])
    m.breaks = breaks

    # build-ups: 2-4 bar rising spans immediately preceding a drop or peak section
    peak_starts = {sc["from_bar"] for sc in secs if sc["energy"] == "peak"}
    target_bars = drop_bars | peak_starts
    buildups = []
    used_buildup_bars: set[int] = set()
    for ti in range(2, len(bars)):
        if bars[ti]["bar"] not in target_bars:
            continue
        for span_len in (4, 3, 2):
            s_idx = ti - span_len
            if s_idx < 0:
                continue
            if any(bars[k]["bar"] in used_buildup_bars for k in range(s_idx, ti)):
                continue
            l_span = lev[s_idx:ti]
            h_span = dens[s_idx:ti]
            if l_span[-1] < l_span[0] - 0.5 or (len(l_span) > 1 and l_span[-1] < float(np.max(l_span[:-1])) - 1.5 and h_span[-1] <= h_span[0]):
                continue
            l_mono = bool(all(b >= a - 0.3 for a, b in zip(l_span, l_span[1:])) and (l_span[-1] - l_span[0] >= 1.5))
            l_rise = bool(l_span[-1] - l_span[0] >= 2.5)
            h_mono = bool(all(b >= a for a, b in zip(h_span, h_span[1:])) and h_span[-1] >= max(h_span[0] * 1.5, h_span[0] + 2))
            h_rise = bool(h_span[0] > 0 and h_span[-1] >= h_span[0] * 1.5 and l_span[-1] >= l_span[0])
            if l_mono or l_rise or h_mono or h_rise:
                for k in range(s_idx, ti):
                    used_buildup_bars.add(bars[k]["bar"])
                buildups.append({
                    "from_bar": bars[s_idx]["bar"],
                    "to_bar": bars[ti - 1]["bar"],
                    "bars": span_len,
                    "t": bars[s_idx]["t"],
                    "end": round(float(bars[ti - 1]["t"] + bar_len), 4),
                    "before_drop": bars[ti]["bar"] in drop_bars,
                })
                break
    buildups.sort(key=lambda b: b["t"])
    m.buildups = buildups

    # natural endings / hard stops
    endings_map: dict[int, dict] = {}
    for idx_b, t_bl in enumerate(lines):
        bar_num = idx_b + 1
        t_bar = float(t_bl)
        down_hit = bool(((np.abs(on.times - t_bar) <= 0.06) & (on.strength >= 0.25)).any())
        if not down_hit:
            continue
        pre_sel = (ft >= t_bar - g.beat * 2.0) & (ft < t_bar - 0.04)
        hit_sel = (ft >= t_bar - 0.02) & (ft < t_bar + 0.15)
        tail_sel = (ft >= t_bar + g.beat * 1.5) & (ft < min(m.duration, t_bar + bar_len))
        if tail_sel.any() and (hit_sel.any() or pre_sel.any()):
            ref_db = max(
                _db(p[hit_sel].mean()) if hit_sel.any() else -99.0,
                _db(p[pre_sel].mean()) if pre_sel.any() else -99.0,
            )
            tail_db = _db(p[tail_sel].mean())
            later_hits = bool(((on.times > t_bar + 0.15) & (on.times < t_bar + bar_len - 0.05) & (on.strength >= 0.25)).any())
            if ref_db - tail_db >= 10.0 and not later_hits:
                endings_map[bar_num] = {"bar": bar_num, "t": round(t_bar, 4), "kind": "hard_stop"}
    for sc in secs:
        if sc["energy"] not in ("high", "peak") or sc["bars"] < 2:
            continue
        end_bar = sc["from_bar"] + sc["bars"] - 1
        if end_bar <= len(lines) and end_bar not in endings_map:
            t_end_bar = float(lines[end_bar - 1])
            if bool(((np.abs(on.times - t_end_bar) <= 0.06) & (on.strength >= 0.2)).any()):
                endings_map[end_bar] = {"bar": end_bar, "t": round(t_end_bar, 4), "kind": "phrase_end"}
    m.endings = [endings_map[k] for k in sorted(endings_map)]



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
    # structural: the strongest hit right at the start of each drop and each section (drops take priority)
    marks = [(d["t"], "drop") for d in m.drops] + [(sc["t"], "section") for sc in m.sections[1:]]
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


# ---------------------------------------------------------------- brief (AI compact summary)

def build_brief(m: Music, fps: float | None = None, pace: str | None = None, clips: int | None = None,
                arc: bool = False, speech=None, lead_ms: float = 0.0, style=None) -> dict:
    """One compact dictionary combining tempo, form, drops, breaks, buildups, endings, structural hits and
    (optionally) a suggested cue skeleton, so an AI does not have to juggle three JSON files."""
    g = m.grid
    warnings = []
    if g is None:
        warnings.append("no_beat_grid")
    else:
        if not g.steady:
            warnings.append("tempo_moves")
        if getattr(g, "tempo_shift", False):
            warnings.append("tempo_shift")
        if g.downbeat_confidence < 0.2:
            warnings.append("low_bar_line_confidence")
        if g.half_hint:
            warnings.append(f"maybe_half_tempo:{g.half_hint:.3f}")

    def _f(t: float):
        return int(round(t * fps)) if fps else None

    sections = []
    for s in m.sections:
        row = dict(s)
        if fps:
            row["frame"] = _f(s["t"])
            row["end_frame"] = _f(s["end"])
        sections.append(row)

    drops = []
    for d in m.drops:
        row = dict(d)
        if fps:
            row["frame"] = _f(d["t"])
        drops.append(row)

    breaks = []
    for b in m.breaks:
        row = dict(b)
        if fps:
            row["frame"] = _f(b["t"])
            row["end_frame"] = _f(b["end"])
        breaks.append(row)

    buildups = []
    for bu in getattr(m, "buildups", []):
        row = dict(bu)
        if fps:
            row["frame"] = _f(bu["t"])
            row["end_frame"] = _f(bu["end"])
        buildups.append(row)

    endings = []
    for ed in getattr(m, "endings", []):
        row = dict(ed)
        if fps:
            row["frame"] = _f(ed["t"])
        endings.append(row)

    tier1 = []
    for a in m.accents:
        if a["tier"] == 1:
            row = dict(a)
            if fps:
                row["frame"] = _f(a["t"])
            tier1.append(row)

    tier2 = []
    for a in m.accents:
        if a["tier"] <= 2:
            row = dict(a)
            if fps:
                row["frame"] = _f(a["t"])
            tier2.append(row)

    out = {
        "file": m.source,
        "duration": round(m.duration, 4),
        "fps": fps,
        "warnings": warnings,
        "tempo": None if g is None else {
            "bpm": round(g.bpm, 4),
            "steady": g.steady,
            "tempo_shift": bool(getattr(g, "tempo_shift", False)),
            "meter": g.meter,
            "beat_seconds": round(g.beat, 6),
            "bar_seconds": round(g.beat * g.meter, 6),
            "beat_frames": round(g.beat * fps, 3) if fps else None,
            "bar_frames": round(g.beat * g.meter * fps, 2) if fps else None,
            "first_beat": round(g.first_beat, 4),
            "first_bar_line": round(float(g.bar_lines[0]), 4) if len(g.bar_lines) else None,
            "bars_total": len(m.bars),
            "downbeat_confidence": round(g.downbeat_confidence, 2),
            "residual_ms": round(g.resid_ms, 2),
            "maybe_half_tempo": round(g.half_hint, 3) if g.half_hint else None,
        },
        "sections": sections,
        "drops": drops,
        "breaks": breaks,
        "buildups": buildups,
        "endings": endings,
        "tier1": tier1,
        "tier2_count": len(tier2),
    }
    if pace or clips or arc or style is not None:
        from . import plan as plan_mod

        out["suggested_plan"] = plan_mod.suggest_plan(
            m, fps=fps, pace=pace or "medium", clips=clips,
            arc=arc, speech=speech, lead_ms=lead_ms, style=style,
        )
    return out


def format_brief(b: dict) -> str:
    from .i18n import tr

    lines = []
    tp = b["tempo"]
    fps = b["fps"]
    if tp:
        fr_info = tr(f", 1 beat = {tp['beat_frames']:.2f}f, 1 bar = {tp['bar_frames']:.1f}f @ {fps:g}fps",
                     f"，1 拍 = {tp['beat_frames']:.2f} 帧，1 小节 = {tp['bar_frames']:.1f} 帧（{fps:g}fps）") if fps else ""
        lines.append(tr(
            f"{b['file']}: {b['duration']:.2f}s, {tp['bpm']:.3f} BPM ({'steady' if tp['steady'] else 'MOVES'}), {tp['bars_total']} bars, bar 1 at {tp['first_bar_line']:.3f}s{fr_info}",
            f"{b['file']}：{b['duration']:.2f} 秒，{tp['bpm']:.3f} BPM（{'速度稳定' if tp['steady'] else '速度在变'}），共 {tp['bars_total']} 小节，第 1 小节线在 {tp['first_bar_line']:.3f} 秒{fr_info}",
        ))
    else:
        lines.append(tr(f"{b['file']}: {b['duration']:.2f}s, no beat grid found.", f"{b['file']}：{b['duration']:.2f} 秒，未找到拍子网格。"))

    if b["warnings"]:
        lines.append(tr("warnings: ", "注意：") + ", ".join(b["warnings"]))

    en = {"peak": tr("peak", "最强"), "high": tr("high", "强"), "mid": tr("mid", "中"), "low": tr("low", "弱"), "silent": tr("silent", "静音")}
    if b["sections"]:
        lines.append("")
        lines.append(tr("form (sections):", "段落结构："))
        for s in b["sections"]:
            fr = f" f{s['frame']}-f{s['end_frame']}" if fps else ""
            mode_tag = " [phrase_flow]" if s.get("mode") == "phrase_flow" else ""
            lines.append(tr(
                f"  {s['label']}  bars {s['from_bar']:>2}-{s['from_bar'] + s['bars'] - 1:<2}  {s['t']:7.3f}-{s['end']:7.3f}s{fr}  {en[s['energy']]:<6} {s['level']:5.1f}dB  {s['hits_per_bar']:.0f} hits/bar{mode_tag}",
                f"  {s['label']}  第 {s['from_bar']:>2}-{s['from_bar'] + s['bars'] - 1:<2} 小节  {s['t']:7.3f}-{s['end']:7.3f} 秒{fr}  {en[s['energy']]:<4} {s['level']:5.1f}dB  每小节 {s['hits_per_bar']:.0f} 个起音{mode_tag}",
            ))

    if b["drops"]:
        lines.append(tr("drops: ", "高潮进入点：") + ", ".join(
            f"bar {d['bar']} {d['t']:.3f}s" + (f" (f{d['frame']})" if fps else "") + f" (+{d['rise_db']:.0f}dB)"
            for d in b["drops"]
        ))
    if b["breaks"]:
        lines.append(tr("breaks/cutouts: ", "间歇/留白：") + ", ".join(
            f"bar {x['from_bar']} {x['t']:.3f}-{x['end']:.3f}s (-{x['drop_db']:.0f}dB"
            + (tr(", before drop", "，高潮前留白") if x.get("before_drop") else "") + ")"
            for x in b["breaks"]
        ))
    if b.get("buildups"):
        lines.append(tr("build-ups: ", "情绪爬坡段：") + ", ".join(
            f"bars {x['from_bar']}-{x['to_bar']} {x['t']:.3f}-{x['end']:.3f}s"
            + (tr(" (before drop)", "（高潮前）") if x.get("before_drop") else "")
            for x in b["buildups"]
        ))
    if b.get("endings"):
        lines.append(tr("natural endings: ", "自然收尾点：") + ", ".join(
            f"bar {x['bar']} {x['t']:.3f}s ({x['kind']})" for x in b["endings"]
        ))
    if b["tier1"]:
        lines.append("")
        lines.append(tr("structural anchors (tier 1):", "结构重拍（第 1 层锚点）："))
        for a in b["tier1"]:
            fr = f" f{a['frame']:<5d}" if fps else ""
            pos = f"bar {a['bar']}." + f"{a['beat']:.2f}".rstrip("0").rstrip(".") if "bar" in a else ""
            role = a.get("role") or a["band"]
            lines.append(f"  {a['t']:7.3f}s{fr}  {pos:<10} {role:<6} {a.get('why', '')}")

    if "suggested_plan" in b:
        ms = b["suggested_plan"]["moments"]
        lines.append("")
        lines.append(tr(f"suggested cue skeleton ({len(ms)} moments, all on real hits):", f"推荐卡点骨架（{len(ms)} 个，全部落在真实起音上）："))
        for m in ms:
            fr = f" f{m['frame']:<5d}" if fps else ""
            lines.append(f"  {m['t']:7.3f}s{fr}  w={m['weight']}  t{m['tier']}  {m['name']}")
    return "\n".join(lines)


# ---------------------------------------------------------------- text helpers

def spark(vals, lo, hi) -> str:
    out = ""
    for v in vals:
        k = int((v - lo) / (hi - lo + 1e-9) * (len(RAMP) - 1) + 0.5)
        out += RAMP[max(0, min(len(RAMP) - 1, k))]
    return out
