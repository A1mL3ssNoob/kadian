"""Beat-synced short-form & lyric captions generator (ASS / SRT) with safe-zone checks.

Turns SRT / VTT / Whisper / ElevenLabs word transcripts into crisp chunked ASS/SRT overlays:
- Breaks cleanly on pauses & punctuation (never overflows narrow 9:16 portrait screens)
- Snaps caption entrances onto nearby beat hits without overlapping prior cues
- Supports TikTok/Reels active-word highlight ('bold'), progressive fill ('karaoke'), and 'minimal'
- Computes bottom/top platform safe-zone margins automatically
"""
from __future__ import annotations

import re
from pathlib import Path

from . import music as music_mod, speech as speech_mod
from .i18n import tr

CAPTION_STYLES = ("bold", "karaoke", "minimal")
_PUNCT_BREAK = re.compile(r"[.!?,。！？，；;]$")


class CaptionError(ValueError):
    pass


def _ass_color(hex_col: str, default: str = "&H004FD5FF") -> str:
    s = str(hex_col or "").strip().lstrip("#")
    if len(s) == 6 and all(c in "0123456789abcdefABCDEF" for c in s):
        rr, gg, bb = s[0:2], s[2:4], s[4:6]
        return f"&H00{bb.upper()}{gg.upper()}{rr.upper()}"
    return default


def _fmt_ass_time(t: float) -> str:
    cs_total = max(0, int(round(t * 100)))
    hh, rem = divmod(cs_total, 360_000)
    mm, rem = divmod(rem, 6_000)
    ss, cs = divmod(rem, 100)
    return f"{hh}:{mm:02d}:{ss:02d}.{cs:02d}"


def _fmt_srt_time(t: float) -> str:
    ms_total = max(0, int(round(t * 1000)))
    hh, rem = divmod(ms_total, 3_600_000)
    mm, rem = divmod(rem, 60_000)
    ss, ms = divmod(rem, 1000)
    return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"


def _words_from_phrases(phrases: list[dict], max_chars: int) -> list[dict]:
    out = []
    for ph in phrases:
        txt = str(ph.get("text") or "").strip()
        if not txt:
            continue
        s, e = float(ph["start"]), float(ph["end"])
        dur = max(0.05, e - s)
        parts = txt.split()
        if len(parts) <= 1 and len(txt) > max_chars:
            # Split long continuous (e.g. CJK) strings cleanly by max_chars
            step = max(2, max_chars // 2)
            parts = [txt[k : k + step] for k in range(0, len(txt), step)]
        tot_chars = max(1, sum(len(p) for p in parts))
        cur = s
        for p in parts:
            w_dur = dur * (len(p) / tot_chars)
            out.append({"word": p, "start": round(cur, 4), "end": round(cur + w_dur, 4)})
            cur += w_dur
    return out


def build_captions(speech, music=None, max_words: int = 4, max_chars: int = 26, snap_ms: float = 60.0,
                   style: str = "bold", width: int = 1080, height: int = 1920,
                   safe_bottom_pct: float = 0.20, safe_top_pct: float = 0.10,
                   highlight_color: str = "#FFD54F", fps: float | None = None) -> dict:
    """Group transcript into compact rhythm-snapped caption cues with safe-zone layout geometry."""
    st = str(style or "bold").strip().lower()
    if st not in CAPTION_STYLES:
        raise CaptionError(tr(
            f"Caption style must be one of {', '.join(CAPTION_STYLES)}, not {style!r}.",
            f"字幕样式只能是 {', '.join(CAPTION_STYLES)}，不是 {style!r}。",
        ))
    sp = speech if isinstance(speech, dict) and "phrases" in speech else speech_mod.load(speech)
    raw_words = list(sp.get("words") or [])
    if not raw_words:
        raw_words = _words_from_phrases(sp.get("phrases") or [], max_chars=max_chars)
    if not raw_words:
        raise CaptionError(tr("Transcript contains no words or caption cues.", "字幕/语音文件里没有词或语句内容。"))

    raw_words.sort(key=lambda w: float(w["start"]))
    cues: list[dict] = []
    cur: list[dict] = []

    def _flush():
        if not cur:
            return
        txt = " ".join(w["word"] for w in cur)
        cues.append({
            "index": len(cues) + 1,
            "start": round(float(cur[0]["start"]), 4),
            "end": round(float(cur[-1]["end"]), 4),
            "text": txt,
            "words": [dict(w) for w in cur],
        })
        cur.clear()

    for w in raw_words:
        if cur:
            gap = float(w["start"]) - float(cur[-1]["end"])
            proj_txt = " ".join([x["word"] for x in cur] + [w["word"]])
            if (
                gap >= 0.28
                or len(cur) >= max(1, int(max_words))
                or len(proj_txt) > max(6, int(max_chars))
                or _PUNCT_BREAK.search(cur[-1]["word"])
            ):
                _flush()
        cur.append({"word": str(w["word"]).strip(), "start": float(w["start"]), "end": float(w["end"])})
    _flush()

    mus = None
    if music is not None:
        if hasattr(music, "accents"):
            mus = music
        else:
            mus = music_mod.analyze_file(music)

    snapped = 0
    if mus is not None and snap_ms > 0:
        win_s = float(snap_ms) / 1000.0
        prev_end = 0.0
        for c in cues:
            hit = mus.nearest(c["start"], 2, within=win_s)
            if hit is not None:
                ht = round(float(hit["t"]), 4)
                if ht >= prev_end + 0.02 and ht <= c["end"] - 0.08:
                    if abs(ht - c["start"]) > 0.004:
                        snapped += 1
                    c["start"] = ht
                    if c["words"]:
                        c["words"][0]["start"] = min(c["words"][0]["end"] - 0.03, ht) if c["words"][0]["end"] - ht >= 0.03 else ht
                    c["beat_snapped"] = True
            prev_end = c["end"]

    margin_v = max(12, int(round(height * float(safe_bottom_pct))))
    font_size = max(16, int(round(min(width, height) * 0.058)))
    safe_zone_ok = bool(float(safe_bottom_pct) >= 0.15 and float(safe_top_pct) >= 0.06)
    warnings = []
    if not safe_zone_ok:
        warnings.append(tr(
            f"Caption safe zone below recommended vertical short-form margins (bottom={safe_bottom_pct:.0%}, top={safe_top_pct:.0%}).",
            f"字幕安全区低于竖屏短视频推荐边距（底部={safe_bottom_pct:.0%}，顶部={safe_top_pct:.0%}）。",
        ))
    for c in cues:
        dur = max(0.1, c["end"] - c["start"])
        cps = len(c["text"].replace(" ", "")) / dur
        if cps > 24.0:
            warnings.append(tr(
                f"Cue #{c['index']} ('{c['text']}') is fast ({cps:.1f} chars/s); consider shorter lines.",
                f"第 {c['index']} 条字幕「{c['text']}」语速偏快（{cps:.1f} 字/秒），建议拆短。",
            ))

    return {
        "style": st,
        "width": int(width),
        "height": int(height),
        "fps": fps,
        "safe_bottom_pct": round(float(safe_bottom_pct), 3),
        "safe_top_pct": round(float(safe_top_pct), 3),
        "safe_zone_ok": safe_zone_ok,
        "margin_v": margin_v,
        "font_size": font_size,
        "highlight_color": str(highlight_color),
        "snapped": snapped,
        "warnings": warnings,
        "cues": cues,
    }


def write_ass(cap_data: dict, out_path) -> str:
    """Render build_captions() data to a styled UTF-8 ASS subtitle file."""
    w = int(cap_data.get("width", 1080))
    h = int(cap_data.get("height", 1920))
    fs = int(cap_data.get("font_size", 58))
    mv = int(cap_data.get("margin_v", 384))
    margin_lr = max(20, int(round(w * 0.07)))
    st = str(cap_data.get("style", "bold")).lower()
    hi_ass = _ass_color(cap_data.get("highlight_color", "#FFD54F"))
    outline_px = max(2, fs // 14)

    header = [
        "[Script Info]",
        "Title: kadian beat captions",
        "ScriptType: v4.00+",
        f"PlayResX: {w}",
        f"PlayResY: {h}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,DejaVu Sans,{fs},&H00FFFFFF,{hi_ass},&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,{outline_px},1,2,{margin_lr},{margin_lr},{mv},1",
        f"Style: Karaoke,DejaVu Sans,{fs},{hi_ass},&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,{outline_px},1,2,{margin_lr},{margin_lr},{mv},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    lines = list(header)

    for c in cap_data.get("cues") or []:
        ws = c.get("words") or []
        if st == "karaoke" and ws:
            parts = []
            for idx_w, wd in enumerate(ws):
                next_t = float(ws[idx_w + 1]["start"]) if idx_w + 1 < len(ws) else float(c["end"])
                span_cs = max(2, int(round(max(0.02, next_t - float(wd["start"])) * 100)))
                pref = " " if idx_w > 0 else ""
                parts.append(f"{{\\kf{span_cs}}}{pref}{wd['word']}")
            lines.append(f"Dialogue: 0,{_fmt_ass_time(c['start'])},{_fmt_ass_time(c['end'])},Karaoke,,0,0,0,,{''.join(parts)}")
        elif st == "bold" and len(ws) > 1:
            for idx_w, wd in enumerate(ws):
                ev_s = max(float(c["start"]), float(wd["start"])) if idx_w > 0 else float(c["start"])
                ev_e = float(ws[idx_w + 1]["start"]) if idx_w + 1 < len(ws) else float(c["end"])
                if ev_e <= ev_s:
                    ev_e = ev_s + 0.04
                toks = []
                for j, item in enumerate(ws):
                    if j == idx_w:
                        toks.append(f"{{\\c{hi_ass}\\fscx108\\fscy108}}{item['word']}{{\\r}}")
                    else:
                        toks.append(item["word"])
                lines.append(f"Dialogue: 0,{_fmt_ass_time(ev_s)},{_fmt_ass_time(ev_e)},Default,,0,0,0,,{' '.join(toks)}")
        else:
            txt = c["text"]
            if st == "bold" and len(ws) == 1:
                txt = f"{{\\c{hi_ass}}}{txt}"
            lines.append(f"Dialogue: 0,{_fmt_ass_time(c['start'])},{_fmt_ass_time(c['end'])},Default,,0,0,0,,{txt}")

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(out)


def write_srt(cap_data: dict, out_path) -> str:
    lines = []
    for idx, c in enumerate(cap_data.get("cues") or [], start=1):
        lines.append(f"{idx}\n{_fmt_srt_time(c['start'])} --> {_fmt_srt_time(c['end'])}\n{c['text']}\n")
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    return str(out)


def format_captions(res: dict) -> str:
    n = len(res.get("cues") or [])
    sn = res.get("snapped", 0)
    warn = tr(f", {len(res['warnings'])} warning(s)", f"，{len(res['warnings'])} 条提示") if res.get("warnings") else ""
    out_p = f" -> {res['out']}" if res.get("out") else ""
    return tr(
        f"captions{out_p}: {n} cues ({res['style']}, {res['width']}x{res['height']}, safe marginV={res['margin_v']}px, {sn} snapped to beats{warn})",
        f"字幕生成{out_p}：{n} 条（{res['style']} 样式，{res['width']}x{res['height']}，底部安全边距 {res['margin_v']}px，{sn} 条吸附到拍点{warn}）",
    )
