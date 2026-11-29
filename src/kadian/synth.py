"""Synthetic drums, music and video whose every event time is known. The tests use them to prove
the measurements, and `kadian demo` uses them to make a small example project.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np

from . import media

SR = 44100


def _t(dur, sr):
    return np.arange(int(dur * sr)) / sr


def kick(sr=SR, rng=None, gain=1.0):
    t = _t(0.4, sr)
    f = 48 + 110 * np.exp(-t / 0.025)
    body = np.sin(2 * np.pi * np.cumsum(f) / sr) * np.exp(-t / 0.13)
    rng = rng or np.random.default_rng(1)
    click = rng.normal(0, 1, len(t)) * np.exp(-t / 0.0015) * 0.25
    return gain * 0.9 * (body + click)


def snare(sr=SR, rng=None, gain=1.0):
    rng = rng or np.random.default_rng(2)
    t = _t(0.28, sr)
    noise = np.diff(rng.normal(0, 1, len(t) + 1)) * 0.5 * np.exp(-t / 0.07)
    tone = np.sin(2 * np.pi * 190 * t) * np.exp(-t / 0.05)
    return gain * 0.55 * (noise + 0.6 * tone)


def hat(sr=SR, rng=None, gain=1.0):
    rng = rng or np.random.default_rng(3)
    t = _t(0.07, sr)
    n = np.diff(np.diff(rng.normal(0, 1, len(t) + 2)))
    return gain * 0.12 * n * np.exp(-t / 0.014)


def crash(sr=SR, rng=None, gain=1.0):
    rng = rng or np.random.default_rng(4)
    t = _t(1.8, sr)
    n = np.diff(rng.normal(0, 1, len(t) + 1))
    return gain * 0.22 * n * np.exp(-t / 0.45)


def bass(freq, dur, sr=SR, gain=1.0):
    t = _t(dur, sr)
    env = np.minimum(1, t / 0.004) * np.exp(-t / max(0.15, dur * 0.6))
    tone = np.sin(2 * np.pi * freq * t) + 0.3 * np.sin(4 * np.pi * freq * t)
    return gain * 0.45 * tone * env


def pad(freqs, dur, sr=SR, gain=1.0):
    t = _t(dur, sr)
    env = np.minimum(1, t / 0.35) * np.minimum(1, (dur - t) / 0.3).clip(0, 1)
    return gain * 0.07 * sum(np.sin(2 * np.pi * f * t) for f in freqs) * env


CHORDS = [  # C, Am, F, G: a different root on every bar line
    ([261.6, 329.6, 392.0], 65.4),
    ([220.0, 261.6, 329.6], 55.0),
    ([174.6, 220.0, 261.6], 43.7),
    ([196.0, 246.9, 293.7], 49.0),
]


def _fade_out(s, sr, ms=30):
    """Every synthetic sound ends with a short fade, so cutting it off does not click."""
    n = min(len(s), int(sr * ms / 1000))
    out = s.copy()
    out[len(s) - n :] *= np.cos(np.linspace(0, np.pi / 2, n)) ** 2
    return out


class Song:
    """A drum-machine song on an exact grid. `events` holds the true start of every hit."""

    def __init__(self, bpm=118.4, lead=0.23, sr=SR, meter=4, tail=2.0):
        self.bpm, self.lead, self.sr, self.meter, self.tail = bpm, lead, sr, meter, tail
        self.beat = 60.0 / bpm
        self.parts: list[tuple[float, np.ndarray]] = []
        self.events: list[dict] = []
        self.bars = 0

    def t(self, bar, beat=1.0):
        """Time of a position: bar counts from 1, beat from 1 (1.5 = the 'and' of beat 1)."""
        return self.lead + ((bar - 1) * self.meter + (beat - 1)) * self.beat

    def add(self, when, sound, kind=None):
        self.parts.append((when, _fade_out(sound, self.sr)))
        if kind:
            self.events.append({"t": round(when, 6), "kind": kind})

    def bar(self, bar, kick_beats=(), snare_beats=(), hats=0, crash_on=False, bass_on=True, pad_on=True, gain=1.0):
        self.bars = max(self.bars, bar)
        chord, root = CHORDS[(bar - 1) % len(CHORDS)]
        if pad_on:
            self.add(self.t(bar), pad(chord, self.meter * self.beat + 0.3, self.sr, gain))
        if bass_on:
            for b in (1, 3):
                self.add(self.t(bar, b), bass(root, self.beat * 1.8, self.sr, gain), "bass")
        for b in kick_beats:
            self.add(self.t(bar, b), kick(self.sr, gain=gain), "kick")
        for b in snare_beats:
            self.add(self.t(bar, b), snare(self.sr, rng=np.random.default_rng(int(bar * 10 + b * 2)), gain=gain), "snare")
        if hats:
            step = self.meter / hats
            for i in range(hats):
                b = 1 + i * step
                self.add(self.t(bar, b), hat(self.sr, rng=np.random.default_rng(int(bar * 100 + i)), gain=gain * (1.0 if i % 2 == 0 else 0.7)), "hat")
        if crash_on:
            self.add(self.t(bar), crash(self.sr, gain=gain), "crash")

    def render(self):
        n = int((self.t(self.bars + 1) + self.tail) * self.sr)
        x = np.zeros(n)
        for when, s in self.parts:
            i = int(round(when * self.sr))
            j = min(n, i + len(s))
            x[i:j] += s[: j - i]
        peak = np.abs(x).max()
        if peak > 0.95:
            x *= 0.95 / peak
        self.events.sort(key=lambda e: e["t"])
        return x


def groove_song(bpm=118.4, lead=0.23, bars=8, sr=SR):
    """Kick on 1 and 3, snare on 2 and 4, eighth-note hats, bass and chords."""
    s = Song(bpm, lead, sr)
    for b in range(1, bars + 1):
        s.bar(b, kick_beats=(1, 3), snare_beats=(2, 4), hats=8)
    return s


def demo_song(sr=SR):
    """Twelve bars at 118.4 BPM, first beat at 0.23 s: intro, groove, a one-bar break, a drop with
    a crash on its first beat, and one last hit."""
    s = Song(118.4, 0.23, sr)
    for b in (1, 2):
        s.bar(b, hats=8, bass_on=False, gain=0.7)
    for b in (3, 4, 5, 6):
        s.bar(b, kick_beats=(1, 3), snare_beats=(2, 4), hats=8)
    s.bar(7, bass_on=False, gain=0.6)  # break: only the chord
    for b in (8, 9, 10, 11):
        s.bar(b, kick_beats=(1, 2, 3, 4), snare_beats=(2, 4), hats=16, crash_on=(b == 8), gain=1.25)
    s.bars = 12
    s.add(s.t(12), kick(sr, gain=1.3), "kick")
    s.add(s.t(12), crash(sr, gain=1.2), "crash")
    s.add(s.t(12), bass(65.4, 2.0, sr, gain=1.3), "bass")
    return s


# ---------------------------------------------------------------- video

PALETTE = [(38, 70, 140), (170, 60, 50), (40, 130, 90), (150, 120, 40), (110, 60, 150), (30, 120, 140), (160, 90, 120), (90, 100, 60)]


def _scene(k, frame, w, h):
    """A calm picture for scene k: a gradient and a slowly drifting disc, so frames inside a
    scene change a little and a cut changes everything."""
    c = np.array(PALETTE[k % len(PALETTE)], np.float32)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    img = c[None, None, :] * (0.55 + 0.45 * (xx / w))[..., None]
    cx = w * (0.5 + 0.2 * np.sin(k * 1.7 + frame * 0.02))
    cy = h * 0.5
    disc = ((xx - cx) ** 2 + (yy - cy) ** 2) < (h * 0.18) ** 2
    img[disc] = img[disc] * 0.4 + 150
    return img


def _box(img, x, y, size, color=(250, 250, 250)):
    h, w = img.shape[:2]
    x0, y0 = int(round(x)), int(round(y))
    x1, y1 = min(w, x0 + size), min(h, y0 + size)
    if x1 > max(0, x0) and y1 > max(0, y0):
        img[max(0, y0):y1, max(0, x0):x1] = color


def render_video(path, fps, duration, scene_at, overlays=(), audio=None, size=(640, 360)):
    """scene_at(frame) -> scene number; overlays: callables (img, frame) drawing on top."""
    w, h = size
    n = int(round(duration * fps))
    # A file, not a pipe: the usual Windows FFmpeg build (--disable-w32threads)
    # deadlocks while reading a long rawvideo stdin.
    raw_path = Path(str(path) + ".raw")
    try:
        with raw_path.open("wb") as raw:
            for f in range(n):
                img = _scene(scene_at(f), f, w, h)
                for draw in overlays:
                    draw(img, f)
                raw.write(np.clip(img, 0, 255).astype(np.uint8).tobytes())
        cmd = [media._tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", str(raw_path)]
        if audio is not None:
            cmd += ["-i", str(audio), "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "192k", "-shortest"]
        cmd += ["-filter_threads", "1", "-threads", "1", "-c:v", "libx264", "-x264-params", "threads=1:lookahead-threads=1",
                "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", "-g", str(int(fps)), str(path)]
        err_file = media.stderr_file()
        try:
            proc = subprocess.run(cmd, stderr=err_file, stdin=subprocess.DEVNULL)
            err = media.stderr_text(err_file)
        finally:
            err_file.close()
        if proc.returncode != 0:
            raise media.MediaError(err or "ffmpeg failed")
    finally:
        raw_path.unlink(missing_ok=True)


def make_demo(out_dir, fps=30):
    """Writes music.wav, video.mp4 (with the music in it) and plan.json into out_dir, and
    returns a dict describing what is deliberately wrong, so tests can check the findings."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    song = demo_song()
    x = song.render()
    media.write_wav(out / "music.wav", x, song.sr)
    T = song.t
    F = lambda t: int(round(t * fps))  # noqa: E731
    nominal = lambda bar: song.lead + (bar - 1) * 4 * 0.5  # noqa: E731  (what "120 BPM" would say)

    # Picture cuts (frame where the new scene starts) and what the plan says about them.
    cuts = [
        (F(T(3)), T(3), "verse starts"),
        (F(T(4)), T(4), "bar 4"),
        (F(T(5)) + 2, T(5), "bar 5 (rendered 2 frames late)"),
        (F(nominal(6)), nominal(6), "bar 6 (timed on a nominal 120 BPM grid)"),
        (F(T(8)), T(8), "drop"),
        (F(T(11, 1)), T(11, 1), "drop: flash 1"),
        (F(T(11, 2)), T(11, 2), "drop: flash 2"),
        (F(T(11, 3)), T(11, 3), "drop: flash 3"),
        (F(T(11, 4)), T(11, 4), "drop: flash 4"),
    ]
    cut_frames = sorted(c[0] for c in cuts)

    def scene_at(f):
        return sum(1 for c in cut_frames if f >= c)

    # Two animations: a box that eases in and stops on the beat (bar 9) and one that appears on the beat (bar 10).
    ease_end = F(T(9))
    pop_at = F(T(10))

    def eased(img, f):
        k = f - (ease_end - 9)
        if k < 0 or f >= pop_at:  # stays until the next box takes over, on a beat
            return
        u = min(1.0, k / 9)
        e = 1 - (1 - u) ** 3  # fast, then slowing into the beat
        _box(img, -120 + e * 380, 120, 110)

    def popped(img, f):
        if pop_at <= f < cut_frames[5]:  # until the first flash of bar 11
            s = 110 + max(0, 6 - (f - pop_at)) * 4
            _box(img, 260 - (s - 110) / 2, 120 - (s - 110) / 2, s)

    # A planned hit inside the break (bar 7 beat 3): something moves, the music has nothing there.
    brk = F(T(7, 3))

    def break_move(img, f):
        if brk <= f < F(T(8)):  # slides until the drop cuts it away
            _box(img, 40 + (f - brk) * 6, 40, 70, (255, 220, 120))

    dur = T(13) + 0.6
    render_video(out / "video.mp4", fps, dur, scene_at, (eased, popped, break_move), audio=out / "music.wav")

    plan = {"fps": fps, "moments": [{"t": round(t, 4), "name": name, "kind": "cut", "weight": 2 if name == "drop" else 1} for _, t, name in cuts]}
    plan["moments"] += [
        {"t": round(T(7, 3), 4), "name": "break: a card slides in", "kind": "hit"},
        {"t": round(T(9), 4), "name": "box eases in and stops on the beat", "kind": "hit"},
        {"t": round(T(10), 4), "name": "box appears on the beat", "kind": "hit"},
    ]
    plan["moments"].sort(key=lambda m: m["t"])
    (out / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    return {
        "fps": fps, "bpm": song.bpm, "lead": song.lead, "events": song.events, "bar_time": {b: T(b) for b in range(1, 14)},
        "late_cut": T(5), "nominal_cut": nominal(6), "break_hit": T(7, 3), "eased_hit": T(9), "pop_hit": T(10), "last_hit": T(12),
    }
