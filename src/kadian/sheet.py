"""Contact sheets: the frames around a moment side by side, each labelled with its frame number,
so a model that can read images sees exactly which frame changes."""
from __future__ import annotations

from pathlib import Path
import struct
import zlib

import numpy as np

# 3x5 pixel font for the labels
_GLYPHS = {
    "0": "111101101101111", "1": "010110010010111", "2": "111001111100111", "3": "111001111001111",
    "4": "101101111001001", "5": "111100111001111", "6": "111100111101111", "7": "111001010010010",
    "8": "111101111101111", "9": "111101111001111", "f": "011100110100100", "+": "000010111010000",
    "-": "000000111000000", ".": "000000000000010", " ": "000000000000000", "s": "011100010001110",
    ":": "000010000010000", "/": "001001010100100",
    "A": "010101111101101", "B": "110101110101110", "C": "011100100100011", "D": "110101101101110",
    "E": "111100110100111", "F": "111100110100100", "G": "011100101101011", "H": "101101111101101",
    "I": "111010010010111", "J": "001001001101010", "K": "101101110101101", "L": "100100100100111",
    "M": "101111101101101", "N": "101111111101101", "O": "010101101101010", "P": "111101111100100",
    "Q": "010101101111011", "R": "110101110101101", "S": "011100010001110", "T": "111010010010010",
    "U": "101101101101111", "V": "101101101010010", "W": "101101101111101", "X": "101101010101101",
    "Y": "101101010010010", "Z": "111001010100111",
}


def _text(img, x, y, s, scale=3, color=(255, 255, 255)):
    h, w = img.shape[:2]
    for ch in s:
        g = _GLYPHS.get(ch, _GLYPHS[" "])
        for k, bit in enumerate(g):
            if bit == "1":
                r, c = divmod(k, 3)
                y0, y1 = y + r * scale, y + (r + 1) * scale
                x0, x1 = x + c * scale, x + (c + 1) * scale
                if y0 >= 0 and x0 >= 0 and y1 <= h and x1 <= w:
                    img[y0:y1, x0:x1] = color
        x += 4 * scale


def write_png(path, img: np.ndarray) -> None:
    h, w, _ = img.shape
    raw = b"".join(b"\x00" + img[r].astype(np.uint8).tobytes() for r in range(h))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


def make_sheet(images: list, labels: list[str], marked: int | None = None, cols: int = 6,
               secondary: int | None = None) -> np.ndarray:
    th, tw = images[0].shape[:2]
    pad, lab = 6, 24
    rows = (len(images) + cols - 1) // cols
    cols = min(cols, len(images))
    sheet = np.full((rows * (th + lab + pad) + pad, cols * (tw + pad) + pad, 3), 18, np.uint8)
    for n, (im, label) in enumerate(zip(images, labels)):
        r, c = divmod(n, cols)
        y, x = pad + r * (th + lab + pad), pad + c * (tw + pad)
        border = None
        text_col = (230, 230, 230)
        if n == marked:
            border = (255, 196, 64)   # gold = target / beat frame
            text_col = border
        elif n == secondary:
            border = (239, 83, 80)    # red = actual visual peak frame when off
            text_col = border
        if border is not None:
            sheet[y - 3 : y + th + lab + 3, x - 3 : x + tw + 3] = border
            sheet[y : y + th + lab, x : x + tw] = 18
        sheet[y : y + th, x : x + tw] = im
        _text(sheet, x + 4, y + th + 5, label, 3, text_col)
    return sheet


def make_diagnostic_sheets(video, report: dict, probs: list[dict], out_dir,
                           half_frames: int = 3, width: int = 220, max_sheets: int = 12) -> list[dict]:
    """Render compact contact strips for flagged problems so a multimodal AI can visually
    inspect bad cuts, early peaks, or flicker before handing the video to a user."""
    from . import media

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    fps = report["video"]["fps"]
    total = report["video"]["frames"]
    written = []
    seen_frames = set()
    for idx, p in enumerate(probs):
        if len(written) >= max_sheets:
            break
        if p["what"] in ("av_offset", "monotonous"):
            continue
        centre = int(p["frame"])
        if centre in seen_frames or centre < 0 or centre >= total:
            continue
        seen_frames.add(centre)
        peak = None
        if "moment" in p and isinstance(p["moment"].get("picture"), dict):
            pk = p["moment"]["picture"].get("peak_frame")
            if pk is not None and pk != centre:
                peak = int(pk)
        lo = max(0, min(centre, peak if peak is not None else centre) - half_frames)
        hi = min(total - 1, max(centre, peak if peak is not None else centre) + half_frames)
        # Keep strip compact (<= 12 frames)
        if hi - lo + 1 > 12:
            lo = max(0, centre - 5)
            hi = min(total - 1, centre + 6)
        frames = list(range(lo, hi + 1))
        imgs = media.grab_frames(video, frames, fps, width=width)
        labels = []
        for f in frames:
            tag = f"f{f}"
            if f == centre:
                tag += " B"
            elif peak is not None and f == peak:
                tag += " P"
            labels.append(tag)
        marked = frames.index(centre) if centre in frames else None
        secondary = frames.index(peak) if (peak is not None and peak in frames and peak != centre) else None
        img = make_sheet(imgs, labels, marked=marked, secondary=secondary, cols=min(6, len(frames)))
        fname = out / f"p{idx + 1:02d}_f{centre}_{p['what'].replace('+', '_')}.png"
        write_png(fname, img)
        written.append({
            "path": str(fname),
            "frame": centre,
            "peak_frame": peak,
            "what": p["what"],
            "t": p["t"],
        })
    return written
