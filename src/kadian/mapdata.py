"""The beat map: one folder with the viewer page, a small copy of the video, the audio, and
map.json holding every measurement on one clock. `kadian serve` opens it in a browser; marks
made on the page are saved next to it in marks.json."""
from __future__ import annotations

import json
import shutil
from importlib import resources
from pathlib import Path

import numpy as np

from . import check as check_mod, i18n, media, onsets as onsets_mod

ENV_HZ = 50
NOTE = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
STEM_NAMES = ("drums", "bass", "other", "vocals")


def env_db(x: np.ndarray, sr: int, hz: int = ENV_HZ) -> list:
    hop = sr // hz
    n = len(x) // hop
    if n == 0:
        return []
    r = np.sqrt(np.mean(x[: n * hop].reshape(n, hop) ** 2, axis=1))
    return [round(float(v), 1) for v in 20 * np.log10(np.maximum(r, 1e-5))]


def pitch(x: np.ndarray, sr: int, t: float, lo: float, hi: float) -> str:
    i = int(t * sr) + int(0.03 * sr)
    seg = x[i : i + 4096]
    if len(seg) < 4096:
        return ""
    sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
    f = np.fft.rfftfreq(len(seg), 1 / sr)
    m = (f >= lo) & (f <= hi)
    if not m.any() or sp[m].max() < 1e-3:
        return ""
    fr = f[m][int(np.argmax(sp[m]))]
    midi = int(round(69 + 12 * np.log2(fr / 440)))
    return NOTE[midi % 12] + str(midi // 12 - 1)


def stem_lanes(stem_dir, sr: int) -> tuple[dict, dict]:
    """Onsets per stem: drums split into kick / snare / hat, bass and other with note names."""
    lanes, envs = {}, {}
    d = Path(stem_dir)
    for name in STEM_NAMES:
        p = d / f"{name}.wav"
        if not p.is_file():
            continue
        x = media.load_audio(p, sr)
        envs[name] = env_db(x, sr)
        on = onsets_mod.detect(x, sr)
        items = []
        for t, s, b in zip(on.times, on.strength, on.band):
            if s < 0.12:
                continue
            item = {"t": round(float(t), 4), "s": round(float(s), 2)}
            if name == "drums":
                i = int(round(t * on.fps)) + 2
                sl = slice(max(0, i - 1), min(len(on.mid), i + 2))
                mid, high = float(on.mid[sl].max()), float(on.high[sl].max())
                item["c"] = "kick" if b == "low" else ("snare" if mid >= 0.5 * high else "hat")
            elif name == "bass":
                item["note"] = pitch(x, sr, t, 30, 300)
            else:
                item["note"] = pitch(x, sr, t, 150, 2000)
            items.append(item)
        lanes[name] = items
    return lanes, envs


def build(video, out_dir, music=None, plan=None, music_offset: float = 0.0, stems=None, separate: bool = False,
          title: str = "", fps=None, bpm=None, meter: int = 4, bar_line=None) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    report, pic, mus = check_mod.run(video, plan, music=music, music_offset=music_offset, fps=fps, bpm=bpm, meter=meter, bar_line=bar_line)
    sr = 44100
    info = media.probe(video)
    audio = {}
    if info["audio"] is not None:
        media.write_wav(out / "film_audio.wav", media.load_audio(video, sr, channels=2), sr)
        audio["film"] = "film_audio.wav"
    if music:
        y = media.load_audio(music, sr, channels=2)
        if music_offset > 0:
            y = np.r_[np.zeros((int(round(music_offset * sr)), 2)), y]
        elif music_offset < 0:
            y = y[int(round(-music_offset * sr)) :]
        media.write_wav(out / "music.wav", y, sr)
        audio["music"] = "music.wav"
    media.make_proxy(video, out / "video.mp4")

    stem_dir = None
    if separate:
        from . import stems as stems_mod

        stem_dir = out / "stems"
        stems_mod.separate(out / ("music.wav" if music else "film_audio.wav"), stem_dir)
    elif stems:
        stem_dir = Path(stems)
    lanes, stem_env = ({}, {})
    if stem_dir is not None:
        lanes, stem_env = stem_lanes(stem_dir, 22050)
        for name in lanes:
            src = stem_dir / f"{name}.wav"
            dst = out / f"stem_{name}.wav"
            if src.resolve() != dst.resolve():
                media.write_wav(dst, media.load_audio(src, sr, channels=2), sr)
            audio[f"stem_{name}"] = dst.name

    g = mus.grid
    mix_env = env_db(np.asarray(_mix_for_env(video, music, music_offset)), 22050)
    events = []
    for e in pic.events:
        if e["strength"] < 0.15:
            continue
        hit = mus.nearest(e["t"], 3, within=0.5, min_strength=check_mod.HEARD)
        off = None if hit is None else round((hit["t"] - e["t"]) * 1000, 1)
        events.append({"f": e["frame"], "t": e["t"], "kind": e["kind"], "s": e["strength"], "off_ms": off,
                       "verdict": check_mod.verdict(off), "near": None if hit is None else hit["t"]})
    probs = check_mod.problems(report)
    texts = {}
    keep_lang = i18n.lang()
    for lg in ("en", "zh"):
        i18n.set_lang(lg)
        texts[lg] = [check_mod.describe(p, pic.fps) for p in probs]
    i18n.set_lang(keep_lang)
    data = {
        "version": 1,
        "title": title,
        "dur": round(max(pic.duration, mus.duration if music else 0), 4),
        "fps": pic.fps,
        "frames": pic.n,
        "video": "video.mp4",
        "audio": audio,
        "grid": None if g is None else {"bpm": round(g.bpm, 4), "beat": g.beat, "meter": g.meter, "steady": g.steady,
                                         "beats": [round(float(b), 4) for b in g.beats], "barOffset": g.bar_offset},
        "sections": [{"a": s["t"], "b": s["end"], "label": s["label"], "energy": s["energy"], "level": s["level"], "from_bar": s["from_bar"], "bars": s["bars"]} for s in mus.sections],
        "drops": mus.drops,
        "envHz": ENV_HZ,
        "env": {"mix": mix_env, **stem_env},
        "accents": [{k: a[k] for k in ("t", "tier", "band", "strength", "why") if k in a} for a in mus.accents],
        "stems": lanes,
        "change": [round(float(v), 1) for v in pic.change],
        "events": events,
        "moments": report["moments"],
        "missed": report["missed"],
        "problems": [{"t": p["t"], "frame": p["frame"], "what": p["what"], "en": texts["en"][i], "zh": texts["zh"][i]} for i, p in enumerate(probs)],
        "summary": report["summary"],
        "music": report["music"],
        "audio_offset_ms": report["audio_offset_ms"],
    }
    (out / "map.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    page = resources.files("kadian").joinpath("viewer/index.html")
    with resources.as_file(page) as src:
        shutil.copyfile(src, out / "index.html")
    return {"report": report, "dir": str(out), "problems": len(probs)}


def _mix_for_env(video, music, music_offset):
    from . import music as music_mod

    if music:
        return music_mod.load(music, 22050, music_offset)
    return media.load_audio(video, 22050)
