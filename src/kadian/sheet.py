"""Contact sheets: the frames around a moment side by side, each labelled with its frame number,
so a model that can read images sees exactly which frame changes."""
from __future__ import annotations

import struct
import zlib

import numpy as np

# 3x5 pixel font for the labels
_GLYPHS = {
    "0": "111101101101111", "1": "010110010010111", "2": "111001111100111", "3": "111001111001111",
    "4": "101101111001001", "5": "111100111001111", "6": "111100111101111", "7": "111001010010010",
    "8": "111101111101111", "9": "111101111001111", "f": "011100110100100", "+": "000010111010000",
    "-": "000000111000000", ".": "000000000000010", " ": "000000000000000", "s": "011100010001110",
}


def _text(img, x, y, s, scale=3, color=(255, 255, 255)):
    for ch in s:
        g = _GLYPHS.get(ch, _GLYPHS[" "])
        for k, bit in enumerate(g):
            if bit == "1":
                r, c = divmod(k, 3)
                img[y + r * scale : y + (r + 1) * scale, x + c * scale : x + (c + 1) * scale] = color
        x += 4 * scale


def write_png(path, img: np.ndarray) -> None:
    h, w, _ = img.shape
    raw = b"".join(b"\x00" + img[r].astype(np.uint8).tobytes() for r in range(h))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


def make_sheet(images: list, labels: list[str], marked: int | None = None, cols: int = 6) -> np.ndarray:
    th, tw = images[0].shape[:2]
    pad, lab = 6, 24
    rows = (len(images) + cols - 1) // cols
    cols = min(cols, len(images))
    sheet = np.full((rows * (th + lab + pad) + pad, cols * (tw + pad) + pad, 3), 18, np.uint8)
    for n, (im, label) in enumerate(zip(images, labels)):
        r, c = divmod(n, cols)
        y, x = pad + r * (th + lab + pad), pad + c * (tw + pad)
        if n == marked:
            sheet[y - 3 : y + th + lab + 3, x - 3 : x + tw + 3] = (255, 196, 64)
            sheet[y : y + th + lab, x : x + tw] = 18
        sheet[y : y + th, x : x + tw] = im
        _text(sheet, x + 4, y + th + 5, label, 3, (255, 196, 64) if n == marked else (230, 230, 230))
    return sheet
