"""The real beat grid of a track: tempo to a thousandth of a BPM, where each beat falls to the
millisecond, and which beat is the bar line.

Most music made with a computer (and every AI music generator) keeps an exact tempo, so the
whole track is fitted with one straight grid through the measured attacks: that is far more
precise than tracking beat by beat, and it keeps going through breaks where nothing plays.
When the fit shows the tempo moving (a live band, a tempo change), the beats are tracked one
by one instead and the result says so.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .onsets import HOP, NFFT, Onsets, stft_mag

TOL_MS = 12.0  # an attack within this of a grid line counts as on the grid


@dataclass
class Grid:
    bpm: float
    meter: int
    steady: bool
    beats: np.ndarray  # every beat, seconds
    bar_offset: int  # beats[bar_offset + k * meter] are the bar lines
    first_beat: float
    resid_ms: float  # spread of on-grid attacks around the grid
    on_grid: float  # share of the strong attacks that sit on the sixteenth grid
    drift_ms: list = field(default_factory=list)  # grid offset in successive 8 s windows
    candidates: list = field(default_factory=list)  # other tempi that fit, (bpm, relative score)
    downbeat_confidence: float = 0.0
    duration: float = 0.0
    half_hint: float | None = None  # set when every other beat is light: the beat may be this tempo
    tempo_shift: bool = False  # True when consecutive 8s windows jump sharply

    @property
    def beat(self) -> float:
        return 60.0 / self.bpm

    @property
    def bar_lines(self) -> np.ndarray:
        return self.beats[self.bar_offset :: self.meter]

    def position(self, t: float) -> tuple[int, float]:
        """(bar, beat) of a time; bar 1 starts at the first bar line, beats count from 1.0."""
        b = self.beats
        if len(b) < 2:
            return 1, 1.0
        k = int(np.searchsorted(b, t, side="right")) - 1
        if k < 0:
            frac = (t - b[0]) / (b[1] - b[0])
            k = 0
        elif k >= len(b) - 1:
            frac = (t - b[-1]) / (b[-1] - b[-2]) + (k - (len(b) - 1))
            k = len(b) - 1
        else:
            frac = (t - b[k]) / (b[k + 1] - b[k])
        if frac > 0.995:  # a hair before a beat is that beat
            k, frac = k + 1, frac - 1
        idx = k - self.bar_offset
        bar = idx // self.meter + 1
        beat = idx % self.meter + 1 + frac
        return int(bar), float(beat)

    def time_of(self, bar: int, beat: float = 1.0) -> float:
        """Inverse of position()."""
        pos = (bar - 1) * self.meter + (beat - 1) + self.bar_offset
        k = int(np.floor(pos))
        frac = pos - k
        b = self.beats
        if 0 <= k < len(b) - 1:
            return float(b[k] + frac * (b[k + 1] - b[k]))
        step = self.beat
        if k < 0:
            return float(b[0] + pos * step)
        return float(b[-1] + (pos - (len(b) - 1)) * step)

    def snap(self, t: float, division: int = 4) -> float:
        """Nearest grid line: division 1 = beats, 2 = eighths, 4 = sixteenths."""
        bar, beat = self.position(t)
        q = round((beat - 1) * division) / division + 1
        return self.time_of(bar, q)

    def grid_label(self, t: float, tol: float = 0.035) -> str:
        """'bar', 'beat', '8th', '16th' or 'off' for how a moment sits on the grid."""
        for name, div in (("beat", 1), ("8th", 2), ("16th", 4)):
            g = self.snap(t, div)
            if abs(g - t) <= tol:
                if name == "beat":
                    bar, beat = self.position(g)
                    if abs(beat - 1) < 1e-6 or abs(beat - 1 - self.meter) < 1e-6:
                        return "bar"
                return name
        return "off"

    def to_dict(self, fps: float | None = None, limit: int | None = None) -> dict:
        beats = []
        for i, t in enumerate(self.beats):
            bar, beat = self.position(float(t))
            d = {"t": round(float(t), 4), "bar": bar, "beat": int(round(beat))}
            if fps:
                d["frame"] = int(round(float(t) * fps))
            beats.append(d)
        bars = [b for b in beats if b["beat"] == 1]
        out = {
            "bpm": round(self.bpm, 4),
            "beat_seconds": round(self.beat, 6),
            "bar_seconds": round(self.beat * self.meter, 6),
            "meter": self.meter,
            "steady": self.steady,
            "tempo_shift": self.tempo_shift,
            "first_beat": round(self.first_beat, 4),
            "first_bar_line": round(float(self.bar_lines[0]), 4) if len(self.bar_lines) else None,
            "downbeat_confidence": round(self.downbeat_confidence, 2),
            "residual_ms": round(self.resid_ms, 2),
            "on_grid_share": round(self.on_grid, 3),
            "drift_ms": self.drift_ms,
            "other_tempi": [[round(b, 2), round(s, 2)] for b, s in self.candidates],
            "maybe_half_tempo": round(self.half_hint, 3) if self.half_hint else None,
            "fps": fps,
            "bars": bars if limit is None else bars[:limit],
            "beats": beats if limit is None else beats[: limit * self.meter],
        }
        return out


# ------------------------------------------------------------------ tempo candidates

def _prior(bpm):
    return np.exp(-0.5 * (np.log2(bpm / 120.0) / 0.9) ** 2)


def tempo_candidates(env: np.ndarray, fps: float, hint: float | None = None, lo: float = 50, hi: float = 220) -> list[tuple[float, float]]:
    """Tempi from the autocorrelation of the onset envelope, best first, scores 0..1."""
    e = env - np.convolve(env, np.ones(int(fps)) / int(fps), mode="same")
    e = np.maximum(e, 0)
    n = len(e)
    f = np.fft.rfft(e, 2 * n)
    ac = np.fft.irfft(f * np.conj(f))[:n]
    ac /= ac[0] + 1e-12
    if hint:
        lo, hi = hint / 1.08, hint * 1.08
    lags = np.arange(max(2, int(fps * 60 / hi)), min(n - 1, int(fps * 60 / lo) + 2))
    if not len(lags):
        return []
    score = ac[lags].copy()
    # a true beat period also repeats at twice and three times the lag
    for m, w in ((2, 0.5), (3, 0.25)):
        idx = lags * m
        ok = idx < n
        score[ok] += w * ac[idx[ok]]
    bpms = 60 * fps / lags
    if not hint:
        score = score * _prior(bpms)
    out = []
    for k in np.argsort(-score):
        if len(out) >= 6:
            break
        if 0 < k < len(score) - 1 and score[k] >= score[k - 1] and score[k] >= score[k + 1]:
            a, b, c = score[k - 1], score[k], score[k + 1]
            den = a - 2 * b + c
            off = 0.5 * (a - c) / den if den else 0.0
            bpm = 60 * fps / (lags[k] + off)
            if all(abs(bpm - o[0]) / o[0] > 0.03 for o in out):
                out.append((float(bpm), float(b)))
    if not out:
        k = int(np.argmax(score))
        out.append((float(bpms[k]), float(score[k])))
    top = out[0][1] or 1.0
    return [(b, s / top) for b, s in out]


# ------------------------------------------------------------------ straight-grid fit

def _plv(times, w, period, harmonics=(1, 2, 4)):
    s = 0.0
    for h in harmonics:
        z = np.exp(2j * np.pi * h * times[None, :] / period[:, None]) @ w
        s = s + np.abs(z)
    return s / (w.sum() * len(harmonics))


def refine_tempo(times: np.ndarray, w: np.ndarray, bpm0: float, duration: float, span: float = 0.015) -> float:
    """The tempo at which the attacks line up best, searched finely around bpm0."""
    if len(times) < 8:
        return bpm0
    step = max(0.0005, 0.003 * bpm0 / max(duration, 1.0))
    cands = np.arange(bpm0 * (1 - span), bpm0 * (1 + span) + step / 2, step)
    best, best_score = bpm0, -1.0
    for chunk in np.array_split(cands, max(1, len(cands) // 400)):
        sc = _plv(times, w, 60.0 / chunk)
        k = int(np.argmax(sc))
        if sc[k] > best_score:
            best, best_score = float(chunk[k]), float(sc[k])
    # finer pass
    step2 = step / 20
    cands = np.arange(best - step, best + step + step2 / 2, step2)
    sc = _plv(times, w, 60.0 / cands)
    return float(cands[int(np.argmax(sc))])


def fit_grid(times: np.ndarray, w: np.ndarray, bpm: float, sub: int = 4, low: np.ndarray | None = None):
    """Least-squares straight grid through the attacks near the sixteenth lines.
    Returns (phase of a beat, beat length, kept mask, residuals)."""
    beat = 60.0 / bpm
    q = beat / sub
    # start from the sixteenth lines, which nearly every attack shares; which of them is the beat
    # is decided at the end
    z = (np.exp(2j * np.pi * times / q) * w).sum()
    phase = (np.angle(z) / (2 * np.pi)) * q
    keep = np.zeros(len(times), bool)
    r = np.zeros(len(times))
    for tol in (0.030, 0.020, 0.015, TOL_MS / 1000, TOL_MS / 1000):
        n = np.round((times - phase) / q)
        r = times - (phase + n * q)
        keep = np.abs(r) < tol
        if keep.sum() < 6:
            break
        A = np.stack([np.ones(keep.sum()), n[keep]], axis=1)
        W = np.sqrt(w[keep])
        sol = np.linalg.lstsq(A * W[:, None], times[keep] * W, rcond=None)[0]
        phase, q = float(sol[0]), float(sol[1])
    n = np.round((times - phase) / q)
    r = times - (phase + n * q)
    keep = np.abs(r) < TOL_MS / 1000
    beat = q * sub
    # the beat is the sixteenth position that carries the most attack weight, low-band attacks
    # (kick, bass) counting double: off-beat hats are many but light
    wl = w if low is None else w * np.where(low, 2.0, 1.0)
    pos = (n.astype(int) % sub + sub) % sub
    k = int(np.argmax([wl[keep & (pos == o)].sum() for o in range(sub)]))
    phase = (phase + k * q) % beat
    return phase, beat, keep, r


# ------------------------------------------------------------------ beat-by-beat tracking

def track_beats(env: np.ndarray, fps: float, bpm: float, tightness: float = 300.0) -> np.ndarray:
    """Dynamic-programming beat tracker (Ellis 2007) for music whose tempo moves. Frame indices."""
    period = fps * 60.0 / bpm
    e = env / (env.std() + 1e-9)
    half = int(period)
    k = np.arange(-half, half + 1)
    local = np.convolve(e, np.exp(-0.5 * (k * 32.0 / period) ** 2), mode="same")
    n = len(local)
    lo, hi = int(round(period / 2)), int(round(period * 2))
    offs = np.arange(-hi, -lo + 1)
    cost = -tightness * np.log(-offs / period) ** 2
    cum = local.copy()
    back = np.full(n, -1)
    for i in range(lo, n):
        j = i + offs
        ok = j >= 0
        c = cum[j[ok]] + cost[ok]
        m = int(np.argmax(c))
        if c[m] > 0:
            cum[i] = local[i] + c[m]
            back[i] = j[ok][m]
    tail = np.arange(max(0, n - int(period * 1.5)), n)
    i = int(tail[np.argmax(cum[tail])])
    out = []
    while i >= 0:
        out.append(i)
        i = int(back[i])
    return np.array(out[::-1])


# ------------------------------------------------------------------ bar lines

def chroma(x: np.ndarray, sr: int, nfft: int = 4096, hop: int = 512):
    mag = stft_mag(x, nfft, hop)
    f = np.fft.rfftfreq(nfft, 1 / sr)
    use = (f > 55) & (f < 4200)
    pc = (np.round(69 + 12 * np.log2(f[use] / 440.0)).astype(int)) % 12
    m = np.zeros((use.sum(), 12), np.float32)
    m[np.arange(use.sum()), pc] = 1
    c = mag[:, use] @ m
    t = np.arange(len(c)) * hop / sr
    return c, t


def find_bar_offset(beats: np.ndarray, on: Onsets, chroma_m, chroma_t, meter: int) -> tuple[int, float]:
    """Which beat of each group of `meter` is the bar line: chords change, the bass and the kick
    land, and the level jumps on bar lines more than anywhere else."""
    if len(beats) < meter * 2:
        return 0, 0.0
    ft = on.frame_times
    low_at = np.array([on.low[max(0, i - 4) : i + 5].max() if i < len(on.low) else 0 for i in np.searchsorted(ft, beats)])
    # harmonic change across each beat: chroma of the beat before vs the beat after
    change = np.zeros(len(beats))
    level = np.zeros(len(beats))
    rms_t = ft
    loud = float(np.quantile(np.linalg.norm(chroma_m, axis=1), 0.9)) if len(chroma_m) else 0.0
    for k in range(1, len(beats) - 1):
        a = (chroma_t >= beats[k - 1]) & (chroma_t < beats[k])
        b = (chroma_t >= beats[k]) & (chroma_t < beats[k + 1])
        if a.any() and b.any():
            ca, cb = chroma_m[a].mean(axis=0), chroma_m[b].mean(axis=0)
            na, nb = np.linalg.norm(ca), np.linalg.norm(cb)
            if min(na, nb) > 0.05 * loud:  # silence on either side says nothing about chords
                change[k] = 1 - float(ca @ cb / (na * nb))
        ra = on.rms_db[(rms_t >= beats[k - 1]) & (rms_t < beats[k])]
        rb = on.rms_db[(rms_t >= beats[k]) & (rms_t < beats[k + 1])]
        if len(ra) and len(rb):
            level[k] = abs(float(np.mean(rb)) - float(np.mean(ra)))
    scores = []
    for feat, wgt in ((low_at, 1.0), (change, 1.5), (level, 0.5)):
        s = np.array([feat[o::meter].mean() if len(feat[o::meter]) else 0 for o in range(meter)])
        tot = s.sum()
        scores.append(wgt * (s / tot if tot > 0 else np.zeros(meter)))
    total = np.sum(scores, axis=0)
    order = np.argsort(-total)
    best = int(order[0])
    conf = float((total[order[0]] - total[order[1]]) / (total[order[0]] + 1e-9)) if meter > 1 else 1.0
    return best, conf


# ------------------------------------------------------------------ all together

def analyze(x: np.ndarray, sr: int, on: Onsets, bpm_hint: float | None = None, meter: int = 4, bar_line: float | None = None) -> Grid | None:
    duration = len(x) / sr
    strong = on.strength >= 0.15
    times, w = on.times[strong], on.strength[strong]
    low = np.array([b == "low" for b in on.band])[strong] if len(on.band) else None
    if len(times) < 8:
        return None
    cands = tempo_candidates(on.env, on.fps, bpm_hint)
    if not cands:
        return None
    bpm0 = cands[0][0]
    bpm = refine_tempo(times, w, bpm0, duration)
    phase, beat, keep, r = fit_grid(times, w, bpm, low=low)
    bpm = 60.0 / beat
    resid = float(np.std(r[keep]) * 1000) if keep.sum() > 2 else 99.0
    on_grid = float(w[keep].sum() / w.sum()) if w.sum() else 0.0

    # drift: the median offset of on-grid attacks in successive 8 s windows
    drift = []
    for w0 in np.arange(0, max(duration - 2, 0.1), 8.0):
        sel = keep & (times >= w0) & (times < w0 + 8)
        drift.append(None if sel.sum() < 3 else round(float(np.median(r[sel]) * 1000), 1))
    vals = [d for d in drift if d is not None]
    spread = (max(vals) - min(vals)) if vals else 0.0
    consec_jump = max((abs(b - a) for a, b in zip(vals, vals[1:])), default=0.0)
    tempo_shift = len(vals) >= 2 and (consec_jump > 20.0 or spread > 25.0)
    steady = on_grid >= 0.5 and spread <= 15.0

    if steady:
        k0 = int(np.ceil((-0.0005 - phase) / beat))
        k1 = int(np.floor((duration - phase) / beat))
        beats = phase + beat * np.arange(k0, k1 + 1)
    else:
        frames = track_beats(on.env, on.fps, bpm0)
        delay = _env_delay(on)
        beats = frames / on.fps - delay
        # pull each beat onto a real attack close by
        for i, t in enumerate(beats):
            j = int(np.argmin(np.abs(on.times - t))) if len(on.times) else -1
            if j >= 0 and abs(on.times[j] - t) < 0.03 and on.strength[j] >= 0.2:
                beats[i] = on.times[j]
        beats = beats[beats >= -0.0005]
        # tracked beats are only trusted while something plays
        if len(on.times):
            beats = beats[(beats >= on.times[0] - 0.05) & (beats <= on.times[-1] + 0.05)]
        if len(beats) >= 2:
            ibis = np.diff(beats)
            bpm = 60.0 / float(np.median(ibis))
            if len(ibis) >= 6:
                k3 = max(2, len(ibis) // 3)
                bpm_a = 60.0 / float(np.median(ibis[:k3]))
                bpm_b = 60.0 / float(np.median(ibis[-k3:]))
                if min(bpm_a, bpm_b) > 0 and abs(bpm_b - bpm_a) / min(bpm_a, bpm_b) >= 0.05:
                    tempo_shift = True
    if len(beats) < 2:
        return None

    # Every other beat holding only light hits (hats between the kicks and snares) means those
    # are subdivisions and the beat may be half as fast. Above 140 BPM that is taken as fact;
    # below, it is only reported, because slow music with a light backbeat looks the same.
    half_hint = None
    par = _parity_strength(beats, on) if not bpm_hint else None
    if par is not None and min(par) < 0.62 * max(par):
        if bpm > 140:
            beats = beats[int(np.argmax(par))::2]
            cands = [(bpm, 1.0)] + [c for c in cands if abs(c[0] - bpm / 2) / bpm > 0.03 and abs(c[0] - bpm) / bpm > 0.03]
            bpm /= 2
        else:
            half_hint = bpm / 2

    cm, ct = chroma(x, sr)
    if bar_line is not None:
        k = int(np.argmin(np.abs(beats - bar_line)))
        offset, conf = k % meter, 1.0
    else:
        offset, conf = find_bar_offset(beats, on, cm, ct, meter)
    others = [(b, sc) for b, sc in cands if sc > 0.3 and abs(b - bpm) / bpm > 0.03]
    return Grid(bpm=float(bpm), meter=meter, steady=bool(steady), beats=np.asarray(beats, float), bar_offset=int(offset),
                first_beat=float(beats[0]), resid_ms=resid, on_grid=on_grid, drift_ms=drift, candidates=others,
                downbeat_confidence=conf, duration=duration, half_hint=half_hint, tempo_shift=bool(tempo_shift))


def _parity_strength(beats: np.ndarray, on: Onsets):
    """Mean strength of the hits on even and on odd beats (0 where nothing hits)."""
    if len(beats) < 8 or not len(on.times):
        return None
    j = np.searchsorted(on.times, beats)
    v = np.zeros(len(beats))
    for k, t in enumerate(beats):
        for i in (j[k] - 1, j[k]):
            if 0 <= i < len(on.times) and abs(on.times[i] - t) < 0.03:
                v[k] = max(v[k], on.strength[i])
    if (v > 0).sum() < 8:
        return None
    return float(v[0::2].mean()), float(v[1::2].mean())


def _env_delay(on: Onsets) -> float:
    """How far the flux envelope's peaks sit after the true attack starts, measured on this track."""
    if not len(on.times):
        return NFFT / 2 / on.sr * 0.4
    idx = np.searchsorted(on.frame_times, on.times)
    d = []
    for t, i in zip(on.times, idx):
        lo, hi = max(0, i - 2), min(len(on.env), i + 10)
        if hi > lo:
            d.append((lo + int(np.argmax(on.env[lo:hi]))) * HOP / on.sr - t)
    return float(np.median(d)) if d else 0.0
