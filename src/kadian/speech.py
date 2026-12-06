"""Speech / subtitle / transcript timing loader for speech-aware cutting and BGM ducking.

Supports Whisper / WhisperX JSON, ElevenLabs Scribe word JSON, simple cue lists, and SRT / VTT.
Zero external dependencies.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .i18n import tr


class SpeechError(ValueError):
    pass


_TAG_RE = re.compile(r"<[^>]+>")
_TS_RE = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")


def _parse_ts(text: str) -> float:
    m = _TS_RE.search(text.strip())
    if not m:
        raise SpeechError(tr(f"Invalid subtitle timestamp: {text!r}", f"无效的字幕时间戳：{text!r}"))
    hh = int(m.group(1) or 0)
    mm = int(m.group(2))
    ss = int(m.group(3))
    ms_s = m.group(4).ljust(3, "0")[:3]
    return hh * 3600.0 + mm * 60.0 + ss + int(ms_s) / 1000.0


def _clean_text(text: str) -> str:
    return " ".join(_TAG_RE.sub("", text).split())


def _parse_srt_vtt(text: str) -> list[dict]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    phrases = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i].strip()
        if "-->" not in line:
            i += 1
            continue
        left, _, right = line.partition("-->")
        start = _parse_ts(left)
        end = _parse_ts(right.split()[0] if right.split() else right)
        i += 1
        body = []
        while i < n and lines[i].strip():
            body.append(lines[i].strip())
            i += 1
        txt = _clean_text(" ".join(body))
        if end > start:
            phrases.append({"start": round(start, 4), "end": round(end, 4), "text": txt, "words": []})
    return phrases


def _normalize_word(w: dict) -> dict | None:
    if not isinstance(w, dict):
        return None
    if w.get("type") in ("spacing", "audio_event") and not (w.get("text") or w.get("word") or "").strip():
        return None
    s = w.get("start")
    e = w.get("end")
    if s is None or e is None:
        return None
    s_f, e_f = float(s), float(e)
    if e_f <= s_f:
        return None
    txt = str(w.get("word") if w.get("word") is not None else w.get("text", "")).strip()
    if not txt:
        return None
    return {"start": round(s_f, 4), "end": round(e_f, 4), "word": txt}


def _parse_json(text: str, path: Path) -> tuple[list[dict], list[dict]]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise SpeechError(tr(f"{path} is not valid JSON: {e}", f"{path} 不是有效的 JSON：{e}")) from e

    phrases: list[dict] = []
    words: list[dict] = []

    if isinstance(data, list):
        for item in data:
            if not isinstance(item, dict) or item.get("start") is None or item.get("end") is None:
                continue
            s, e = float(item["start"]), float(item["end"])
            if e <= s:
                continue
            ws = [nw for nw in (_normalize_word(x) for x in item.get("words") or []) if nw]
            words.extend(ws)
            phrases.append({"start": round(s, 4), "end": round(e, 4), "text": str(item.get("text", "")).strip(), "words": ws})
        return phrases, words

    if not isinstance(data, dict):
        raise SpeechError(tr(f"Unsupported speech JSON structure in {path}.", f"{path} 的语音 JSON 结构不受支持。"))

    if isinstance(data.get("segments"), list):
        for seg in data["segments"]:
            if not isinstance(seg, dict) or seg.get("start") is None or seg.get("end") is None:
                continue
            s, e = float(seg["start"]), float(seg["end"])
            if e <= s:
                continue
            ws = [nw for nw in (_normalize_word(x) for x in seg.get("words") or []) if nw]
            words.extend(ws)
            phrases.append({"start": round(s, 4), "end": round(e, 4), "text": str(seg.get("text", "")).strip(), "words": ws})

    if isinstance(data.get("words"), list):
        flat_ws = [nw for nw in (_normalize_word(x) for x in data["words"]) if nw]
        if not words:
            words.extend(flat_ws)
        if not phrases and flat_ws:
            # Group words into phrases split by >= 0.35s gaps
            cur = [flat_ws[0]]
            for w in flat_ws[1:]:
                if w["start"] - cur[-1]["end"] >= 0.35:
                    phrases.append({
                        "start": cur[0]["start"],
                        "end": cur[-1]["end"],
                        "text": " ".join(x["word"] for x in cur),
                        "words": cur,
                    })
                    cur = [w]
                else:
                    cur.append(w)
            if cur:
                phrases.append({
                    "start": cur[0]["start"],
                    "end": cur[-1]["end"],
                    "text": " ".join(x["word"] for x in cur),
                    "words": cur,
                })

    if not phrases and isinstance(data.get("phrases"), list):
        for seg in data["phrases"]:
            if not isinstance(seg, dict) or seg.get("start") is None or seg.get("end") is None:
                continue
            s, e = float(seg["start"]), float(seg["end"])
            if e <= s:
                continue
            ws = [nw for nw in (_normalize_word(x) for x in seg.get("words") or []) if nw]
            words.extend(ws)
            phrases.append({"start": round(s, 4), "end": round(e, 4), "text": str(seg.get("text", "")).strip(), "words": ws})

    return phrases, words


def load(path) -> dict:
    """Load SRT, VTT, Whisper JSON, or ElevenLabs Scribe word JSON."""
    if isinstance(path, dict) and "phrases" in path and "words" in path:
        return path
    p = Path(path)
    if not p.is_file():
        raise SpeechError(tr(f"Speech/subtitle file not found: {path}", f"找不到语音/字幕文件：{path}"))
    text = p.read_text(encoding="utf-8-sig")
    ext = p.suffix.lower()
    if ext == ".json" or text.lstrip().startswith(("{", "[")):
        phrases, words = _parse_json(text, p)
    elif ext in (".srt", ".vtt") or "-->" in text:
        phrases, words = _parse_srt_vtt(text), []
    else:
        raise SpeechError(tr(f"Unsupported speech/subtitle format: {p.name}", f"不支持的语音/字幕格式：{p.name}"))

    phrases.sort(key=lambda x: x["start"])
    words.sort(key=lambda x: x["start"])
    pauses = []
    if phrases:
        if phrases[0]["start"] > 0.05:
            pauses.append({"start": 0.0, "end": phrases[0]["start"], "duration": round(phrases[0]["start"], 4)})
        for a, b in zip(phrases, phrases[1:]):
            gap = b["start"] - a["end"]
            if gap >= 0.05:
                pauses.append({"start": a["end"], "end": b["start"], "duration": round(gap, 4)})
    return {"source": str(p), "phrases": phrases, "words": words, "pauses": pauses}


def inside_word(speech: dict, t: float, margin: float = 0.03) -> dict | None:
    """Return the active spoken word (or phrase if no word timestamps exist) that `t` splits."""
    words = speech.get("words") or []
    if words:
        for w in words:
            if (w["start"] + margin) < t < (w["end"] - margin):
                return w
        return None
    phrases = speech.get("phrases") or []
    ph_margin = max(margin, 0.08)
    for ph in phrases:
        if (ph["start"] + ph_margin) < t < (ph["end"] - ph_margin):
            return {"start": ph["start"], "end": ph["end"], "word": ph.get("text", "")}
    return None


def in_pause(speech: dict, t: float, tol: float = 0.06) -> bool:
    """True when `t` falls inside a silent pause or cleanly on a phrase boundary."""
    if inside_word(speech, t) is not None:
        return False
    phrases = speech.get("phrases") or []
    if not phrases:
        return True
    for ph in phrases:
        if abs(t - ph["start"]) <= tol or abs(t - ph["end"]) <= tol:
            return True
    for p in speech.get("pauses") or []:
        if p["start"] - tol <= t <= p["end"] + tol:
            return True
    if t <= phrases[0]["start"] + tol or t >= phrases[-1]["end"] - tol:
        return True
    return False


def speech_spans(speech: dict) -> list[tuple[float, float]]:
    """Merged (start, end) active speech spans for BGM auto-ducking."""
    items = speech.get("phrases") or speech.get("words") or []
    raw = sorted((float(x["start"]), float(x["end"])) for x in items if x["end"] > x["start"])
    if not raw:
        return []
    merged: list[tuple[float, float]] = [raw[0]]
    for s, e in raw[1:]:
        if s <= merged[-1][1] + 0.12:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged
