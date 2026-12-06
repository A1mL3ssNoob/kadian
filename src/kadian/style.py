"""Reference video editorial pacing extractor and cross-track style transfer profile."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from . import media, music as music_mod, visual
from .i18n import tr


class StyleError(ValueError):
    pass


def load_style(src) -> dict:
    if isinstance(src, dict):
        return dict(src)
    p = Path(src)
    if not p.is_file():
        raise StyleError(tr(f"Style file not found: {src}", f"找不到节奏风格文件：{src}"))
    try:
        obj = json.loads(p.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise StyleError(tr(f"Invalid style JSON {src}: {e}", f"节奏风格 JSON 格式无效 {src}：{e}")) from e
    if not isinstance(obj, dict) or "phase_density" not in obj:
        raise StyleError(tr(f"{src} is not a valid kadian style profile.", f"{src} 不是有效的 kadian 节奏风格文件。"))
    return obj


def extract_style(video, music=None, fps: float | None = None) -> dict:
    """Analyze a reference cut video to extract its pacing arc, shot durations, and flash-cut FX style."""
    pic = visual.analyze(video, fps=fps)
    dur = max(0.1, float(pic.duration))
    cuts = []
    min_gap = max(1, int(round(0.15 * pic.fps)))
    for e in pic.events:
        is_cut = e["kind"] == "cut" or (
            float(e.get("strength", 0.0)) >= 0.70 and float(e.get("hist_diff", 0.0)) >= 35.0
        )
        if not is_cut:
            continue
        if cuts and e["frame"] - cuts[-1]["frame"] < min_gap:
            continue
        cuts.append(e)

    bounds = [0.0] + [float(c["t"]) for c in cuts if 0.05 < float(c["t"]) < dur - 0.05] + [dur]
    shot_durs = [max(0.05, b - a) for a, b in zip(bounds, bounds[1:])]
    asl_s = float(np.mean(shot_durs)) if shot_durs else dur
    med_s = float(np.median(shot_durs)) if shot_durs else dur
    min_s = float(min(shot_durs)) if shot_durs else dur
    max_s = float(max(shot_durs)) if shot_durs else dur

    # Flash / black-flash transitions on cut frames
    flash_cnt = 0
    for c in cuts:
        f = int(c["frame"])
        pre = float(np.median(pic.luma[max(0, f - 4) : f])) if f > 0 else float(pic.luma[f])
        cur_l = float(pic.luma[min(pic.n - 1, f)])
        if cur_l - pre > 25.0 or (pre - cur_l > 25.0 and cur_l < 15.0):
            flash_cnt += 1
    flash_ratio = round(flash_cnt / len(cuts), 3) if cuts else 0.0

    # Relative pacing density across 4 timeline phases
    avg_rate = max(0.05, len(cuts) / dur)
    phases = {
        "intro": (0.0, 0.20 * dur),
        "build": (0.20 * dur, 0.50 * dur),
        "climax": (0.50 * dur, 0.85 * dur),
        "outro": (0.85 * dur, dur),
    }
    phase_density: dict[str, float] = {}
    for pname, (t0, t1) in phases.items():
        span = max(0.1, t1 - t0)
        cnt = sum(1 for c in cuts if t0 <= float(c["t"]) < t1)
        rel = (cnt / span) / avg_rate
        phase_density[pname] = round(float(np.clip(rel, 0.35, 2.5)), 3)

    # Measure tempo of reference if music given or audio track exists
    ref_bpm = None
    shot_beats_med = None
    mus = None
    if music is not None:
        mus = music_mod.analyze_file(music)
    else:
        info = media.probe(video)
        if info["audio"] is not None:
            try:
                ax = media.load_audio(video, music_mod.SR)
                mus = music_mod.analyze(ax, music_mod.SR, source=str(video))
            except media.MediaError:
                mus = None
    if mus is not None and mus.grid is not None:
        ref_bpm = round(float(mus.grid.bpm), 3)
        shot_beats_med = round(med_s / max(0.1, float(mus.grid.beat)), 2)

    rec_pace = "fast" if asl_s < 1.1 else ("slow" if asl_s > 2.6 else "medium")
    rec_fx = "flash" if flash_ratio >= 0.25 else "none"

    return {
        "source": str(video),
        "duration": round(dur, 4),
        "fps": round(float(pic.fps), 3),
        "cuts": len(cuts),
        "cuts_per_10s": round(len(cuts) / dur * 10.0, 2),
        "asl_s": round(asl_s, 3),
        "median_shot_s": round(med_s, 3),
        "min_shot_s": round(min_s, 3),
        "max_shot_s": round(max_s, 3),
        "flash_ratio": flash_ratio,
        "ref_bpm": ref_bpm,
        "shot_beats_median": shot_beats_med,
        "phase_density": phase_density,
        "recommended_pace": rec_pace,
        "recommended_fx": rec_fx,
    }


def format_style(st: dict) -> str:
    pd = st["phase_density"]
    bpm_s = f", ref {st['ref_bpm']:.1f} BPM (~{st['shot_beats_median']:g} beats/shot)" if st.get("ref_bpm") else ""
    return tr(
        f"style {st['source']}: {st['duration']:.2f}s, {st['cuts']} cuts, median shot {st['median_shot_s']:.2f}s (pace={st['recommended_pace']}, fx={st['recommended_fx']}){bpm_s}\n"
        f"  phase density: intro={pd['intro']:.2f}x  build={pd['build']:.2f}x  climax={pd['climax']:.2f}x  outro={pd['outro']:.2f}x  (flash={st['flash_ratio']:.0%})",
        f"节奏模板 {st['source']}：{st['duration']:.2f} 秒，{st['cuts']} 处硬切，中位镜头时长 {st['median_shot_s']:.2f} 秒（节奏={st['recommended_pace']}，特效={st['recommended_fx']}）{bpm_s}\n"
        f"  四阶段切点密度倍率：前奏={pd['intro']:.2f}x  铺垫={pd['build']:.2f}x  高潮={pd['climax']:.2f}x  收尾={pd['outro']:.2f}x（闪切占比 {st['flash_ratio']:.0%}）",
    )
