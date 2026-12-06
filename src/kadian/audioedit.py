"""Bar-accurate music editing and quick beat-click review previews.

LLMs reliably break beat grids when writing raw `ffmpeg acrossfade` chains because
crossfades shorten the timeline by the fade duration and smear the downbeat attack.
`conform()` cuts strictly on measured bar lines with a short equal-power crossfade that
finishes *before* the new bar's downbeat transient, keeping every bar length sample-exact,
then re-measures the output to confirm the beat grid survived intact.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from . import media, music as music_mod, onsets as onsets_mod, speech as speech_mod
from .i18n import tr

SR = 44100
BUILTIN_SFX = ("riser", "whoosh", "sub_drop", "hit", "tick")


class EditError(ValueError):
    pass


def parse_bar_ranges(spec: str, max_bar: int) -> list[tuple[int, int]]:
    """Parse '1-4,8-12,16' into 1-indexed inclusive (start_bar, end_bar) tuples."""
    ranges = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a_s, b_s = part.split("-", 1)
            try:
                a, b = int(a_s.strip()), int(b_s.strip())
            except ValueError as e:
                raise EditError(tr(f"Invalid bar range: {part!r}", f"无效的小节范围：{part!r}")) from e
        else:
            try:
                a = b = int(part)
            except ValueError as e:
                raise EditError(tr(f"Invalid bar number: {part!r}", f"无效的小节号：{part!r}")) from e
        if a < 1 or b < a or b > max_bar:
            raise EditError(tr(
                f"Bar range {a}-{b} is outside 1..{max_bar}.",
                f"小节范围 {a}-{b} 超出有效范围 1..{max_bar}。",
            ))
        ranges.append((a, b))
    if not ranges:
        raise EditError(tr("No bars specified.", "没有指定任何小节。"))
    return ranges


def choose_bars_for_duration(mus: music_mod.Music, target_duration: float, allow_loop: bool = False,
                             window: str = "start") -> list[tuple[int, int]]:
    """Pick a musically coherent sequence of whole bars closest to `target_duration`."""
    if window not in ("start", "best"):
        raise EditError(tr(f"window must be 'start' or 'best', not {window!r}.", f"window 只能是 'start' 或 'best'，不是 {window!r}。"))
    g = mus.grid
    if g is None or not mus.bars:
        raise EditError(tr("No beat grid found; cannot cut by whole bars.", "没有测出拍子网格，无法按整小节裁切。"))
    total = len(mus.bars)
    bar_len = g.beat * g.meter
    lead = float(mus.bars[0]["t"]) if window == "start" else 0.0
    need = max(1, int(round((target_duration - lead) / bar_len)))

    if need == total:
        return [(1, total)]

    if need > total:
        if not allow_loop:
            return [(1, total)]
        # Extend by repeating the highest-energy middle/groove section cleanly
        extra = need - total
        if mus.sections:
            groove = max(mus.sections, key=lambda s: (s["level"], s["bars"]))
            gs, ge = groove["from_bar"], groove["from_bar"] + groove["bars"] - 1
        else:
            gs, ge = 1, total
        out = [(1, ge)]
        while extra > 0:
            chunk = min(extra, ge - gs + 1)
            out.append((gs, gs + chunk - 1))
            extra -= chunk
        if ge < total:
            out.append((ge + 1, total))
        return out

    if window == "best":
        levels = [b["level"] for b in mus.bars]
        l_min, l_max = min(levels), max(levels)
        l_span = max(1e-6, l_max - l_min)
        sec_ends = {s["from_bar"] + s["bars"] - 1 for s in mus.sections}
        ending_bars = {e["bar"] for e in getattr(mus, "endings", [])}
        buildups = getattr(mus, "buildups", [])

        best_score = -1e9
        best_b0 = 1
        for b0 in range(1, total - need + 2):
            b1 = b0 + need - 1
            score = 0.0
            # Drop inside the window (preferring 20%..65% position so buildup/break precedes it)
            drops_in = [d["bar"] for d in mus.drops if b0 <= d["bar"] <= b1]
            if drops_in:
                drop_bonus = 0.0
                for db in drops_in:
                    pos = (db - b0) / max(1, need)
                    if 0.15 <= pos <= 0.68:
                        bonus = 3.0 - 0.3 * abs(pos - 0.38)
                    elif b0 < db <= b1:
                        bonus = 2.0
                    else:
                        bonus = 1.5
                    drop_bonus = max(drop_bonus, bonus)
                score += drop_bonus
            # Pre-drop break or buildup leading into the drop
            has_leadin = any(
                brk.get("before_drop") and brk["from_bar"] >= b0 and brk["from_bar"] <= b1
                for brk in mus.breaks
            ) or any(
                bu.get("before_drop") and bu["from_bar"] >= b0 and bu["to_bar"] <= b1
                for bu in buildups
            )
            if has_leadin:
                score += 1.5
            # Clean ending on section boundary or natural ending bar
            if b1 in sec_ends or b1 in ending_bars or (b1 + 1) in ending_bars:
                score += 1.5
            mean_l = sum(levels[b0 - 1 : b1]) / need
            score += (mean_l - l_min) / l_span
            if score > best_score:
                best_score = score
                best_b0 = b0
        return [(best_b0, best_b0 + need - 1)]

    # Shorten while keeping musical arc: intro -> main drop (if any) -> ending
    if mus.drops:
        # Pick the strongest / main drop that still leaves room
        drop = max(mus.drops, key=lambda d: d["rise_db"])
        db = drop["bar"]
        if 1 < db <= total:
            # Keep opening bars (and ideally a pre-drop break bar if one sits right before the drop)
            max_intro = min(db - 1, max(1, need // 3))
            drop_avail = total - db + 1
            intro_n = max(1, min(db - 1, max(max_intro, need - drop_avail)))
            drop_n = need - intro_n
            if drop_n >= 1 and db + drop_n - 1 <= total:
                pre_break = next(
                    (b for b in mus.breaks
                     if b.get("before_drop") and b.get("kind") != "cutout"
                     and isinstance(b["bars"], int) and b["bars"] >= 1
                     and b["from_bar"] + b["bars"] == db),
                    None,
                )
                if pre_break and intro_n > pre_break["bars"] and pre_break["from_bar"] > intro_n - pre_break["bars"]:
                    keep_head = intro_n - pre_break["bars"]
                    ranges = [(1, keep_head), (pre_break["from_bar"], db + drop_n - 1)]
                elif intro_n == db - 1:
                    ranges = [(1, db + drop_n - 1)]
                else:
                    ranges = [(1, intro_n), (db, db + drop_n - 1)]
                return _merge_adjacent(ranges)

    return [(1, need)]


def _merge_adjacent(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for a, b in ranges:
        if out and out[-1][1] + 1 == a:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def conform(src, out_path, bars: str | None = None, duration: float | None = None, fade_ms: float = 15.0,
            tail_s: float = 1.0, fade_out_ms: float = 300.0, allow_loop: bool = False,
            bpm: float | None = None, meter: int = 4, bar_line: float | None = None,
            window: str = "start") -> dict:
    """Splice `src` strictly on bar lines with pre-downbeat equal-power crossfades,
    write `out_path`, and re-measure the output to confirm the beat grid survived."""
    mus = music_mod.analyze_file(src, bpm=bpm, meter=meter, bar_line=bar_line)
    g = mus.grid
    if g is None or not mus.bars:
        raise EditError(tr("No beat grid found in the music; cannot conform by bars.", "配乐里没有找到拍子网格，无法按小节裁切。"))
    total_bars = len(mus.bars)
    if bars:
        ranges = _merge_adjacent(parse_bar_ranges(bars, total_bars))
    elif duration is not None:
        if duration <= 0:
            raise EditError(tr("Target duration must be positive.", "目标时长必须大于 0。"))
        ranges = choose_bars_for_duration(mus, duration, allow_loop=allow_loop, window=window)
    else:
        raise EditError(tr("Pass --bars (e.g. '1-4,8-12') or --duration SECONDS.", "请指定 --bars（如 '1-4,8-12'）或 --duration 秒数。"))

    audio = media.load_audio(src, SR, channels=2)
    n_samples = len(audio)
    fade_n = max(1, int(round(fade_ms * SR / 1000.0)))

    def bar_sample(bar_idx: int) -> int:
        # bar_idx is 1-based; total_bars + 1 means end of the final bar
        t = g.time_of(bar_idx, 1.0)
        return max(0, min(n_samples, int(round(t * SR))))

    chunks: list[np.ndarray] = []
    joins: list[dict] = []
    bar_map: list[dict] = []
    out_bar = 1
    cur_samples = 0

    for idx, (b0, b1) in enumerate(ranges):
        s0 = bar_sample(b0)
        s1 = bar_sample(b1 + 1)
        if s1 <= s0:
            raise EditError(tr(f"Bar range {b0}-{b1} is empty in the audio.", f"小节范围 {b0}-{b1} 在音频里为空。"))

        if idx == 0:
            if b0 == 1:
                # Keep the pickup / lead-in before bar 1 so the track starts cleanly
                seg = audio[0:s1].copy()
                bar1_out_s = s0 / SR
            else:
                # Tiny lead-in fade before the first bar's downbeat so the attack is not clipped
                pre = min(fade_n, s0)
                seg = audio[s0 - pre : s1].copy()
                if pre > 0:
                    w = np.sin(np.linspace(0.0, np.pi / 2, pre))[:, None]
                    seg[:pre] *= w
                bar1_out_s = pre / SR
            chunks.append(seg)
            start_t = bar1_out_s
            cur_samples = len(seg)
        else:
            # Equal-power crossfade ENDING AT the bar line (cur_samples), so the new bar's
            # downbeat transient at s0 starts at exact sample `cur_samples` with zero grid shift.
            prev = chunks[-1]
            L = min(fade_n, len(prev) // 2, s0)
            if L > 1:
                w = np.linspace(0.0, np.pi / 2, L)[:, None]
                lead_in = audio[s0 - L : s0]
                prev[-L:] = prev[-L:] * np.cos(w) + lead_in * np.sin(w)
            join_t = round(cur_samples / SR, 4)
            joins.append({"t": join_t, "from_bar": ranges[idx - 1][1], "to_bar": b0, "out_bar": out_bar, "fade_ms": round(L / SR * 1000, 1)})
            seg = audio[s0:s1].copy()
            chunks.append(seg)
            start_t = cur_samples / SR
            cur_samples += len(seg)

        count = b1 - b0 + 1
        bar_map.append({
            "src_bars": f"{b0}-{b1}" if b0 != b1 else str(b0),
            "out_bars": f"{out_bar}-{out_bar + count - 1}" if count > 1 else str(out_bar),
            "t": round(start_t, 4),
            "end": round(cur_samples / SR, 4),
        })
        out_bar += count

    # Append a natural tail after the last bar line (so a final hit/reverb rings cleanly) and fade out
    last_end = bar_sample(ranges[-1][1] + 1)
    tail_n = min(int(round(max(0.0, tail_s) * SR)), max(0, n_samples - last_end))
    if tail_n > 0:
        tail = audio[last_end : last_end + tail_n].copy()
        fo = min(len(tail), max(1, int(round(fade_out_ms * SR / 1000.0))))
        w_out = np.cos(np.linspace(0.0, np.pi / 2, fo))[:, None] ** 2
        tail[-fo:] *= w_out
        chunks.append(tail)
    elif chunks:
        # No room past the last bar in source: apply a short gentle fade at the very end
        fo = min(len(chunks[-1]) // 4, max(1, int(round(min(fade_out_ms, 80.0) * SR / 1000.0))))
        w_out = np.cos(np.linspace(0.0, np.pi / 2, fo))[:, None] ** 2
        chunks[-1][-fo:] *= w_out

    y = np.concatenate(chunks, axis=0)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix.lower() == ".wav":
        media.write_wav(out, y, SR)
    else:
        tmp = tempfile.NamedTemporaryFile(prefix="kadian-conform-", suffix=".wav", delete=False)
        tmp.close()
        try:
            media.write_wav(tmp.name, y, SR)
            media._run([media._tool("ffmpeg"), "-y", "-v", "error", "-i", tmp.name, "-c:a", "aac", "-b:a", "256k", str(out)])
        finally:
            Path(tmp.name).unlink(missing_ok=True)

    # Re-verify the spliced audio's beat grid immediately
    verify_mus = music_mod.analyze_file(out, bpm=g.bpm, meter=g.meter)
    vg = verify_mus.grid
    verify = {
        "bpm": round(vg.bpm, 3) if vg else None,
        "steady": bool(vg.steady) if vg else False,
        "residual_ms": round(vg.resid_ms, 2) if vg else None,
        "on_grid_share": round(vg.on_grid, 3) if vg else None,
        "grid_ok": bool(vg and vg.steady and vg.resid_ms <= 8.0 and abs(vg.bpm - g.bpm) <= 0.15),
    }
    return {
        "source": str(src),
        "out": str(out),
        "duration": round(len(y) / SR, 4),
        "source_bpm": round(g.bpm, 3),
        "bars_kept": out_bar - 1,
        "ranges": [f"{a}-{b}" if a != b else str(a) for a, b in ranges],
        "bar_map": bar_map,
        "joins": joins,
        "verify": verify,
    }


def format_conform(res: dict) -> str:
    v = res["verify"]
    lines = [
        tr(
            f"wrote {res['out']}: {res['duration']:.2f}s ({res['bars_kept']} bars from {res['source']}, {', '.join(res['ranges'])})",
            f"已写入 {res['out']}：{res['duration']:.2f} 秒（从 {res['source']} 取了 {res['bars_kept']} 小节：{', '.join(res['ranges'])}）",
        )
    ]
    for bm in res["bar_map"]:
        lines.append(tr(
            f"  src bars {bm['src_bars']:<7} -> out bars {bm['out_bars']:<7} ({bm['t']:.3f}-{bm['end']:.3f}s)",
            f"  原小节 {bm['src_bars']:<7} -> 新小节 {bm['out_bars']:<7}（{bm['t']:.3f}-{bm['end']:.3f} 秒）",
        ))
    if res["joins"]:
        lines.append(tr("joins (pre-downbeat crossfade): ", "拼接点（拍前交叉淡化）：") + ", ".join(
            f"{j['t']:.3f}s (bar {j['from_bar']}->{j['to_bar']}, {j['fade_ms']:.0f}ms)" for j in res["joins"]
        ))
    if v["bpm"] is not None:
        status = tr("grid OK", "网格完好") if v["grid_ok"] else tr("CHECK GRID", "请复核网格")
        lines.append(tr(
            f"post-splice check: {v['bpm']:.3f} BPM, {'steady' if v['steady'] else 'moves'}, residual {v['residual_ms']:.2f} ms -> {status}",
            f"拼接后复测：{v['bpm']:.3f} BPM，{'速度稳定' if v['steady'] else '速度有漂移'}，误差 {v['residual_ms']:.2f} 毫秒 -> {status}",
        ))
    return "\n".join(lines)


# ---------------------------------------------------------------- quick click-track review preview

def _click_sound(freq: float, dur: float = 0.035, sr: int = SR, gain: float = 0.35) -> np.ndarray:
    t = np.arange(int(dur * sr)) / sr
    env = np.minimum(1.0, t / 0.001) * np.exp(-t / 0.009)
    return gain * np.sin(2 * np.pi * freq * t) * env


def make_preview(video, out_path, music=None, music_offset: float = 0.0, click_gain: float = 0.35,
                 bpm: float | None = None, meter: int = 4, bar_line: float | None = None) -> dict:
    """Create a fast review MP4 with a subtle metronome click mixed onto the audio (higher pitch on
    bar lines, softer on beats, bright accent on tier-1 drops) using `-c:v copy` so a person can
    ear-check beat sync in seconds without opening a web server."""
    info = media.probe(video)
    if info["video"] is None:
        raise media.MediaError(tr(f"{video} has no video stream.", f"{video} 里没有画面。"))
    if music:
        mus = music_mod.analyze_file(music, bpm=bpm, meter=meter, bar_line=bar_line, offset=music_offset)
        base_audio = media.load_audio(music, SR, channels=2)
        if music_offset > 0:
            base_audio = np.r_[np.zeros((int(round(music_offset * SR)), 2)), base_audio]
        elif music_offset < 0:
            base_audio = base_audio[int(round(-music_offset * SR)) :]
    elif info["audio"] is not None:
        mus = music_mod.analyze_file(video, bpm=bpm, meter=meter, bar_line=bar_line)
        base_audio = media.load_audio(video, SR, channels=2)
    else:
        raise media.MediaError(tr("Video has no audio; pass --music.", "视频没有声音，请传 --music。"))

    dur = info["duration"] or (len(base_audio) / SR)
    n = max(len(base_audio), int(round(dur * SR)))
    mix = np.zeros((n, 2), dtype=np.float64)
    mix[: len(base_audio)] = base_audio * 0.85

    bar_click = _click_sound(1400.0, sr=SR, gain=click_gain)
    beat_click = _click_sound(880.0, sr=SR, gain=click_gain * 0.6)
    drop_click = _click_sound(2100.0, dur=0.06, sr=SR, gain=click_gain * 1.1)

    g = mus.grid
    clicks = 0
    if g is not None:
        bar_set = set(range(g.bar_offset, len(g.beats), g.meter))
        for i, t in enumerate(g.beats):
            if t < 0 or t >= dur:
                continue
            s = int(round(float(t) * SR))
            snd = bar_click if i in bar_set else beat_click
            end = min(n, s + len(snd))
            mix[s:end, 0] += snd[: end - s]
            mix[s:end, 1] += snd[: end - s]
            clicks += 1
    for d in mus.drops:
        t = d["t"]
        if 0 <= t < dur:
            s = int(round(t * SR))
            end = min(n, s + len(drop_click))
            mix[s:end, 0] += drop_click[: end - s]
            mix[s:end, 1] += drop_click[: end - s]

    peak = float(np.abs(mix).max())
    if peak > 0.98:
        mix *= 0.98 / peak

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp_wav = tempfile.NamedTemporaryFile(prefix="kadian-click-", suffix=".wav", delete=False)
    tmp_wav.close()
    try:
        media.write_wav(tmp_wav.name, mix, SR)
        media._run([
            media._tool("ffmpeg"), "-y", "-v", "error",
            "-i", str(video), "-i", tmp_wav.name,
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest",
            str(out),
        ])
    finally:
        Path(tmp_wav.name).unlink(missing_ok=True)

    return {
        "video": str(video),
        "out": str(out),
        "bpm": round(g.bpm, 3) if g else None,
        "clicks": clicks,
        "drops": len(mus.drops),
    }


# ---------------------------------------------------------------- SFX anchor, ducking & multi-track mix

def is_builtin_sfx(spec) -> bool:
    return isinstance(spec, str) and spec.strip().lower().startswith("builtin:")


def _bandpass_noise(n: int, sr: int, lo_hz: float, hi_hz: float, seed: int = 42) -> np.ndarray:
    rng = np.random.default_rng(seed)
    noise = rng.normal(0.0, 1.0, n)
    spec = np.fft.rfft(noise)
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    mask = ((freqs >= lo_hz) & (freqs <= hi_hz)).astype(np.float64)
    # Soft spectral roll-off so there is no ringing
    edge = np.clip((freqs - lo_hz) / max(40.0, 0.2 * lo_hz), 0.0, 1.0) * np.clip((hi_hz - freqs) / max(80.0, 0.2 * hi_hz), 0.0, 1.0)
    mask = np.minimum(mask, edge)
    out = np.fft.irfft(spec * mask, n=n)
    mx = float(np.abs(out).max()) if len(out) else 0.0
    return out / mx if mx > 1e-9 else out


def synth_builtin_sfx(spec: str, sr: int = SR, dur: float | None = None) -> tuple[np.ndarray, dict]:
    """Synthesize zero-dependency procedural transition SFX ('builtin:riser|whoosh|sub_drop|hit|tick')."""
    if not is_builtin_sfx(spec):
        raise EditError(tr(f"Expected builtin:<name> SFX spec, got {spec!r}.", f"需要 builtin:<name> 内置音效名，收到 {spec!r}。"))
    name = spec.strip().lower().split(":", 1)[1].strip()
    if name not in BUILTIN_SFX:
        raise EditError(tr(
            f"Unknown built-in SFX {name!r}; expected one of {', '.join(BUILTIN_SFX)}.",
            f"未知的内置音效 {name!r}；可选 {', '.join(BUILTIN_SFX)}。",
        ))

    if name == "riser":
        d = float(dur or 0.85)
        n = max(16, int(round(d * sr)))
        t = np.arange(n, dtype=np.float64) / sr
        u = np.clip(t / max(d, 1e-4), 0.0, 1.0)
        freq = 140.0 * (2.0 ** (3.1 * u))
        sweep = np.sin(2.0 * np.pi * np.cumsum(freq) / sr)
        air = _bandpass_noise(n, sr, 450.0, 6500.0, seed=42)
        env = (u ** 2.4) * np.where(t > d - 0.025, np.cos(np.clip((t - (d - 0.025)) / 0.025, 0.0, 1.0) * np.pi / 2) ** 2, 1.0)
        fi = min(n // 8, max(1, int(0.015 * sr)))
        env[:fi] *= np.linspace(0.0, 1.0, fi)
        mono = 0.85 * env * (0.45 * sweep + 0.75 * air)
        pan = np.linspace(-0.25, 0.25, n)
        stereo = np.column_stack([mono * (1.0 - pan * 0.4), mono * (1.0 + pan * 0.4)])
        default_align = "end"
        onset_t, peak_t, end_t = 0.04, max(0.0, d - 0.03), max(0.0, d - 0.02)
    elif name == "whoosh":
        d = float(dur or 0.48)
        n = max(16, int(round(d * sr)))
        t = np.arange(n, dtype=np.float64) / sr
        center = 0.5 * d
        sigma = max(0.02, 0.16 * d)
        env = np.exp(-0.5 * ((t - center) / sigma) ** 2)
        edge = np.minimum(1.0, t / 0.012) * np.minimum(1.0, np.maximum(0.0, d - t) / 0.012)
        env *= edge
        air = _bandpass_noise(n, sr, 300.0, 4800.0, seed=43)
        body = np.sin(2.0 * np.pi * np.cumsum(180.0 - 95.0 * (t / max(d, 1e-4))) / sr)
        mono = 0.90 * env * (0.85 * air + 0.28 * body)
        pan = np.linspace(-0.55, 0.55, n)
        stereo = np.column_stack([mono * (1.0 - 0.45 * pan), mono * (1.0 + 0.45 * pan)])
        default_align = "peak"
        onset_t, peak_t, end_t = center * 0.35, center, center * 1.45
    elif name == "sub_drop":
        d = float(dur or 0.90)
        n = max(16, int(round(d * sr)))
        t = np.arange(n, dtype=np.float64) / sr
        freq = 34.0 + 106.0 * np.exp(-t / 0.14)
        sub = np.sin(2.0 * np.pi * np.cumsum(freq) / sr) * np.minimum(1.0, t / 0.004) * np.exp(-t / 0.30)
        rng = np.random.default_rng(44)
        click = rng.normal(0.0, 1.0, n) * np.exp(-t / 0.004) * 0.45
        fo = min(n // 4, max(1, int(0.03 * sr)))
        mono = 0.90 * (0.88 * sub + click)
        mono[-fo:] *= np.cos(np.linspace(0.0, np.pi / 2, fo)) ** 2
        stereo = np.column_stack([mono, mono])
        default_align = "peak"
        onset_t, peak_t, end_t = 0.002, 0.008, 0.35
    elif name == "hit":
        d = float(dur or 0.38)
        n = max(16, int(round(d * sr)))
        t = np.arange(n, dtype=np.float64) / sr
        f = 48.0 + 125.0 * np.exp(-t / 0.022)
        kick_body = np.sin(2.0 * np.pi * np.cumsum(f) / sr) * np.exp(-t / 0.11)
        crack = _bandpass_noise(n, sr, 500.0, 7500.0, seed=45) * np.exp(-t / 0.028)
        mono = 0.92 * np.minimum(1.0, t / 0.002) * (0.75 * kick_body + 0.65 * crack)
        fo = min(n // 4, max(1, int(0.025 * sr)))
        mono[-fo:] *= np.cos(np.linspace(0.0, np.pi / 2, fo)) ** 2
        stereo = np.column_stack([mono, mono])
        default_align = "peak"
        onset_t, peak_t, end_t = 0.002, 0.008, 0.08
    else:  # tick
        d = float(dur or 0.06)
        n = max(16, int(round(d * sr)))
        t = np.arange(n, dtype=np.float64) / sr
        mono = 0.80 * np.minimum(1.0, t / 0.001) * np.exp(-t / 0.008) * (0.75 * np.sin(2.0 * np.pi * 2400.0 * t) + 0.35 * np.sin(2.0 * np.pi * 3600.0 * t))
        stereo = np.column_stack([mono, mono])
        default_align = "peak"
        onset_t, peak_t, end_t = 0.001, 0.003, 0.015

    mx = float(np.abs(stereo).max()) if len(stereo) else 0.0
    if mx > 0.92:
        stereo = stereo * (0.92 / mx)

    meta = {
        "name": name,
        "duration": round(len(stereo) / sr, 4),
        "onset_t": round(float(onset_t), 4),
        "peak_t": round(float(peak_t), 4),
        "end_t": round(float(end_t), 4),
        "default_align": default_align,
    }
    return stereo, meta


def measure_sfx_anchor(path, align: str | None = None) -> dict:
    """Measure an SFX clip's energy peak, attack onset, and riser climax end so it can be
    sample-aligned onto a target beat rather than placing 0.00s on the beat."""
    builtin_meta = None
    if is_builtin_sfx(path):
        st, builtin_meta = synth_builtin_sfx(str(path), sr=SR)
        x = st.mean(axis=1)
        if align is None:
            align = builtin_meta["default_align"]
    else:
        if align is None:
            align = "peak"
        if align not in ("peak", "end", "onset", "start"):
            raise EditError(tr(f"SFX align must be peak|end|onset|start, not {align!r}.", f"SFX align 只能是 peak|end|onset|start，不是 {align!r}。"))
        x = media.load_audio(path, SR, channels=1)

    if align not in ("peak", "end", "onset", "start"):
        raise EditError(tr(f"SFX align must be peak|end|onset|start, not {align!r}.", f"SFX align 只能是 peak|end|onset|start，不是 {align!r}。"))

    dur = len(x) / SR
    if not len(x):
        return {"path": str(path), "duration": 0.0, "peak_t": 0.0, "onset_t": 0.0, "end_t": 0.0, "anchor_t": 0.0, "align": align}

    c2 = np.r_[0.0, np.cumsum(x ** 2)]
    hop = max(1, SR // 1000)
    win = max(1, int(round(0.005 * SR)))
    centers = np.arange(0, len(x), hop)
    lo = np.clip(centers - win // 2, 0, len(x))
    hi = np.clip(centers + (win - win // 2), 0, len(x))
    rms = np.sqrt(np.maximum((c2[hi] - c2[lo]) / np.maximum(hi - lo, 1), 0.0))
    times = centers / SR

    pk_idx = int(np.argmax(rms))
    pk_val = float(rms[pk_idx])
    peak_t = float(times[pk_idx])

    if pk_val > 1e-6:
        rise_idx = np.nonzero(rms[: pk_idx + 1] >= 0.15 * pk_val)[0]
        onset_t = float(times[int(rise_idx[0])]) if len(rise_idx) else 0.0
        on = onsets_mod.detect(x, SR)
        if len(on.times):
            near = [float(t) for t, st_v in zip(on.times, on.strength) if abs(t - onset_t) <= 0.04 and st_v >= 0.25]
            if near:
                onset_t = near[0]
        hi75 = np.nonzero(rms >= 0.75 * pk_val)[0]
        end_t = float(times[int(hi75[-1])]) if len(hi75) else peak_t
    else:
        onset_t = 0.0
        end_t = dur

    anchor_t = {"peak": peak_t, "end": end_t, "onset": onset_t, "start": 0.0}[align]
    return {
        "path": str(path),
        "duration": round(dur, 4),
        "peak_t": round(peak_t, 4),
        "onset_t": round(onset_t, 4),
        "end_t": round(end_t, 4),
        "anchor_t": round(anchor_t, 4),
        "align": align,
    }


def measure_lufs(audio: np.ndarray, sr: int = SR) -> float:
    """Measure integrated ITU-R BS.1770-4 loudness (LUFS) cleanly in pure NumPy."""
    arr = np.asarray(audio, dtype=np.float64)
    if arr.size == 0:
        return -70.0
    if arr.ndim == 1:
        arr = np.column_stack([arr, arr])
    n = len(arr)
    f = np.fft.rfftfreq(n, 1.0 / sr)
    # Stage 1: +4 dB high-shelf at 1681.97 Hz
    v0 = 10.0 ** (4.0 / 20.0)
    s1 = 1j * (f / 1681.974450955533)
    h1 = (v0 * (s1 ** 2) + np.sqrt(2.0 * v0) * s1 + 1.0) / ((s1 ** 2) + np.sqrt(2.0) * s1 + 1.0)
    # Stage 2: RLB high-pass at 38.135 Hz
    s2 = 1j * (f / 38.13547087602444)
    h2 = (s2 ** 2) / ((s2 ** 2) + s2 / 0.5003270373238773 + 1.0)
    H = h1 * h2
    yk = np.fft.irfft(np.fft.rfft(arr, axis=0) * H[:, None], n=n, axis=0)

    win = max(1, int(round(0.400 * sr)))
    hop = max(1, int(round(0.100 * sr)))
    if n < win:
        z = float(np.sum(np.mean(yk ** 2, axis=0)))
        return round(float(-0.691 + 10.0 * np.log10(max(z, 1e-12))), 2)

    z_blocks = np.array([
        float(np.sum(np.mean(yk[i : i + win] ** 2, axis=0)))
        for i in range(0, n - win + 1, hop)
    ], dtype=np.float64)
    l_blocks = -0.691 + 10.0 * np.log10(np.maximum(z_blocks, 1e-12))
    g1 = l_blocks > -70.0
    if not g1.any():
        return -70.0
    l_avg1 = -0.691 + 10.0 * np.log10(max(float(z_blocks[g1].mean()), 1e-12))
    g2 = l_blocks > (l_avg1 - 10.0)
    if not g2.any():
        return round(float(l_avg1), 2)
    return round(float(-0.691 + 10.0 * np.log10(max(float(z_blocks[g2].mean()), 1e-12))), 2)


def normalize_lufs(audio: np.ndarray, target_lufs: float = -14.0, sr: int = SR,
                   max_peak: float = 0.891) -> tuple[np.ndarray, dict]:
    """Scale `audio` toward `target_lufs` with smooth peak limiting at `max_peak` (-1 dBTP default)."""
    arr = np.asarray(audio, dtype=np.float64).copy()
    before = measure_lufs(arr, sr=sr)
    if before <= -65.0 or not arr.size:
        return arr, {"before_lufs": before, "after_lufs": before, "gain_db": 0.0, "peak_dbfs": -120.0}

    gain_db = max(-24.0, min(24.0, float(target_lufs) - before))
    scaled = arr * (10.0 ** (gain_db / 20.0))
    peak = float(np.abs(scaled).max())
    if peak > max_peak:
        thresh = max_peak * 0.90
        head = max(1e-4, max_peak - thresh)
        mag = np.abs(scaled)
        over = mag > thresh
        scaled[over] = np.sign(scaled[over]) * (thresh + head * np.tanh((mag[over] - thresh) / max(0.08, head * 2.5)))

    after = measure_lufs(scaled, sr=sr)
    pk_out = float(np.abs(scaled).max()) if scaled.size else 0.0
    pk_db = round(float(20.0 * np.log10(max(pk_out, 1e-8))), 2)
    return scaled, {
        "before_lufs": round(before, 2),
        "after_lufs": round(after, 2),
        "gain_db": round(gain_db, 2),
        "peak_dbfs": pk_db,
    }


def compute_duck_envelope(speech_stereo: np.ndarray, sr: int = SR, duck_db: float = -9.0,
                          speech_spans: list[tuple[float, float]] | None = None,
                          attack_ms: float = 60.0, release_ms: float = 240.0) -> np.ndarray:
    """Compute a smooth per-sample linear gain curve (0..1] that ducks music during active speech."""
    arr = np.asarray(speech_stereo, dtype=np.float64)
    n = len(arr)
    if n == 0:
        return np.ones(0, dtype=np.float64)
    mono = arr.mean(axis=1) if arr.ndim == 2 else arr

    hop = max(1, int(round(0.005 * sr)))
    win = max(1, int(round(0.020 * sr)))
    centers = np.arange(0, n, hop)
    nc = len(centers)
    c2 = np.r_[0.0, np.cumsum(mono ** 2)]
    lo = np.clip(centers - win // 2, 0, n)
    hi = np.clip(centers + (win - win // 2), 0, n)
    rms = np.sqrt(np.maximum((c2[hi] - c2[lo]) / np.maximum(hi - lo, 1), 0.0))

    active = np.zeros(nc, dtype=bool)
    if float(rms.max()) > 1e-5:
        rms_db = 20.0 * np.log10(np.maximum(rms, 1e-8))
        thr_db = max(-42.0, float(rms_db.max()) - 28.0)
        active |= rms_db >= thr_db

    if speech_spans:
        for s0, s1 in speech_spans:
            i0 = max(0, int(np.floor(float(s0) * sr / hop)))
            i1 = min(nc, int(np.ceil(float(s1) * sr / hop)))
            if i1 > i0:
                active[i0:i1] = True

    if not active.any():
        return np.ones(n, dtype=np.float64)

    lead = max(1, int(round(0.050 * sr / hop)))
    hold = max(1, int(round(0.120 * sr / hop)))
    dilated = active.copy()
    for idx in np.nonzero(active)[0]:
        dilated[max(0, idx - lead) : min(nc, idx + hold + 1)] = True

    target_db = np.where(dilated, float(duck_db), 0.0)
    dt_ctrl = hop / sr
    a_att = 1.0 - float(np.exp(-dt_ctrl / max(1e-4, attack_ms / 1000.0)))
    a_rel = 1.0 - float(np.exp(-dt_ctrl / max(1e-4, release_ms / 1000.0)))
    env_db = np.empty(nc, dtype=np.float64)
    cur = float(target_db[0])
    for k in range(nc):
        tgt = float(target_db[k])
        a = a_att if tgt < cur else a_rel
        cur = cur + a * (tgt - cur)
        env_db[k] = cur

    sample_db = np.interp(np.arange(n, dtype=np.float64), centers.astype(np.float64), env_db)
    return 10.0 ** (sample_db / 20.0)


def _apply_edge_fades(seg: np.ndarray, sr: int, fade_in_ms: float = 15.0, fade_out_ms: float = 15.0) -> np.ndarray:
    if len(seg) < 4:
        return seg
    out = seg.copy()
    fi = min(len(out) // 3, int(round(fade_in_ms * sr / 1000.0)))
    fo = min(len(out) // 3, int(round(fade_out_ms * sr / 1000.0)))
    if fi > 1:
        out[:fi] *= np.sin(np.linspace(0.0, np.pi / 2, fi))[:, None]
    if fo > 1:
        out[-fo:] *= np.cos(np.linspace(0.0, np.pi / 2, fo))[:, None]
    return out


def mix_audio_bed(total_dur: float, sr: int = SR, music=None, music_offset: float = 0.0, music_gain: float = 1.0,
                  voiceover: dict | None = None, clip_tracks: list[dict] | None = None,
                  sfx_cues: list[dict] | None = None, speech_spans: list[tuple[float, float]] | None = None,
                  duck_db: float | None = None, target_lufs: float | None = None,
                  auto_balance: bool = False) -> tuple[np.ndarray, dict]:
    """Mix music, voiceover, clip audio (with J/L-cut overlaps), and anchor-aligned SFX on one sample clock."""
    n = max(1, int(round(total_dur * sr)))
    music_buf = np.zeros((n, 2), dtype=np.float64)
    voice_buf = np.zeros((n, 2), dtype=np.float64)
    duck_driver = np.zeros((n, 2), dtype=np.float64)
    sfx_buf = np.zeros((n, 2), dtype=np.float64)
    meta: dict = {"sfx_placed": [], "ducking": None, "loudness": None}

    if music is not None:
        my = media.load_audio(music, sr, channels=2)
        if music_offset < 0:
            trim_n = int(round(-music_offset * sr))
            my = my[trim_n:]
            dst0 = 0
        else:
            dst0 = int(round(music_offset * sr))
        if dst0 < n and len(my) > 0:
            avail = min(len(my), n - dst0)
            seg = my[:avail].copy()
            if avail < len(my):
                fo = min(avail // 2, int(round(0.015 * sr)))
                if fo > 1:
                    seg[-fo:] *= np.cos(np.linspace(0.0, np.pi / 2, fo))[:, None]
            music_buf[dst0 : dst0 + avail] += seg

    if voiceover is not None:
        vo_src = voiceover["src"]
        vo_off = float(voiceover.get("offset", 0.0))
        vo_gain = float(voiceover.get("gain", 1.0))
        vy = media.load_audio(vo_src, sr, channels=2) * vo_gain
        if vo_off < 0:
            vy = vy[int(round(-vo_off * sr)) :]
            dst0 = 0
        else:
            dst0 = int(round(vo_off * sr))
        if dst0 < n and len(vy) > 0:
            avail = min(len(vy), n - dst0)
            seg = vy[:avail].copy()
            if avail < len(vy):
                fo = min(avail // 2, int(round(0.012 * sr)))
                if fo > 1:
                    seg[-fo:] *= np.cos(np.linspace(0.0, np.pi / 2, fo))[:, None]
            voice_buf[dst0 : dst0 + avail] += seg
            duck_driver[dst0 : dst0 + avail] += seg

    any_clip_duck = False
    for ct in clip_tracks or []:
        c_info = media.probe(ct["src"])
        if c_info["audio"] is None:
            continue
        cy = media.load_audio(ct["src"], sr, channels=2)
        if not len(cy):
            continue
        spd = float(ct.get("speed", 1.0))
        if abs(spd - 1.0) > 1e-3 and spd > 0:
            out_len = max(1, int(round(len(cy) / spd)))
            xp = np.arange(len(cy), dtype=np.float64)
            xq = np.linspace(0.0, len(cy) - 1, out_len)
            cy = np.column_stack([np.interp(xq, xp, cy[:, 0]), np.interp(xq, xp, cy[:, 1])])

        src_in = float(ct.get("src_in", 0.0))
        t_start = float(ct.get("timeline_start", 0.0))
        t_dur = float(ct.get("timeline_dur", 0.0))
        j_s = max(0.0, float(ct.get("j_cut_ms", 0.0)) / 1000.0)
        l_s = max(0.0, float(ct.get("l_cut_ms", 0.0)) / 1000.0)
        gain = float(ct.get("gain", 1.0))

        actual_in = max(0.0, src_in - j_s)
        lead_used = src_in - actual_in
        dst_t = t_start - lead_used
        need_dur = lead_used + t_dur + l_s

        s0 = max(0, int(round(actual_in * sr)))
        s1 = min(len(cy), s0 + int(round(need_dur * sr)))
        if s1 <= s0:
            continue
        seg = _apply_edge_fades(cy[s0:s1] * gain, sr)
        d0 = int(round(dst_t * sr))
        if d0 < 0:
            seg = seg[-d0:]
            d0 = 0
        if d0 >= n or not len(seg):
            continue
        avail = min(len(seg), n - d0)
        seg = seg[:avail]
        voice_buf[d0 : d0 + avail] += seg
        if ct.get("duck"):
            any_clip_duck = True
            duck_driver[d0 : d0 + avail] += seg
        elif duck_db is not None and duck_db < 0:
            duck_driver[d0 : d0 + avail] += seg

    for cue in sfx_cues or []:
        raw_src = cue["src"]
        if is_builtin_sfx(raw_src):
            sy, b_meta = synth_builtin_sfx(str(raw_src), sr=sr)
            align = str(cue.get("align") or b_meta["default_align"])
            anchor_t = float(cue["anchor_t"]) if cue.get("anchor_t") is not None else measure_sfx_anchor(raw_src, align=align)["anchor_t"]
        else:
            align = str(cue.get("align") or "peak")
            if cue.get("anchor_t") is not None:
                anchor_t = float(cue["anchor_t"])
            else:
                anchor_t = float(measure_sfx_anchor(raw_src, align=align)["anchor_t"])
            sy = media.load_audio(raw_src, sr, channels=2)

        gain = float(cue.get("gain", 1.0))
        at_t = float(cue["at"])
        sy = sy * gain
        if not len(sy):
            continue
        start_s = int(round((at_t - anchor_t) * sr))
        if start_s < 0:
            sy = sy[-start_s:]
            start_s = 0
        if start_s >= n or not len(sy):
            continue
        avail = min(len(sy), n - start_s)
        seg = sy[:avail].copy()
        if avail < len(sy):
            fo = min(avail // 2, int(round(0.010 * sr)))
            if fo > 1:
                seg[-fo:] *= np.cos(np.linspace(0.0, np.pi / 2, fo))[:, None]
        sfx_buf[start_s : start_s + avail] += seg
        meta["sfx_placed"].append({
            "src": str(raw_src),
            "at": round(at_t, 4),
            "align": align,
            "anchor_t": round(anchor_t, 4),
            "start_t": round(start_s / sr, 4),
            "gain": gain,
        })

    if auto_balance:
        v_active = float(np.abs(voice_buf).max()) > 1e-4 and measure_lufs(voice_buf, sr) > -60.0
        m_active = music is not None and float(np.abs(music_buf).max()) > 1e-4 and measure_lufs(music_buf, sr) > -60.0
        if v_active:
            voice_buf, _ = normalize_lufs(voice_buf, target_lufs=-16.0, sr=sr, max_peak=0.89)
            if m_active:
                music_buf, _ = normalize_lufs(music_buf, target_lufs=-18.5, sr=sr, max_peak=0.89)
        elif m_active:
            music_buf, _ = normalize_lufs(music_buf, target_lufs=float(target_lufs if target_lufs is not None else -14.0), sr=sr, max_peak=0.89)

    if duck_db == 0 or duck_db is False:
        eff_duck = None
    elif duck_db is not None:
        eff_duck = float(duck_db)
    elif voiceover is not None or any_clip_duck or (speech_spans and (voiceover is not None or bool(clip_tracks))):
        eff_duck = -9.0
    else:
        eff_duck = None

    if eff_duck is not None and eff_duck < 0 and music is not None:
        duck_env = compute_duck_envelope(duck_driver, sr=sr, duck_db=eff_duck, speech_spans=speech_spans)
        music_buf *= duck_env[:, None]
        meta["ducking"] = {
            "duck_db": eff_duck,
            "min_gain_db": round(float(20.0 * np.log10(max(float(duck_env.min()), 1e-6))), 2),
        }

    mix = music_buf * float(music_gain) + voice_buf + sfx_buf
    if target_lufs is not None or auto_balance:
        eff_lufs = float(target_lufs if target_lufs is not None else -14.0)
        mix, lufs_meta = normalize_lufs(mix, target_lufs=eff_lufs, sr=sr)
        meta["loudness"] = lufs_meta
    else:
        peak = float(np.abs(mix).max()) if len(mix) else 0.0
        if peak > 0.96:
            mag = np.abs(mix)
            over = mag > 0.90
            mix[over] = np.sign(mix[over]) * (0.90 + 0.09 * np.tanh((mag[over] - 0.90) / 0.25))
    return mix, meta


# ---------------------------------------------------------------- dead-air / silence trimmer

def _fmt_srt_time(t: float) -> str:
    ms_total = max(0, int(round(t * 1000)))
    hh, rem = divmod(ms_total, 3_600_000)
    mm, rem = divmod(rem, 60_000)
    ss, ms = divmod(rem, 1000)
    return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"


def _remap_time(t: float, time_map: list[dict]) -> float:
    if not time_map:
        return round(float(t), 4)
    for idx, seg in enumerate(time_map):
        if seg["src_start"] <= t <= seg["src_end"]:
            return round(seg["out_start"] + (t - seg["src_start"]), 4)
        if t < seg["src_start"]:
            return round(seg["out_start"], 4)
    return round(time_map[-1]["out_end"], 4)


def trim_silence(src, out_path, thresh_db: float = -38.0, min_silence_ms: float = 350.0,
                 keep_pad_ms: float = 80.0, fade_ms: float = 10.0,
                 speech=None, speech_out=None) -> dict:
    """Remove long silent gaps (dead air) from voiceover/audio cleanly with crossfades and timestamp remapping."""
    y = media.load_audio(src, SR, channels=2)
    n = len(y)
    orig_dur = n / SR
    if n == 0:
        raise EditError(tr(f"Audio stream is empty: {src}", f"音频流为空：{src}"))

    mono = y.mean(axis=1)
    hop = max(1, int(round(0.010 * SR)))
    win = max(1, int(round(0.025 * SR)))
    centers = np.arange(0, n, hop)
    nc = len(centers)
    c2 = np.r_[0.0, np.cumsum(mono ** 2)]
    lo = np.clip(centers - win // 2, 0, n)
    hi = np.clip(centers + (win - win // 2), 0, n)
    rms = np.sqrt(np.maximum((c2[hi] - c2[lo]) / np.maximum(hi - lo, 1), 0.0))
    rms_db = 20.0 * np.log10(np.maximum(rms, 1e-8))
    active = rms_db >= float(thresh_db)

    sp_obj = speech_mod.load(speech) if speech is not None else None
    if sp_obj is not None:
        for s0, s1 in speech_mod.speech_spans(sp_obj):
            i0 = max(0, int(np.floor(s0 * SR / hop)))
            i1 = min(nc, int(np.ceil(s1 * SR / hop)))
            if i1 > i0:
                active[i0:i1] = True

    if not active.any():
        kept = [(0.0, orig_dur)]
    else:
        raw_spans: list[tuple[float, float]] = []
        idx = 0
        while idx < nc:
            if not active[idx]:
                idx += 1
                continue
            j = idx
            while j + 1 < nc and active[j + 1]:
                j += 1
            raw_spans.append((centers[idx] / SR, min(orig_dur, (centers[j] + hop) / SR)))
            idx = j + 1

        pad_s = max(0.0, float(keep_pad_ms) / 1000.0)
        min_gap_s = max(0.0, float(min_silence_ms) / 1000.0)
        merged: list[list[float]] = []
        for a, b in raw_spans:
            if merged and a - merged[-1][1] < min_gap_s:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])

        padded: list[list[float]] = []
        for a, b in merged:
            pa, pb = max(0.0, a - pad_s), min(orig_dur, b + pad_s)
            if padded and pa <= padded[-1][1] + 0.005:
                padded[-1][1] = max(padded[-1][1], pb)
            else:
                padded.append([pa, pb])
        kept = [(round(a, 4), round(b, 4)) for a, b in padded if b - a >= 0.02]
        if not kept:
            kept = [(0.0, orig_dur)]

    removed = []
    cur_t = 0.0
    for a, b in kept:
        if a - cur_t > 0.01:
            removed.append({"start": round(cur_t, 4), "end": round(a, 4), "duration": round(a - cur_t, 4)})
        cur_t = b
    if orig_dur - cur_t > 0.01:
        removed.append({"start": round(cur_t, 4), "end": round(orig_dur, 4), "duration": round(orig_dur - cur_t, 4)})

    fade_n = max(1, int(round(max(0.0, float(fade_ms)) * SR / 1000.0)))
    chunks = []
    time_map = []
    out_samples = 0
    for idx, (a, b) in enumerate(kept):
        s0 = max(0, int(round(a * SR)))
        s1 = min(n, int(round(b * SR)))
        if s1 <= s0:
            continue
        seg = y[s0:s1].copy()
        fn = min(fade_n, len(seg) // 4)
        if fn > 1:
            if idx > 0 or s0 > 0:
                seg[:fn] *= np.sin(np.linspace(0.0, np.pi / 2, fn))[:, None]
            if idx + 1 < len(kept) or s1 < n:
                seg[-fn:] *= np.cos(np.linspace(0.0, np.pi / 2, fn))[:, None]
        out_start = out_samples / SR
        out_samples += len(seg)
        out_end = out_samples / SR
        chunks.append(seg)
        time_map.append({
            "src_start": round(s0 / SR, 4),
            "src_end": round(s1 / SR, 4),
            "out_start": round(out_start, 4),
            "out_end": round(out_end, 4),
        })

    out_y = np.concatenate(chunks, axis=0) if chunks else y
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix.lower() == ".wav":
        media.write_wav(out, out_y, SR)
    else:
        tmp = tempfile.NamedTemporaryFile(prefix="kadian-trim-", suffix=".wav", delete=False)
        tmp.close()
        try:
            media.write_wav(tmp.name, out_y, SR)
            media._run([media._tool("ffmpeg"), "-y", "-v", "error", "-i", tmp.name, "-c:a", "aac", "-b:a", "256k", str(out)])
        finally:
            Path(tmp.name).unlink(missing_ok=True)

    sp_out_written = None
    if sp_obj is not None and speech_out is not None:
        sp_p = Path(speech_out)
        sp_p.parent.mkdir(parents=True, exist_ok=True)
        new_phrases = []
        new_words = []
        for ph in sp_obj.get("phrases", []):
            ns = _remap_time(ph["start"], time_map)
            ne = _remap_time(ph["end"], time_map)
            if ne <= ns:
                ne = round(ns + max(0.05, ph["end"] - ph["start"]), 4)
            ws = []
            for w in ph.get("words") or []:
                ws0 = _remap_time(w["start"], time_map)
                we0 = max(round(ws0 + 0.02, 4), _remap_time(w["end"], time_map))
                nw = {"start": ws0, "end": we0, "word": w["word"]}
                ws.append(nw)
                new_words.append(nw)
            new_phrases.append({"start": ns, "end": ne, "text": ph["text"], "words": ws})
        if not new_words and sp_obj.get("words"):
            for w in sp_obj["words"]:
                ws0 = _remap_time(w["start"], time_map)
                we0 = max(round(ws0 + 0.02, 4), _remap_time(w["end"], time_map))
                new_words.append({"start": ws0, "end": we0, "word": w["word"]})
        if sp_p.suffix.lower() == ".srt":
            srt_lines = []
            items = new_phrases if new_phrases else [{"start": w["start"], "end": w["end"], "text": w["word"]} for w in new_words]
            for i_s, item in enumerate(items, start=1):
                srt_lines.append(f"{i_s}\n{_fmt_srt_time(item['start'])} --> {_fmt_srt_time(item['end'])}\n{item['text']}\n")
            sp_p.write_text("\n".join(srt_lines), encoding="utf-8")
        else:
            sp_p.write_text(json.dumps({"segments": new_phrases, "words": new_words}, ensure_ascii=False, indent=2), encoding="utf-8")
        sp_out_written = str(sp_p)

    new_dur = len(out_y) / SR
    return {
        "source": str(src),
        "out": str(out),
        "original_duration": round(orig_dur, 4),
        "duration": round(new_dur, 4),
        "saved_s": round(max(0.0, orig_dur - new_dur), 4),
        "kept_spans": time_map,
        "removed_spans": removed,
        "speech_out": sp_out_written,
    }


def format_trim_silence(res: dict) -> str:
    sp = tr(f", remapped speech -> {res['speech_out']}", f"，同步重映射字幕 -> {res['speech_out']}") if res.get("speech_out") else ""
    return tr(
        f"trimmed dead air -> {res['out']}: {res['original_duration']:.2f}s -> {res['duration']:.2f}s (saved {res['saved_s']:.2f}s across {len(res['removed_spans'])} silent gap(s)){sp}",
        f"已清理静音气口 -> {res['out']}：{res['original_duration']:.2f} 秒 -> {res['duration']:.2f} 秒（裁掉 {len(res['removed_spans'])} 处静音共省 {res['saved_s']:.2f} 秒）{sp}",
    )

