"""Reading and writing media through FFmpeg. Nothing else in kadian touches files directly.

Time zero is the container's zero: audio is padded or trimmed so its first sample is at 0 s,
and frame i of a video is the frame shown at i / fps seconds. That way a moment measured in
the audio and a frame number measured in the picture refer to the same clock.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import wave
from fractions import Fraction
from pathlib import Path

import numpy as np

from .i18n import tr


class MediaError(RuntimeError):
    pass


def _tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise MediaError(tr(
            f"{name} was not found. Install FFmpeg (https://ffmpeg.org/download.html) and make sure `{name}` is on PATH.",
            f"找不到 {name}。请安装 FFmpeg（https://ffmpeg.org/download.html），并确认 `{name}` 在 PATH 里。",
        ))
    return path


def _run(cmd: list[str]) -> bytes:
    # stdin is closed: without -nostdin, ffmpeg waits on the keyboard and hangs in CI.
    if Path(cmd[0]).name.lower().startswith("ffmpeg"):
        cmd = [cmd[0], "-nostdin", *cmd[1:]]
    p = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL)
    if p.returncode != 0:
        msg = p.stderr.decode("utf-8", "replace").strip().splitlines()
        raise MediaError(" ".join(msg[-3:]) or f"{cmd[0]} failed")
    return p.stdout


def aac_args(bitrate: str = "192k") -> list[str]:
    """FFmpeg arguments for AAC audio, always encoded as stereo.

    FFmpeg 9.1's native AAC encoder can loop forever on some mono input at 192k.
    Stereo at the same bitrate never does, and stereo is what video players expect anyway.
    """
    return ["-c:a", "aac", "-ac", "2", "-b:a", bitrate]


_FILTERS: set[str] | None = None


def has_filter(name: str) -> bool:
    """Whether this FFmpeg build has a filter. Homebrew's ffmpeg, for one, ships without libass (`ass`)."""
    global _FILTERS
    if _FILTERS is None:
        out = _run([_tool("ffmpeg"), "-hide_banner", "-filters"]).decode("utf-8", "replace")
        _FILTERS = {
            parts[1] for parts in (line.split() for line in out.splitlines())
            if len(parts) >= 3 and "->" in parts[2]
        }
    return name in _FILTERS


class _StderrLog:
    """A normal file for a child's stderr.

    A pipe deadlocks on Windows once a few KB are written. TemporaryFile is not
    a fix there either: it uses O_TEMPORARY, and ffmpeg stalls on that handle.
    """

    def __init__(self):
        self._f = tempfile.NamedTemporaryFile(prefix="kadian-err-", delete=False, buffering=0)
        self.name = self._f.name

    def fileno(self):
        return self._f.fileno()

    def seek(self, offset, whence=0):
        return self._f.seek(offset, whence)

    def read(self):
        return self._f.read()

    def close(self):
        name = self.name
        self._f.close()
        Path(name).unlink(missing_ok=True)


def stderr_file():
    return _StderrLog()


def stderr_text(handle) -> str:
    handle.seek(0)
    return handle.read().decode("utf-8", "replace").strip()


def _ffmpeg_to_file(cmd: list[str], dest) -> None:
    """Run ffmpeg, writing its raw output to dest.

    The common Windows build sets --disable-w32threads and deadlocks when a long
    raw stream is a pipe. A file does not.
    """
    err_file = stderr_file()
    try:
        # -y: dest is created first so it can be replaced. Without it, ffmpeg
        # refuses the existing file and still exits 0.
        proc = subprocess.run([cmd[0], "-nostdin", "-y", *cmd[1:], str(dest)], stderr=err_file, stdin=subprocess.DEVNULL)
        err = stderr_text(err_file)
    finally:
        err_file.close()
    if proc.returncode != 0 or err.startswith("File "):
        raise MediaError(err or "ffmpeg failed")


def _ffmpeg_raw(cmd: list[str]) -> bytes:
    tmp = tempfile.NamedTemporaryFile(prefix="kadian-", delete=False)
    tmp.close()
    try:
        _ffmpeg_to_file(cmd, tmp.name)
        return Path(tmp.name).read_bytes()
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def _check_file(path) -> str:
    p = Path(path)
    if not p.is_file():
        raise MediaError(tr(f"File not found: {path}", f"找不到文件：{path}"))
    return str(p)


def probe(path) -> dict:
    """Duration, the first video stream (fps, size) and the first audio stream, if any."""
    path = _check_file(path)
    raw = _run([_tool("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", path])
    info = json.loads(raw.decode("utf-8", "replace"))
    out: dict = {"path": path, "duration": None, "video": None, "audio": None}
    try:
        out["duration"] = float(info.get("format", {}).get("duration"))
    except (TypeError, ValueError):
        pass
    for s in info.get("streams", []):
        kind = s.get("codec_type")
        if kind == "video" and out["video"] is None and s.get("disposition", {}).get("attached_pic", 0) != 1:
            r = _frac(s.get("r_frame_rate")) or _frac(s.get("avg_frame_rate"))
            avg = _frac(s.get("avg_frame_rate"))
            w, h = int(s.get("width", 0)), int(s.get("height", 0))
            rot = 0
            for sd in s.get("side_data_list", []) or []:
                if "rotation" in sd:
                    rot = int(float(sd["rotation"]))
            if "rotate" in s.get("tags", {}):
                rot = int(float(s["tags"]["rotate"]))
            if abs(rot) % 180 == 90:
                w, h = h, w
            out["video"] = {
                "fps": float(r) if r else None,
                "fps_text": f"{r.numerator}/{r.denominator}" if r else None,
                "variable": bool(r and avg and abs(float(r) - float(avg)) > 0.01 * float(r)),
                "width": w,
                "height": h,
                "start": float(s.get("start_time", 0) or 0),
            }
        elif kind == "audio" and out["audio"] is None:
            out["audio"] = {"sr": int(s.get("sample_rate", 0) or 0), "channels": int(s.get("channels", 0) or 0), "start": float(s.get("start_time", 0) or 0)}
    return out


def _frac(text) -> Fraction | None:
    try:
        f = Fraction(str(text))
    except (ValueError, ZeroDivisionError):
        return None
    return f if f > 0 else None


def load_audio(path, sr: int = 22050, channels: int = 1) -> np.ndarray:
    """Decode the first audio stream as float64 in [-1, 1]; shape (n,) for mono, (n, ch) otherwise."""
    path = _check_file(path)
    info = probe(path)
    if info["audio"] is None:
        raise MediaError(tr(f"{path} has no audio stream.", f"{path} 里没有声音。"))
    raw = _ffmpeg_raw([_tool("ffmpeg"), "-v", "error", "-i", path, "-map", "0:a:0", "-af", "aresample=async=1:first_pts=0",
                       "-ac", str(channels), "-ar", str(sr), "-f", "f32le"])
    x = np.frombuffer(raw, dtype=np.float32).astype(np.float64)
    if channels > 1:
        x = x[: len(x) // channels * channels].reshape(-1, channels)
    return x


def write_wav(path, x: np.ndarray, sr: int, bits: int = 16) -> None:
    """Write mono (n,) or multichannel (n, ch) float audio as PCM WAV."""
    x = np.asarray(x, dtype=np.float64)
    if x.ndim == 1:
        x = x[:, None]
    x = np.clip(x, -1.0, 1.0)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(x.shape[1])
        w.setframerate(sr)
        if bits == 24:
            w.setsampwidth(3)
            i32 = np.round(x * (2**23 - 1)).astype("<i4")
            w.writeframes(i32.view(np.uint8).reshape(-1, 4)[:, :3].tobytes())
        else:
            w.setsampwidth(2)
            w.writeframes(np.round(x * 32767).astype("<i2").tobytes())


def video_features(path, width: int = 96, fps: float | None = None, blocks: tuple[int, int] = (6, 8)) -> dict:
    """Stream the picture once, small RGB, and measure for every frame:
    - diff: mean absolute RGB change from the previous frame (0-255 scale, catches color flashes
      as well as luminance jumps, and matches grayscale diff on monochrome frames);
    - local: the largest mean change inside any one block of a rows x cols grid, so a small
      element that pops in still shows;
    - luma: mean brightness;
    - hist_diff: normalized L1 RGB histogram change (0-100), stays low during smooth camera pans
      and spikes sharply on real scene cuts.
    Frame i is the frame on screen at i / fps seconds.
    """
    path = _check_file(path)
    info = probe(path)
    v = info["video"]
    if v is None:
        raise MediaError(tr(f"{path} has no video stream.", f"{path} 里没有画面。"))
    rate = fps or v["fps"]
    if not rate:
        raise MediaError(tr("Could not read the frame rate; pass --fps.", "读不出帧率，请用 --fps 指定。"))
    rate_text = str(fps) if fps else v["fps_text"]
    aspect = v["height"] / v["width"] if v["width"] else 9 / 16
    rows, cols = blocks
    w = max(cols * 2, int(round(width / cols)) * cols)
    h = max(rows * 2, int(round(w * aspect / rows)) * rows)
    cmd = [_tool("ffmpeg"), "-v", "error", "-i", path, "-map", "0:v:0",
           "-vf", f"fps=fps={rate_text}:start_time=0,scale={w}:{h}:flags=area,format=rgb24", "-f", "rawvideo"]
    tmp = tempfile.NamedTemporaryFile(prefix="kadian-", suffix=".raw", delete=False)
    tmp.close()
    try:
        _ffmpeg_to_file(cmd, tmp.name)
        size = w * h * 3
        diff, local, luma, hist_diff, rgb_mean, focus_xy = [], [], [], [], [], []
        prev = None
        prev_h = None
        n_pix = float(w * h)
        xs = np.linspace(0.5 / w, 1.0 - 0.5 / w, w, dtype=np.float32)[None, :]
        ys = np.linspace(0.5 / h, 1.0 - 0.5 / h, h, dtype=np.float32)[:, None]
        with open(tmp.name, "rb") as raw:
            while True:
                buf = raw.read(size * 64)
                if not buf:
                    break
                if len(buf) % size:
                    buf = buf[: len(buf) // size * size]
                frames = np.frombuffer(buf, np.uint8).reshape(-1, h, w, 3)
                for f_u8 in frames:
                    f = f_u8.astype(np.float32)
                    rgb_mean.append(f.mean(axis=(0, 1)).tolist())
                    gray = 0.299 * f[:, :, 0] + 0.587 * f[:, :, 1] + 0.114 * f[:, :, 2]
                    luma.append(float(gray.mean()))
                    # 16-bin per-channel RGB histogram (48 bins total)
                    q = (f_u8 >> 4).reshape(-1, 3)
                    cur_h = np.concatenate([np.bincount(q[:, c], minlength=16) for c in range(3)]).astype(np.float32) / (3.0 * n_pix)
                    gx = np.abs(np.diff(gray, axis=1, prepend=gray[:, :1]))
                    gy = np.abs(np.diff(gray, axis=0, prepend=gray[:1, :]))
                    grad = gx + gy
                    if prev is None:
                        diff.append(0.0)
                        local.append(0.0)
                        hist_diff.append(0.0)
                        sal = grad
                    else:
                        d = np.abs(f - prev).mean(axis=2)
                        diff.append(float(d.mean()))
                        local.append(float(d.reshape(rows, h // rows, cols, w // cols).mean(axis=(1, 3)).max()))
                        hist_diff.append(float(np.abs(cur_h - prev_h).sum() * 50.0))  # 0..100
                        sal = (0.65 * d + 0.35 * grad) if float(d.mean()) > 0.8 else grad
                    if h > 2 and w > 2:
                        sal[0, :] = 0.0
                        sal[-1, :] = 0.0
                        sal[:, 0] = 0.0
                        sal[:, -1] = 0.0
                    w_map = sal * sal
                    tot = float(w_map.sum())
                    if tot > 1e-3:
                        cx = float((w_map * xs).sum() / tot)
                        cy = float((w_map * ys).sum() / tot)
                    else:
                        cx, cy = 0.5, 0.5
                    focus_xy.append((cx, cy))
                    prev = f
                    prev_h = cur_h
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return {"fps": float(rate), "n": len(diff), "duration": len(diff) / float(rate), "width": v["width"], "height": v["height"],
            "variable_rate": v["variable"], "diff": np.array(diff), "local": np.array(local), "luma": np.array(luma),
            "hist_diff": np.array(hist_diff), "rgb_mean": np.array(rgb_mean, dtype=np.float32),
            "focus_xy": np.array(focus_xy, dtype=np.float32)}


def grab_frames(path, frames: list[int], fps: float, width: int = 240) -> list[np.ndarray]:
    """RGB images (h, w, 3) uint8 of the given frame numbers, in order."""
    path = _check_file(path)
    info = probe(path)
    v = info["video"]
    if v is None:
        raise MediaError(tr(f"{path} has no video stream.", f"{path} 里没有画面。"))
    aspect = v["height"] / v["width"] if v["width"] else 9 / 16
    w = width // 2 * 2
    h = max(2, int(round(w * aspect / 2)) * 2)
    lo, hi = max(0, min(frames)), max(frames)
    # Seek to a second before and keep the file's own timestamps (-copyts); the fps filter then
    # stamps every frame with its number on the i / fps clock, and select keeps lo..hi.
    seek = max(0.0, lo / fps - 1.0)
    cmd = [_tool("ffmpeg"), "-v", "error", "-ss", f"{seek:.6f}", "-copyts", "-i", path, "-map", "0:v:0",
           "-vf", f"fps=fps={fps},select='between(pts,{lo},{hi})',scale={w}:{h}:flags=lanczos,format=rgb24",
           "-fps_mode", "passthrough", "-f", "rawvideo"]
    raw = _ffmpeg_raw(cmd)
    imgs = np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)
    if not len(imgs):
        raise MediaError(tr("No frames in that range.", "这个范围里没有画面。"))
    return [imgs[min(len(imgs) - 1, max(0, f - lo))] for f in frames]


def make_proxy(src, dst, height: int = 720) -> None:
    """A small H.264 copy for the browser, with a keyframe every 12 frames so stepping is exact."""
    src = _check_file(src)
    _run([_tool("ffmpeg"), "-y", "-v", "error", "-i", src, "-map", "0:v:0", "-an",
          "-vf", f"scale=-2:'min({height},ih)':flags=lanczos", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
          "-g", "12", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(dst)])
