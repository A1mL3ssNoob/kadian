"""What the picture does, frame by frame: how much it changes from the frame before, where the
hard cuts are and where something else jumps out (a flash, an element popping in, a fast move).

The change score of frame i is the mean absolute difference from frame i-1 on a small grey copy
(0-255 scale) plus a third of the biggest change inside any one block of a 6 x 8 grid, so a small
element that appears still counts. An event is a frame whose change stands out from the frames
around it; its strength is that prominence on a fixed scale (40 = 1.0, about a full cut), so
numbers mean the same thing from one video to the next.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import media

STRENGTH_SCALE = 40.0
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".ts", ".flv"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


@dataclass
class Picture:
    fps: float
    n: int
    width: int
    height: int
    change: np.ndarray  # per frame
    diff: np.ndarray
    local: np.ndarray
    luma: np.ndarray
    hist_diff: np.ndarray = field(default_factory=lambda: np.zeros(0))
    rgb_mean: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))
    focus_xy: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))
    variable_rate: bool = False
    events: list = field(default_factory=list)

    @property
    def duration(self) -> float:
        return self.n / self.fps

    def frame(self, t: float) -> int:
        return int(round(t * self.fps))

    def around(self, f: int, before: int | None = None, after: int | None = None):
        """(frame with the biggest change near f, its prominence-based strength). By default it
        looks a quarter of a second back (a move that eases into the beat peaks early) and a
        tenth of a second ahead."""
        before = int(round(0.27 * self.fps)) if before is None else before
        after = max(2, int(round(0.1 * self.fps))) if after is None else after
        lo, hi = max(1, f - before), min(self.n - 1, f + after)
        if hi < lo:
            return f, 0.0
        j = lo + int(np.argmax(self.change[lo : hi + 1]))
        return j, _strength(self.change, j)


def _baseline(s: np.ndarray, i: int, half: int = 6) -> float:
    lo, hi = max(0, i - half), min(len(s), i + half + 1)
    ring = np.r_[s[lo : max(lo, i - 1)], s[min(hi, i + 2) : hi]]
    return float(np.median(ring)) if len(ring) else 0.0


def _strength(s: np.ndarray, i: int) -> float:
    return float(np.clip((s[i] - _baseline(s, i)) / STRENGTH_SCALE, 0, 1.5))


def _image_focus(im: np.ndarray) -> list[float]:
    arr = im.astype(np.float32)
    if arr.ndim == 3:
        gray = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    else:
        gray = arr
    h, w = gray.shape[:2]
    if h < 4 or w < 4:
        return [0.5, 0.5]
    gx = np.abs(np.diff(gray, axis=1, prepend=gray[:, :1]))
    gy = np.abs(np.diff(gray, axis=0, prepend=gray[:1, :]))
    w_map = (gx + gy) ** 2
    w_map[0, :] = 0.0
    w_map[-1, :] = 0.0
    w_map[:, 0] = 0.0
    w_map[:, -1] = 0.0
    tot = float(w_map.sum())
    if tot <= 1e-3:
        return [0.5, 0.5]
    xs = np.linspace(0.5 / w, 1.0 - 0.5 / w, w, dtype=np.float32)[None, :]
    ys = np.linspace(0.5 / h, 1.0 - 0.5 / h, h, dtype=np.float32)[:, None]
    cx = float(np.clip((w_map * xs).sum() / tot, 0.1, 0.9))
    cy = float(np.clip((w_map * ys).sum() / tot, 0.1, 0.9))
    return [round(cx, 3), round(cy, 3)]


def analyze(path, fps: float | None = None) -> Picture:
    f = media.video_features(path, fps=fps)
    diff, local = f["diff"], f["local"]
    change = diff + local / 3.0
    pic = Picture(fps=f["fps"], n=f["n"], width=f["width"], height=f["height"], change=change, diff=diff,
                  local=local, luma=f["luma"], hist_diff=f.get("hist_diff", np.zeros_like(diff)),
                  rgb_mean=f.get("rgb_mean", np.zeros((len(diff), 3))),
                  focus_xy=f.get("focus_xy", np.full((len(diff), 2), 0.5, dtype=np.float32)),
                  variable_rate=f["variable_rate"])
    pic.events = find_events(pic)
    return pic


def find_events(pic: Picture, min_strength: float = 0.06) -> list[dict]:
    s, d = pic.change, pic.diff
    h = pic.hist_diff if len(pic.hist_diff) == len(s) else np.zeros_like(s)
    out = []
    for i in range(1, len(s)):
        nxt = s[i + 1] if i + 1 < len(s) else -1.0
        if not (s[i] >= s[i - 1] and s[i] > nxt):
            continue
        st = _strength(s, i)
        if st < min_strength:
            continue
        base_d = _baseline(d, i)
        neighbours = max(d[i - 1], d[i + 1] if i + 1 < len(d) else 0.0)
        pixel_cut = d[i] >= max(8.0, 4 * base_d + 3) and d[i] >= 2.5 * neighbours
        base_h = _baseline(h, i)
        h_neigh = max(h[i - 1], h[i + 1] if i + 1 < len(h) else 0.0)
        hist_cut = h[i] >= max(30.0, 4 * base_h + 12.0) and h[i] >= 2.2 * h_neigh and d[i] >= 6.0
        cut = pixel_cut or hist_cut
        out.append({"frame": i, "t": round(i / pic.fps, 4), "kind": "cut" if cut else "change", "strength": round(st, 3),
                    "change": round(float(s[i]), 2), "hist_diff": round(float(h[i]), 1)})
    return out


def _motion_energy(mean_motion: float) -> str:
    return "low" if mean_motion < 4.0 else ("mid" if mean_motion < 14.0 else "high")


def inspect_clip(path, fps: float | None = None, top_peaks: int = 8) -> dict:
    """Analyze a source video clip BEFORE cutting it into a montage:
    finds usable active bounds (skipping leading/trailing black or frozen frames),
    safe_active (skipping AI head/tail edge wobble), hidden internal hard cuts,
    color/energy/saliency-focus metadata per segment, and top motion/action peaks."""
    pic = analyze(path, fps=fps)
    n = pic.n
    # Usable range: frames that are neither near-black nor dead-frozen at head/tail
    active = [i for i in range(n) if pic.luma[i] >= 8.0 and (i == 0 or pic.change[i] >= 0.35 or (i + 1 < n and pic.change[i + 1] >= 0.35))]
    if active:
        a0, a1 = active[0], active[-1]
    else:
        a0, a1 = 0, max(0, n - 1)

    sa0, sa1 = a0, a1
    if a1 - a0 + 1 > max(15, int(round(1.5 * pic.fps))):
        mid_lo = a0 + int(round((a1 - a0) * 0.2))
        mid_hi = a0 + int(round((a1 - a0) * 0.8))
        med_mid = float(np.median(pic.change[mid_lo:mid_hi])) if mid_hi > mid_lo else 0.0
        if med_mid > 0.2:
            head_end = min(a1 - 1, a0 + 8)
            while sa0 < head_end and pic.change[sa0 + 1] > 2.2 * med_mid and pic.change[sa0 + 1] > 6.0:
                sa0 += 1
            tail_start = max(sa0 + 1, a1 - 8)
            while sa1 > tail_start and pic.change[sa1] > 2.2 * med_mid and pic.change[sa1] > 6.0:
                sa1 -= 1

    internal_cuts = [e for e in pic.events if e["kind"] == "cut" and 1 < e["frame"] < n - 1]
    # Motion / action peaks (non-cut peaks or big visual shifts spaced >= 0.35s apart)
    min_gap = max(1, int(round(0.35 * pic.fps)))
    cands = sorted(pic.events, key=lambda e: -e["strength"])
    peaks = []
    for e in cands:
        if e["kind"] == "cut":
            continue
        if len(peaks) >= top_peaks:
            break
        if all(abs(e["frame"] - p["frame"]) >= min_gap for p in peaks):
            peaks.append(e)
    peaks.sort(key=lambda e: e["frame"])

    # Segments bounded by internal cuts so AI can pick a clean cut-free sub-clip
    bounds = [a0] + [c["frame"] for c in internal_cuts if a0 < c["frame"] < a1] + [a1 + 1]
    segments = []
    has_rgb = len(pic.rgb_mean) == n
    has_focus = len(pic.focus_xy) == n
    for s0, s1 in zip(bounds, bounds[1:]):
        dur = (s1 - s0) / pic.fps
        if dur >= 0.1:
            seg_d = pic.change[s0:s1]
            mean_m = round(float(seg_d.mean()) if len(seg_d) else 0.0, 2)
            peak_m = round(float(seg_d.max()) if len(seg_d) else 0.0, 2)
            energy = _motion_energy(mean_m)
            avg_luma = round(float(pic.luma[s0:s1].mean()), 1) if len(pic.luma[s0:s1]) else 0.0
            if has_rgb and s1 > s0:
                rgb_vals = [int(round(v)) for v in pic.rgb_mean[s0:s1].mean(axis=0)]
            else:
                rgb_vals = [int(round(avg_luma))] * 3
            if has_focus and s1 > s0:
                seg_xy = pic.focus_xy[s0:s1]
                focus = [
                    round(float(np.clip(np.median(seg_xy[:, 0]), 0.1, 0.9)), 3),
                    round(float(np.clip(np.median(seg_xy[:, 1]), 0.1, 0.9)), 3),
                ]
            else:
                focus = [0.5, 0.5]
            color_hex = f"#{rgb_vals[0]:02x}{rgb_vals[1]:02x}{rgb_vals[2]:02x}"
            seg_peaks = [p for p in peaks if s0 <= p["frame"] < s1]
            best_f = max(seg_peaks, key=lambda p: p["strength"])["frame"] if seg_peaks else int((s0 + s1) // 2)
            rec = "intro/break" if energy == "low" else ("drop/climax" if energy == "high" else "groove")
            segments.append({
                "start_frame": int(s0), "end_frame": int(s1),
                "start_t": round(s0 / pic.fps, 4), "end_t": round(s1 / pic.fps, 4),
                "duration": round(dur, 4),
                "mean_motion": mean_m,
                "peak_motion": peak_m,
                "motion_energy": energy,
                "avg_luma": avg_luma,
                "avg_rgb": rgb_vals,
                "color_hex": color_hex,
                "focus": focus,
                "best_frame": int(best_f),
                "recommended_for": rec,
                "action_peaks": seg_peaks,
            })

    return {
        "path": str(path),
        "fps": pic.fps,
        "frames": n,
        "duration": round(pic.duration, 4),
        "width": pic.width,
        "height": pic.height,
        "variable_rate": pic.variable_rate,
        "active": {"start_frame": int(a0), "end_frame": int(a1), "start_t": round(a0 / pic.fps, 4), "end_t": round(a1 / pic.fps, 4)},
        "safe_active": {"start_frame": int(sa0), "end_frame": int(sa1), "start_t": round(sa0 / pic.fps, 4), "end_t": round(sa1 / pic.fps, 4)},
        "internal_cuts": internal_cuts,
        "segments": segments,
        "action_peaks": peaks,
    }


def table(pic: Picture, t0: float, t1: float) -> list[dict]:
    i0, i1 = max(0, pic.frame(t0)), min(pic.n - 1, pic.frame(t1))
    return [{"frame": i, "t": round(i / pic.fps, 4), "change": round(float(pic.change[i]), 2), "luma": round(float(pic.luma[i]), 1)}
            for i in range(i0, i1 + 1)]


# ---------------------------------------------------------------- batch scanner & shot matching

def _collect_media_files(paths) -> list[Path]:
    if isinstance(paths, (str, bytes)) or hasattr(paths, "__fspath__"):
        paths = [paths]
    files: list[Path] = []
    seen: set[Path] = set()
    for raw in paths:
        p = Path(raw)
        if p.is_file():
            if p.suffix.lower() in VIDEO_EXTS or p.suffix.lower() in IMAGE_EXTS:
                rp = p.resolve()
                if rp not in seen:
                    seen.add(rp)
                    files.append(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file() and (child.suffix.lower() in VIDEO_EXTS or child.suffix.lower() in IMAGE_EXTS):
                    rp = child.resolve()
                    if rp not in seen:
                        seen.add(rp)
                        files.append(child)
        else:
            raise media.MediaError(f"Path not found: {raw}")
    if not files:
        raise media.MediaError("No video or image files found.")
    return files


def scan_clips(paths, fps: float | None = None, top_peaks: int = 5) -> dict:
    """Scan a folder or list of video/image assets into a ranked segment inventory."""
    files = _collect_media_files(paths)
    clips_summary = []
    segments = []
    n_vid = 0
    n_img = 0
    seg_idx = 0

    for p in files:
        ext = p.suffix.lower()
        if ext in IMAGE_EXTS:
            info = media.probe(p)
            v = info["video"]
            if v is None:
                continue
            n_img += 1
            im = media.grab_frames(p, [0], fps or 30.0, width=96)[0].astype(np.float32)
            rgb = [int(round(x)) for x in im.mean(axis=(0, 1))]
            luma = round(float(0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]), 1)
            seg_idx += 1
            sid = f"S{seg_idx:02d}"
            seg = {
                "id": sid,
                "src": str(p),
                "is_image": True,
                "fps": float(fps or 30.0),
                "width": v["width"],
                "height": v["height"],
                "start_frame": 0,
                "end_frame": 1,
                "start_t": 0.0,
                "end_t": 0.0,
                "duration": None,
                "mean_motion": 0.0,
                "peak_motion": 0.0,
                "motion_energy": "low",
                "avg_luma": luma,
                "avg_rgb": rgb,
                "color_hex": f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}",
                "focus": _image_focus(im),
                "best_frame": 0,
                "recommended_for": "intro/break",
                "action_peaks": [],
            }
            segments.append(seg)
            clips_summary.append({"src": str(p), "is_image": True, "width": v["width"], "height": v["height"], "segments": [sid]})
        else:
            info = inspect_clip(p, fps=fps, top_peaks=top_peaks)
            n_vid += 1
            c_ids = []
            for s in info["segments"]:
                seg_idx += 1
                sid = f"S{seg_idx:02d}"
                c_ids.append(sid)
                seg = dict(s)
                seg.update({
                    "id": sid,
                    "src": str(p),
                    "is_image": False,
                    "fps": info["fps"],
                    "width": info["width"],
                    "height": info["height"],
                })
                segments.append(seg)
            clips_summary.append({
                "src": str(p), "is_image": False, "duration": info["duration"],
                "fps": info["fps"], "width": info["width"], "height": info["height"],
                "internal_cuts": len(info["internal_cuts"]), "segments": c_ids,
            })

    return {
        "clips": clips_summary,
        "segments": segments,
        "summary": {"files": len(files), "videos": n_vid, "images": n_img, "segments": len(segments)},
    }


def _fit_thumb(im: np.ndarray, tw: int, th: int) -> np.ndarray:
    if im.shape[0] == th and im.shape[1] == tw:
        return im
    sh, sw = im.shape[:2]
    # Center-crop or letterbox into tw x th using nearest-grid sampling (pure NumPy)
    scale = min(tw / max(1, sw), th / max(1, sh))
    nw = max(1, int(round(sw * scale)))
    nh = max(1, int(round(sh * scale)))
    yi = np.linspace(0, sh - 1, nh).astype(int)
    xi = np.linspace(0, sw - 1, nw).astype(int)
    resized = im[np.ix_(yi, xi)]
    canvas = np.full((th, tw, 3), 18, dtype=np.uint8)
    y0 = (th - nh) // 2
    x0 = (tw - nw) // 2
    canvas[y0 : y0 + nh, x0 : x0 + nw] = resized
    return canvas


def _parse_aspect(aspect: str | None) -> tuple[int, int] | None:
    if not aspect:
        return None
    s = aspect.strip().lower()
    presets = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080), "4:5": (1080, 1350), "4:3": (1440, 1080)}
    if s in presets:
        return presets[s]
    sep = ":" if ":" in s else ("x" if "x" in s else None)
    if not sep:
        return None
    a_s, b_s = s.split(sep, 1)
    try:
        rw, rh = float(a_s), float(b_s)
    except ValueError:
        return None
    if rw <= 0 or rh <= 0:
        return None
    if rw >= rh:
        return 1920, max(2, int(round(1920 * rh / rw / 2)) * 2)
    return max(2, int(round(1920 * rw / rh / 2)) * 2), 1920


def _draw_crop_box(im: np.ndarray, focus: list[float] | tuple[float, float], target_wh: tuple[int, int]) -> np.ndarray:
    out = im.copy()
    th, tw = out.shape[:2]
    tgt_ratio = target_wh[0] / max(1.0, float(target_wh[1]))
    src_ratio = tw / max(1.0, float(th))
    fx = float(focus[0]) if len(focus) >= 2 else 0.5
    fy = float(focus[1]) if len(focus) >= 2 else 0.5
    if abs(src_ratio - tgt_ratio) / max(src_ratio, tgt_ratio) < 0.03:
        return out
    if src_ratio > tgt_ratio:
        bw = max(6, int(round(th * tgt_ratio)))
        bh = th
        x0 = max(0, min(tw - bw, int(round(fx * tw - bw / 2))))
        y0 = 0
    else:
        bw = tw
        bh = max(6, int(round(tw / tgt_ratio)))
        x0 = 0
        y0 = max(0, min(th - bh, int(round(fy * th - bh / 2))))
    x1 = min(tw, x0 + bw)
    y1 = min(th, y0 + bh)
    col = (64, 224, 255)  # crisp cyan target-aspect crop frame
    t = 2
    out[y0 : min(y1, y0 + t), x0:x1] = col
    out[max(y0, y1 - t) : y1, x0:x1] = col
    out[y0:y1, x0 : min(x1, x0 + t)] = col
    out[y0:y1, max(x0, x1 - t) : x1] = col
    return out


def make_scan_sheet(scan_result: dict, out_path, width: int = 240, cols: int = 5, max_items: int = 30,
                    aspect: str | None = None) -> str:
    """Render one labeled PNG contact sheet of the representative best frame per scanned segment."""
    from . import sheet

    segs = (scan_result.get("segments") or [])[:max_items]
    if not segs:
        raise media.MediaError("No scanned segments to render.")
    tgt_wh = _parse_aspect(aspect)
    imgs = []
    labels = []
    tw = None
    th = None
    for seg in segs:
        fr = 0 if seg.get("is_image") else int(seg.get("best_frame", 0))
        im = media.grab_frames(seg["src"], [fr], float(seg.get("fps") or 30.0), width=width)[0]
        if tw is None:
            th, tw = im.shape[:2]
        else:
            im = _fit_thumb(im, tw, th)
        if tgt_wh is not None:
            im = _draw_crop_box(im, seg.get("focus", [0.5, 0.5]), tgt_wh)
        imgs.append(im)
        e_tag = {"low": "L", "mid": "M", "high": "H"}.get(seg.get("motion_energy", "mid"), "M")
        labels.append(f"{seg['id']} f{fr} {e_tag}")
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    img = sheet.make_sheet(imgs, labels, cols=min(cols, len(imgs)))
    sheet.write_png(out, img)
    return str(out)


def match_shots(scan_result: dict, mus, fps: float = 30.0, pace: str = "medium", arc: bool = True,
                width: int | None = None, height: int | None = None, music_path: str | None = None,
                speech=None, lead_ms: float = 0.0, add_fx: bool = False, style=None,
                aspect: str | None = None, transitions: bool = False) -> dict:
    """Match scanned source segments against a beat-planned editorial arc into a ready shots.json."""
    from . import plan as plan_mod, style as style_mod

    segs = scan_result.get("segments") or []
    if not segs:
        raise media.MediaError("Scan result contains no usable segments.")

    style_obj = style_mod.load_style(style) if style is not None else None
    eff_add_fx = bool(add_fx or (style_obj and style_obj.get("recommended_fx") == "flash"))

    skel = plan_mod.suggest_plan(mus, fps=fps, pace=pace, arc=arc, speech=speech, lead_ms=lead_ms, style=style_obj)
    moments = skel.get("moments") or []

    g = mus.grid
    bar_len = (g.beat * g.meter) if g is not None else 2.0
    cut_points = []
    t_cur = 0.0
    for m in moments:
        mt = float(m["t"])
        if mt - t_cur >= 0.35:
            cut_points.append(m)
            t_cur = mt

    intervals: list[tuple[float, float, float, str]] = []
    if not cut_points:
        intervals = [(0.0, round(min(mus.duration, max(2.0, bar_len)), 4), 1.0, "main")]
    else:
        intervals.append((0.0, float(cut_points[0]["t"]), 1.0, "opening"))
        for i, cm in enumerate(cut_points):
            a_t = float(cm["t"])
            if i + 1 < len(cut_points):
                b_t = float(cut_points[i + 1]["t"])
            else:
                b_t = mus.duration
                for ed in getattr(mus, "endings", []):
                    if ed["t"] > a_t + 0.6:
                        b_t = min(mus.duration, ed["t"] + min(1.0, bar_len * 0.5))
                        break
                else:
                    b_t = min(mus.duration, a_t + max(1.5, bar_len))
            if b_t - a_t >= 0.25:
                intervals.append((a_t, round(b_t, 4), float(cm.get("weight", 1.0)), str(cm.get("name", f"shot {i + 1}"))))

    aspect_wh = _parse_aspect(aspect)
    first_seg = segs[0]
    if width and height:
        out_w, out_h = int(width), int(height)
    elif aspect_wh is not None:
        out_w, out_h = aspect_wh
    else:
        out_w = int(width or first_seg.get("width") or 1280)
        out_h = int(height or first_seg.get("height") or 720)
    out_ratio = out_w / max(1.0, float(out_h))

    sections = getattr(mus, "sections", [])
    breaks = getattr(mus, "breaks", [])
    used_counts = {s["id"]: 0 for s in segs}

    def _want_energy(a_t: float, b_t: float, weight: float) -> tuple[list[str], bool]:
        mid = 0.5 * (a_t + b_t)
        sec = next((s for s in sections if s["t"] <= mid < s["end"]), None)
        in_brk = any(b["t"] <= mid < b["end"] for b in breaks)
        calm_phrase = bool(in_brk or (sec and (sec.get("mode") == "phrase_flow" or sec.get("energy") in ("low", "silent"))))
        if weight >= 2 or (sec and sec.get("energy") == "peak"):
            return ["high", "mid", "low"], False
        if calm_phrase:
            return ["low", "mid", "high"], True
        return ["mid", "high", "low"], False

    def _rgb_dist(a: dict, b: dict) -> float:
        ra = a.get("avg_rgb") or [128, 128, 128]
        rb = b.get("avg_rgb") or [128, 128, 128]
        return float(((ra[0] - rb[0]) ** 2 + (ra[1] - rb[1]) ** 2 + (ra[2] - rb[2]) ** 2) ** 0.5)

    shots = []
    prev_chosen = None
    for idx, (a_t, b_t, weight, name) in enumerate(intervals):
        dur = max(0.1, b_t - a_t)
        pref, is_calm_phrase = _want_energy(a_t, b_t, weight)
        ranked = sorted(
            segs,
            key=lambda s: (
                1 if (prev_chosen is not None and len(segs) > 1 and s["src"] == prev_chosen["src"]) else 0,
                1 if (prev_chosen is not None and len(segs) > 1 and _rgb_dist(s, prev_chosen) < 22.0) else 0,
                used_counts[s["id"]],
                pref.index(s.get("motion_energy", "mid")) if s.get("motion_energy", "mid") in pref else 2,
                0 if (s["is_image"] or (s["duration"] or 0.0) >= dur * 0.85) else 1,
                -abs((s["duration"] or dur) - dur),
            ),
        )
        chosen = ranked[0]
        used_counts[chosen["id"]] += 1
        prev_chosen = chosen

        shot: dict = {"src": chosen["src"], "until": round(b_t, 4), "name": name, "weight": weight}
        src_ratio = (chosen.get("width") or out_w) / max(1.0, float(chosen.get("height") or out_h))
        if chosen.get("focus") and abs(src_ratio - out_ratio) / max(src_ratio, out_ratio) > 0.10:
            shot["focus"] = chosen["focus"]
        if chosen["is_image"] and transitions:
            shot["motion"] = "zoom_in"
        if not chosen["is_image"]:
            s_start = float(chosen["start_t"])
            s_end = float(chosen["end_t"])
            s_dur = max(0.1, s_end - s_start)
            aligned = False
            if g is not None and chosen.get("action_peaks"):
                internal_beats = [float(bt) for bt in g.beats if a_t + 0.12 < bt < b_t - 0.12]
                if internal_beats:
                    target_bt = internal_beats[0]
                    for pk in chosen["action_peaks"]:
                        pt = float(pk["t"])
                        cand_in = pt - (target_bt - a_t)
                        if s_start - 0.05 <= cand_in and cand_in + dur <= s_end + 0.05:
                            shot["align_source_t"] = round(pt, 4)
                            shot["align_video_t"] = round(target_bt, 4)
                            aligned = True
                            break
            if not aligned:
                shot["in"] = round(s_start, 4)
                if s_dur + 0.05 < dur:
                    ratio = s_dur / dur
                    if 0.75 <= ratio <= 1.35:
                        shot["speed"] = "fit"
                        shot["out"] = round(s_end, 4)
                    else:
                        shot["loop"] = True
        if transitions and idx > 0 and is_calm_phrase and weight < 2 and dur >= 0.6:
            shot["transition"] = "dissolve"
            shot["transition_ms"] = 200
        elif eff_add_fx and idx > 0 and weight >= 3:
            shot["fx"] = "flash"
        shots.append(shot)

    spec: dict = {
        "fps": fps,
        "width": out_w,
        "height": out_h,
        "fit": "cover",
        "shots": shots,
    }
    if music_path:
        spec["music"] = str(music_path)
    if abs(lead_ms) > 1e-6:
        spec["lead_ms"] = round(float(lead_ms), 2)
    return spec
