"""Bar-accurate music editing and quick beat-click review previews.

LLMs reliably break beat grids when writing raw `ffmpeg acrossfade` chains because
crossfades shorten the timeline by the fade duration and smear the downbeat attack.
`conform()` cuts strictly on measured bar lines with a short equal-power crossfade that
finishes *before* the new bar's downbeat transient, keeping every bar length sample-exact,
then re-measures the output to confirm the beat grid survived intact.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import numpy as np

from . import media, music as music_mod
from .i18n import tr

SR = 44100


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


def choose_bars_for_duration(mus: music_mod.Music, target_duration: float, allow_loop: bool = False) -> list[tuple[int, int]]:
    """Pick a musically coherent sequence of whole bars closest to `target_duration`."""
    g = mus.grid
    if g is None or not mus.bars:
        raise EditError(tr("No beat grid found; cannot cut by whole bars.", "没有测出拍子网格，无法按整小节裁切。"))
    total = len(mus.bars)
    bar_len = g.beat * g.meter
    lead = float(mus.bars[0]["t"])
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
            bpm: float | None = None, meter: int = 4, bar_line: float | None = None) -> dict:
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
        ranges = choose_bars_for_duration(mus, duration, allow_loop=allow_loop)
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
