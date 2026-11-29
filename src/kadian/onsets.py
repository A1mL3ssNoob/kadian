"""Where every note and drum hit starts, to the millisecond, how strong it is and which part of
the spectrum it lives in.

Two passes. A multi-band spectral flux (5.8 ms frames) finds the hits robustly even in a dense
mix. Each hit is then timed on a 1 ms energy envelope of the band it lives in, at the point
where the sound starts to rise out of what was there before - the start of the attack, not its
peak. On synthetic drums with known times this lands within a millisecond or two.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

SR = 22050
NFFT = 1024
HOP = 128
LOW_HZ, HIGH_HZ = 150.0, 4000.0  # low < 150 Hz <= mid < 4000 Hz <= high
N_BANDS = 36


def stft_mag(x: np.ndarray, nfft: int = NFFT, hop: int = HOP) -> np.ndarray:
    """Magnitude spectrogram; frame i is centred on sample i * hop."""
    pad = nfft // 2
    xp = np.pad(np.asarray(x, np.float32), (pad, pad))
    n = 1 + (len(xp) - nfft) // hop
    win = np.hanning(nfft).astype(np.float32)
    frames = sliding_window_view(xp, nfft)[::hop][:n]
    out = np.empty((n, nfft // 2 + 1), np.float32)
    for i in range(0, n, 2048):
        out[i : i + 2048] = np.abs(np.fft.rfft(frames[i : i + 2048] * win, axis=1))
    return out


def band_matrix(sr: int, nfft: int = NFFT, lo: float = 30.0, hi: float = 11000.0, n: int = N_BANDS):
    freqs = np.fft.rfftfreq(nfft, 1 / sr)
    edges = np.geomspace(lo, min(hi, sr / 2 * 0.95), n + 1)
    idx = np.searchsorted(edges, freqs, side="right") - 1
    m = np.zeros((len(freqs), n), np.float32)
    ok = (idx >= 0) & (idx < n)
    m[np.nonzero(ok)[0], idx[ok]] = 1.0
    centres = np.sqrt(edges[:-1] * edges[1:])
    keep = m.sum(axis=0) > 0
    return m[:, keep], centres[keep]


def sliding_median(v: np.ndarray, half: int) -> np.ndarray:
    if half < 1:
        return v.copy()
    p = np.pad(v, half, mode="edge")
    out = np.empty_like(v)
    win = sliding_window_view(p, 2 * half + 1)
    for i in range(0, len(v), 8192):
        out[i : i + 8192] = np.median(win[i : i + 8192], axis=1)
    return out


@dataclass
class Onsets:
    sr: int
    fps: float  # frame rate of the envelopes below
    env: np.ndarray  # total spectral flux per frame
    low: np.ndarray  # flux below LOW_HZ
    mid: np.ndarray
    high: np.ndarray
    rms_db: np.ndarray  # level per frame, dBFS
    bass_db: np.ndarray  # level below 150 Hz
    highs_db: np.ndarray  # level above 5 kHz
    times: np.ndarray = field(default_factory=lambda: np.zeros(0))  # attack start, s
    strength: np.ndarray = field(default_factory=lambda: np.zeros(0))  # 0..1, relative to the track's strong hits
    band: list = field(default_factory=list)  # "low" | "mid" | "high"
    level_db: np.ndarray = field(default_factory=lambda: np.zeros(0))  # peak level just after the attack

    @property
    def frame_times(self) -> np.ndarray:
        return np.arange(len(self.env)) / self.fps

    def as_list(self, t0: float = 0.0, t1: float = float("inf")) -> list[dict]:
        out = []
        for t, s, b, lv in zip(self.times, self.strength, self.band, self.level_db):
            if t0 <= t <= t1:
                out.append({"t": round(float(t), 4), "strength": round(float(s), 3), "band": b, "db": round(float(lv), 1)})
        return out


def _ms_db(v: np.ndarray, hop: int) -> np.ndarray:
    n = len(v) // hop
    e = (v[: n * hop].reshape(n, hop) ** 2).sum(axis=1)
    floor = max(float(e.max()) * 1e-10, 1e-20)
    return 10 * np.log10(e + floor)


def detect(x: np.ndarray, sr: int = SR, rel: float = 1.4, min_gap: float = 0.045, floor_q: float = 0.5) -> Onsets:
    """Find every attack in a mono signal."""
    x = np.asarray(x, np.float64)
    mag = stft_mag(x)
    m, centres = band_matrix(sr)
    bands = mag @ m
    lg = np.log1p(10.0 * bands)
    # compare with the louder of each band and its neighbours a moment ago, so a note that slides
    # in pitch (a kick's sweep, vibrato) is not taken for a new attack
    lag = 2
    prev = lg.copy()
    prev[:, 1:] = np.maximum(prev[:, 1:], lg[:, :-1])
    prev[:, :-1] = np.maximum(prev[:, :-1], lg[:, 1:])
    d = np.zeros_like(lg)
    d[lag:] = np.maximum(lg[lag:] - prev[:-lag], 0)
    lowm, highm = centres < LOW_HZ, centres >= HIGH_HZ
    midm = ~lowm & ~highm
    low = d[:, lowm].mean(axis=1) if lowm.any() else np.zeros(len(d))
    mid = d[:, midm].mean(axis=1) if midm.any() else np.zeros(len(d))
    high = d[:, highm].mean(axis=1) if highm.any() else np.zeros(len(d))
    env = d.sum(axis=1)
    fps = sr / HOP
    # level per frame in dBFS (a full-scale sine is -3 dB), over the same 46 ms as each frame
    c2 = np.r_[0.0, np.cumsum(x**2)]
    centre = np.arange(len(env)) * HOP
    lo_i, hi_i = np.clip(centre - NFFT // 2, 0, len(x)), np.clip(centre + NFFT // 2, 0, len(x))
    ms_pow = (c2[hi_i] - c2[lo_i]) / np.maximum(hi_i - lo_i, 1)
    rms_db = 10 * np.log10(np.maximum(ms_pow, 1e-12))
    freqs = np.fft.rfftfreq(NFFT, 1 / sr)
    p2 = mag.astype(np.float64) ** 2
    tot = p2.sum(axis=1) + 1e-20
    low_e = p2[:, freqs < LOW_HZ].sum(axis=1)
    mid_e = p2[:, (freqs >= LOW_HZ) & (freqs < HIGH_HZ)].sum(axis=1)
    high_e = p2[:, freqs >= HIGH_HZ].sum(axis=1)
    bass_db = rms_db + 10 * np.log10(np.maximum(low_e / tot, 1e-9))
    highs_db = rms_db + 10 * np.log10(np.maximum(p2[:, freqs >= 5000].sum(axis=1) / tot, 1e-9))
    del p2
    res = Onsets(sr=sr, fps=fps, env=env, low=low, mid=mid, high=high, rms_db=rms_db, bass_db=bass_db, highs_db=highs_db)
    if len(env) < 8 or env.max() <= 0:
        return res

    # peaks above the local median and a floor
    med = sliding_median(env, int(0.25 * fps))
    ref = float(np.quantile(env, 0.995))
    floor = max(float(np.quantile(env, floor_q)), 0.04 * ref)
    loud = rms_db > (rms_db.max() - 60)
    cand = np.nonzero((env[1:-1] >= env[:-2]) & (env[1:-1] > env[2:]) & (env[1:-1] > rel * med[1:-1] + 1e-9) & (env[1:-1] > floor) & loud[1:-1])[0] + 1
    gap = max(1, int(min_gap * fps))
    keep: list[int] = []
    taken = np.zeros(len(env), bool)
    for i in cand[np.argsort(-env[cand])]:
        if not taken[max(0, i - gap) : i + gap + 1].any():
            keep.append(int(i))
            taken[i] = True
    keep.sort()
    if not keep:
        return res

    # precise attack time on a 1 ms envelope of the band the hit lives in
    hop_ms = max(1, sr // 1000)
    d1 = np.diff(x, prepend=x[:1])
    d2 = np.diff(d1, prepend=d1[:1])
    envs = {"low": _ms_db(x, hop_ms), "mid": _ms_db(d1, hop_ms), "high": _ms_db(d2, hop_ms)}
    ms = hop_ms / sr
    nms = len(envs["low"])
    times, bandlist, levels = [], [], []
    for i in keep:
        # time it on the envelope where it stands out most (relative rise), which is not always
        # the band that carries the most power: a hat over a held bass note is clearest up high
        sl = slice(max(0, i - 1), i + 2)
        tb = ("low", "mid", "high")[int(np.argmax([low[sl].max(), mid[sl].max() * 0.8, high[sl].max() * 0.7]))]
        tc = i * HOP / sr
        t = _attack(envs[tb], tc, ms, nms)
        if t is None:
            fb = _band_of(low_e, mid_e, high_e, low, mid, high, i)
            if fb != tb:
                t = _attack(envs[fb], tc, ms, nms)
        if t is None:
            t = _attack(envs["low"], tc, ms, nms)
        if t is None:
            t = tc - 0.012
        t = max(0.0, t)
        c = int(round(t * fps))
        band = _band_of(low_e, mid_e, high_e, low, mid, high, c)
        times.append(t)
        bandlist.append(band)
        a = int(t * sr)
        seg = x[a : a + int(0.06 * sr)]
        levels.append(20 * np.log10(max(1e-6, float(np.abs(seg).max()) if len(seg) else 1e-6)))
    order = np.argsort(times)
    times_a = np.array(times)[order]
    # Strength: how much the hit stands out, judged in the band it lives in, so a kick under a
    # ringing cymbal still counts as a kick. Each band is compared with that band's own strong
    # hits; hats are scaled down because the ear (and an editor) follows kicks and snares.
    ks = np.array(keep)[order]
    def peak(arr):
        return np.array([arr[max(0, i - 1) : i + 2].max() for i in ks])
    parts = []
    for arr, wgt in ((env, 1.0), (low, 1.0), (mid, 0.9), (high, 0.4)):
        v = peak(arr)
        ref = float(np.quantile(v, 0.95)) if len(v) >= 8 else float(v.max())
        parts.append(wgt * v / max(ref, 1e-9))
    strength = np.max(parts, axis=0)
    # ...and scaled by how loud the hit is next to the loudest hits within 1.5 s: a hat 12 dB
    # under the kicks around it is a light hit, a soft piano note in a quiet intro is not
    lv = np.array(levels)[order]
    for k in range(len(times_a)):
        near = np.abs(times_a - times_a[k]) <= 1.5
        strength[k] *= np.clip(1 + (lv[k] - lv[near].max()) / 15.0, 0.3, 1.0)
    res.times = times_a
    res.strength = np.clip(strength / max(float(np.quantile(strength, 0.95)) if len(strength) >= 8 else float(strength.max()), 1e-9), 0, 1)
    res.band = [bandlist[k] for k in order]
    res.level_db = np.array(levels)[order]
    # two flux peaks can refine to the same attack; keep the stronger one
    if len(res.times) > 1:
        dup = np.r_[False, np.diff(res.times) < 0.02]
        if dup.any():
            keep_m = np.ones(len(res.times), bool)
            for k in np.nonzero(dup)[0]:
                if res.strength[k] > res.strength[k - 1]:
                    keep_m[k - 1] = False
                else:
                    keep_m[k] = False
            res.times, res.strength, res.level_db = res.times[keep_m], res.strength[keep_m], res.level_db[keep_m]
            res.band = [b for b, k in zip(res.band, keep_m) if k]
    return res


def _band_of(low_e, mid_e, high_e, low, mid, high, c: int) -> str:
    """Which part of the spectrum carries the new energy of this attack.

    Compares linear band power just after the onset with the median power just before it,
    gated by a 1.5x rise so a held bass note underneath a hi-hat does not steal the label,
    while a snare's tiny low-end leakage does not masquerade as a kick.
    """
    n = len(low_e)
    pre = slice(max(0, c - 6), max(1, min(n, c - 2)))
    post = slice(min(n - 1, max(0, c + 1)), min(n, max(1, c + 5)))

    def rise(e):
        b = float(np.median(e[pre])) if pre.stop > pre.start else 0.0
        a = float(e[post].max()) if post.stop > post.start else 0.0
        return max(a - 1.5 * b, 0.0)

    dl, dm, dh = rise(low_e), rise(mid_e), rise(high_e)
    tot = dl + dm + dh
    if tot <= 1e-12:
        sl = slice(max(0, c), min(len(low), c + 4))
        vals = [float(low[sl].max()), float(mid[sl].max()), float(high[sl].max())]
        return ("low", "mid", "high")[int(np.argmax(vals))]
    if dl / tot >= 0.25:
        return "low"
    return "mid" if dm / (dm + dh + 1e-20) >= 0.15 else "high"


def _attack(L: np.ndarray, tc: float, ms: float, n: int) -> float | None:
    """Start of the attack near tc on a 1 ms dB envelope: the steepest rise in the window, then
    back to where the level first climbs 30 % of the way from what was there before to the peak."""
    c = int(tc / ms)
    a, b = max(6, c - 40), min(n - 16, c + 20)
    if b <= a:
        return None
    base = a - 6
    sm = np.convolve(L[base : b + 16], np.ones(2) / 2, mode="same")
    idx = np.arange(a, b) - base
    slope = sm[idx] - sm[idx - 3]
    k = int(np.argmax(slope)) + a
    if slope[k - a] < 3.0:  # less than 3 dB rise in 3 ms: no clear attack in this band
        return None
    bg = float(np.median(L[max(0, k - 25) : max(1, k - 5)]))
    pk = float(L[k : k + 15].max())
    if pk - bg < 4.0:
        return None
    thr = bg + 0.3 * (pk - bg)
    j = k
    lo = max(0, k - 8)
    while j > lo and L[j - 1] >= thr:
        j -= 1
    while j < k + 3 and L[j] < thr:
        j += 1
    return j * ms
