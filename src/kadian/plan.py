"""The plan: the moments an edit means to put on the music. Any tool can write it.

JSON, either a list or an object with "moments":

    {
      "fps": 30,
      "moments": [
        {"t": 4.284, "name": "cut to the street", "kind": "cut", "weight": 2},
        {"frame": 493, "name": "title lands", "kind": "hit"},
        {"t": 9.1, "name": "letter 3", "kind": "tick"}
      ]
    }

or CSV with a header row (t or frame, then name, kind, weight).

t      seconds on the video's clock (or `frame`, counted from 0, with fps from the file or the video)
kind   cut  - a hard cut: the picture must jump exactly on that frame
       hit  - something visible happens: a flash, an element lands, a flip; its biggest change
              should be on that frame
       tick - a small thing (a letter typing, a light blink): only checked against the music
weight 1 normal, 2 strong, 3 the biggest moments; strong moments should sit on strong hits.
       Default 1, or 0.5 for ticks.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from .i18n import tr

KINDS = ("cut", "hit", "tick")


class PlanError(ValueError):
    pass


def load(path, fps: float | None = None) -> list[dict]:
    p = Path(path)
    if not p.is_file():
        raise PlanError(tr(f"Plan file not found: {path}", f"找不到计划文件：{path}"))
    text = p.read_text(encoding="utf-8-sig")
    if p.suffix.lower() == ".csv":
        rows = list(csv.DictReader(text.splitlines()))
        file_fps = None
    else:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise PlanError(tr(f"{path} is not valid JSON: {e}", f"{path} 不是有效的 JSON：{e}")) from e
        if isinstance(data, dict):
            file_fps = data.get("fps")
            rows = data.get("moments", data.get("cuts", []))
        else:
            file_fps, rows = None, data
    return normalize(rows, fps=file_fps or fps)


def normalize(rows, fps: float | None = None) -> list[dict]:
    out = []
    for i, r in enumerate(rows):
        if isinstance(r, (int, float)):
            r = {"t": r}
        if not isinstance(r, dict):
            raise PlanError(tr(f"Moment {i + 1} is not an object or a number.", f"第 {i + 1} 个卡点既不是对象也不是数字。"))
        t = r.get("t", r.get("time"))
        frame = r.get("frame")
        if t in ("", None) and frame in ("", None):
            raise PlanError(tr(f"Moment {i + 1} has neither `t` nor `frame`.", f"第 {i + 1} 个卡点没有 `t`，也没有 `frame`。"))
        try:
            if t not in ("", None):
                t = float(t)
            else:
                if not fps:
                    raise PlanError(tr("Moments given as frames need an fps (in the plan, or --fps).", "按帧号写的卡点需要帧率（写在计划里，或用 --fps）。"))
                t = int(float(frame)) / float(fps)
        except (TypeError, ValueError) as e:
            raise PlanError(tr(f"Moment {i + 1}: bad time {r!r}.", f"第 {i + 1} 个卡点的时间不对：{r!r}")) from e
        if t < 0:
            raise PlanError(tr(f"Moment {i + 1} is before 0 s.", f"第 {i + 1} 个卡点在 0 秒之前。"))
        kind = str(r.get("kind") or "cut").strip().lower()
        if kind not in KINDS:
            raise PlanError(tr(f"Moment {i + 1}: kind must be one of {', '.join(KINDS)}, not {kind!r}.",
                               f"第 {i + 1} 个卡点：kind 只能是 {', '.join(KINDS)}，不是 {kind!r}。"))
        w = r.get("weight")
        weight = float(w) if w not in ("", None) else (0.5 if kind == "tick" else 1.0)
        out.append({"t": round(t, 6), "name": str(r.get("name") or f"#{i + 1}"), "kind": kind, "weight": weight})
    out.sort(key=lambda m: m["t"])
    return out
