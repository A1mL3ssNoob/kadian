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

from . import speech as speech_mod
from .i18n import tr

KINDS = ("cut", "hit", "tick")


class PlanError(ValueError):
    pass


def load_meta(path, fps: float | None = None) -> tuple[list[dict], dict]:
    """Load plan moments plus optional metadata (such as lead_ms)."""
    p = Path(path)
    if not p.is_file():
        raise PlanError(tr(f"Plan file not found: {path}", f"找不到计划文件：{path}"))
    text = p.read_text(encoding="utf-8-sig")
    meta: dict = {}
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
            if data.get("lead_ms") is not None:
                try:
                    meta["lead_ms"] = float(data["lead_ms"])
                except (TypeError, ValueError):
                    pass
            rows = data.get("moments", data.get("cuts", []))
        else:
            file_fps, rows = None, data
    return normalize(rows, fps=file_fps or fps), meta


def load(path, fps: float | None = None) -> list[dict]:
    moments, _ = load_meta(path, fps=fps)
    return moments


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


# ---------------------------------------------------------------- generate / pre-render check / snap

OK_MS, LOOSE_MS = 35.0, 85.0
PERCEPTUAL_LATE_OK_MS, PERCEPTUAL_LATE_LOOSE_MS = 50.0, 100.0
PERCEPTUAL_EARLY_OK_MS, PERCEPTUAL_EARLY_LOOSE_MS = 25.0, 60.0
HEARD = 0.15


def _pos(mus, t: float) -> str | None:
    if mus.grid is None:
        return None
    bar, beat = mus.grid.position(t)
    return f"{bar}.{beat:.2f}".rstrip("0").rstrip(".")


def _verdict(off_ms: float | None, perceptual: bool = False) -> str:
    if off_ms is None:
        return "none"
    if not perceptual:
        a = abs(off_ms)
        return "ok" if a <= OK_MS else "loose" if a <= LOOSE_MS else "off"
    # ITU-R BT.1359 perceptual asymmetry: sound after picture (off_ms >= 0) is tolerated more
    # than sound before picture (off_ms < 0).
    if off_ms >= 0:
        return "ok" if off_ms <= PERCEPTUAL_LATE_OK_MS else "loose" if off_ms <= PERCEPTUAL_LATE_LOOSE_MS else "off"
    a = abs(off_ms)
    return "ok" if a <= PERCEPTUAL_EARLY_OK_MS else "loose" if a <= PERCEPTUAL_EARLY_LOOSE_MS else "off"


def _hit_label(a: dict) -> str:
    role = a.get("role") or a.get("band", "hit")
    if "bar" in a:
        bt = f"{a['beat']:.2f}".rstrip("0").rstrip(".")
        pos = f"bar {a['bar']}.{bt}"
    else:
        pos = f"{a['t']:.2f}s"
    why = a.get("why")
    if why == "drop":
        return f"drop ({pos})"
    if why == "section":
        return f"section ({pos})"
    if why == "start":
        return f"start ({pos})"
    if why == "strongest":
        return f"accent {role} ({pos})"
    return f"{role} ({pos})"


def suggest_plan(mus, fps: float | None = None, pace: str = "medium", clips: int | None = None,
                 t0: float = 0.0, t1: float | None = None, arc: bool = False,
                 speech=None, lead_ms: float = 0.0, style=None) -> dict:
    """Build a candidate plan skeleton from real measured hits (tier 1 anchors first,
    then tier 2 hits respecting musical spacing, optional editorial pacing arc / reference style,
    speech pauses, and optional perceptual pre-cut lead)."""
    from . import style as style_mod

    g = mus.grid
    end = mus.duration if t1 is None else min(t1, mus.duration)
    span = max(0.1, end - t0)
    beat = g.beat if g is not None else 0.5
    bar = beat * (g.meter if g is not None else 4)
    speech_obj = speech_mod.load(speech) if speech is not None else None
    style_obj = style_mod.load_style(style) if style is not None else None

    if clips is not None and clips >= 1:
        target_count = max(1, int(clips))
        min_gap = max(min(0.35, 0.5 * beat), min(bar, span / max(target_count, 1) * 0.6))
    elif style_obj is not None:
        base_shot_s = (
            float(style_obj["shot_beats_median"]) * beat
            if style_obj.get("shot_beats_median")
            else float(style_obj.get("median_shot_s", max(0.75, beat * 1.8)))
        )
        min_gap = max(max(0.28, beat * 0.48), min(bar * 2.0, base_shot_s))
        target_count = None
    else:
        pace_gaps = {"slow": max(1.5, bar * 0.9), "medium": max(0.75, beat * 1.8), "fast": max(0.35, beat * 0.85)}
        min_gap = pace_gaps.get(pace, pace_gaps["medium"])
        target_count = None

    sections = getattr(mus, "sections", [])
    buildups = getattr(mus, "buildups", [])
    endings = getattr(mus, "endings", [])
    last_ending_t = endings[-1]["t"] if endings else None

    def _local_min_gap(t: float) -> float:
        gap = min_gap
        if style_obj is not None:
            u = (t - t0) / max(0.1, span)
            ph = "intro" if u < 0.20 else ("build" if u < 0.50 else ("climax" if u < 0.85 else "outro"))
            dens_mult = max(0.35, float(style_obj.get("phase_density", {}).get(ph, 1.0)))
            gap = max(max(0.28, beat * 0.48), min(bar * 2.2, gap / dens_mult))
        if not arc:
            return gap
        bu = next((b for b in buildups if b["t"] <= t < b["end"]), None)
        if bu is not None:
            u = (t - bu["t"]) / max(1e-6, bu["end"] - bu["t"])
            return max(0.35, beat * (2.0 - 1.0 * u))
        sec = next((s for s in sections if s["t"] <= t < s["end"]), None)
        if sec is not None:
            if sec.get("mode") == "phrase_flow" or sec.get("energy") in ("low", "silent"):
                return max(bar * 1.5, gap * 2.0)
            if sec.get("energy") == "peak":
                return max(0.35, gap * 0.55)
        return gap

    cands = [a for a in mus.accents if t0 <= a["t"] <= end and a["strength"] >= HEARD]
    # 1. Start with tier-1 structural hits (drops & section starts first)
    t1_hits = [a for a in cands if a["tier"] == 1]
    t1_hits.sort(key=lambda a: (0 if a.get("why") == "drop" else 1 if a.get("why") == "section" else 2, -a["strength"]))

    chosen: list[dict] = []

    def _can_place(t: float, gap: float) -> bool:
        return all(abs(c["t"] - t) >= gap for c in chosen)

    def _can_place_arc(t: float) -> bool:
        lg = _local_min_gap(t)
        dyn = bool(arc or style_obj is not None)
        return all(abs(c["t"] - t) >= (max(lg, _local_min_gap(c["t"])) if dyn else lg) for c in chosen)

    # Always preserve major structural points if spaced reasonably
    struct_gap = min(min_gap, max(0.35, beat * 0.85))
    for a in t1_hits:
        if target_count is not None and len(chosen) >= target_count:
            break
        if _can_place(a["t"], struct_gap):
            chosen.append(a)

    # 2. Fill remaining gaps with strong tier-2 (then tier-3 if clips explicitly asks) hits,
    # preferring bar lines > beats > off-beats and higher strength.
    grid_bonus = {"bar": 0.35, "beat": 0.2, "8th": 0.05, "16th": 0.0, "off": -0.05}
    break_spans = [(b["t"], b["end"]) for b in getattr(mus, "breaks", [])]

    def _in_break(t: float) -> bool:
        return any(a + 0.05 < t < b - 0.05 for a, b in break_spans)

    def _score_cand(a: dict) -> float:
        t = a["t"]
        sc = a["strength"] + grid_bonus.get(a.get("grid", "off"), 0.0)
        if _in_break(t):
            sc -= 0.8 if arc else 0.25
        if arc and last_ending_t is not None and t > last_ending_t + 0.05:
            sc -= 0.7
        if speech_obj is not None:
            if speech_mod.inside_word(speech_obj, t) is not None:
                sc -= 0.85
            elif speech_mod.in_pause(speech_obj, t):
                sc += 0.35
        return sc

    pool = [a for a in cands if a["tier"] <= 2 and a not in chosen]
    pool.sort(key=lambda a: -_score_cand(a))

    for a in pool:
        if target_count is not None and len(chosen) >= target_count:
            break
        if speech_obj is not None and speech_mod.inside_word(speech_obj, a["t"]) is not None and target_count is None:
            continue
        if _can_place_arc(a["t"]):
            chosen.append(a)

    # If --clips asked for more cuts than min_gap allowed, relax gap slightly and include tier 3 if needed
    if target_count is not None and len(chosen) < target_count:
        extra = [a for a in cands if a not in chosen]
        extra.sort(key=lambda a: -_score_cand(a))
        for relax in (min_gap * 0.65, max(0.28, beat * 0.48)):
            for a in extra:
                if a in chosen:
                    continue
                if len(chosen) >= target_count:
                    break
                if _can_place(a["t"], relax):
                    chosen.append(a)

    chosen.sort(key=lambda a: a["t"])
    lead_s = float(lead_ms) / 1000.0
    moments = []
    for a in chosen:
        w = 3 if a.get("why") == "drop" else (2 if a["tier"] == 1 else 1)
        t_out = max(0.0, float(a["t"]) - lead_s)
        m = {
            "t": round(t_out, 4),
            "name": _hit_label(a),
            "kind": "cut",
            "weight": w,
            "tier": a["tier"],
            "band": a["band"],
        }
        if "role" in a:
            m["role"] = a["role"]
        if "bar" in a:
            m["position"] = _pos(mus, a["t"])
        if fps:
            m["frame"] = int(round(t_out * fps))
        moments.append(m)

    out = {"moments": moments}
    if fps:
        out["fps"] = fps
    if g is not None:
        out["bpm"] = round(g.bpm, 3)
    if mus.source:
        out["music"] = mus.source
    if abs(lead_ms) > 1e-6:
        out["lead_ms"] = round(float(lead_ms), 2)
    if style_obj is not None:
        out["style_applied"] = True
    return out


def check_plan(moments: list[dict], mus, fps: float | None = None, duration: float | None = None,
               perceptual: bool = False, speech=None, lead_ms: float = 0.0) -> dict:
    """Validate a plan against music BEFORE rendering a video (fast pre-render lint)."""
    g = mus.grid
    beat = g.beat if g is not None else 0.5
    max_t = duration if duration is not None else mus.duration
    speech_obj = speech_mod.load(speech) if speech is not None else None
    lead_s = float(lead_ms) / 1000.0
    checked = []
    problems = []

    for m in moments:
        t = m["t"]
        music_t = t + lead_s
        f = int(round(t * fps)) if fps else None
        out = dict(m)
        if f is not None:
            out["frame"] = f
        out["position"] = _pos(mus, music_t)
        if g is not None:
            out["grid"] = g.grid_label(music_t)

        if music_t > mus.duration + 0.05:
            out["music"] = {"verdict": "out_of_range", "off_ms": None, "light": False}
            checked.append(out)
            problems.append({
                "t": t, "frame": f, "what": "out_of_range", "moment": out,
                "text": tr(
                    f'"{m["name"]}" at {t:.3f}s is past the end of the music ({mus.duration:.2f}s).',
                    f'「{m["name"]}」在 {t:.3f} 秒，已经超出配乐总长（{mus.duration:.2f} 秒）。',
                ),
            })
            continue

        hit = mus.nearest(music_t, 3, within=0.5, min_strength=HEARD)
        light = False
        if m["weight"] >= 2:
            top = mus.nearest(music_t, 1, within=LOOSE_MS / 1000)
            if top is not None:
                hit = top
            elif hit is not None:
                light = True
        off = None if hit is None else round((hit["t"] - music_t) * 1000, 1)
        v = _verdict(off, perceptual=perceptual)
        mv = {"verdict": v, "off_ms": off, "light": light}
        if hit is not None:
            mv["hit"] = {k: hit[k] for k in ("t", "tier", "band", "strength", "role", "why") if k in hit}
            mv["hit"]["position"] = _pos(mus, hit["t"])
        out["music"] = mv

        if v != "ok" or light:
            if m["weight"] >= 2:
                sg_hit = mus.nearest(music_t, 1, within=0.4)
            else:
                sg_hit = mus.nearest(music_t, 2, within=0.4) or mus.nearest(music_t, 3, within=0.4, min_strength=HEARD)
            if sg_hit is not None:
                sg_t = round(max(0.0, float(sg_hit["t"]) - lead_s), 4)
                sg = {"t": sg_t, "position": _pos(mus, sg_hit["t"]), "tier": sg_hit["tier"], "band": sg_hit["band"],
                      "delta_ms": round((sg_hit["t"] - music_t) * 1000, 1)}
                if fps:
                    sg["frame"] = int(round(sg_t * fps))
                    sg["delta_frames"] = sg["frame"] - f
                out["suggest"] = sg

        checked.append(out)

        if m["kind"] != "tick" and m["weight"] >= 1 and v in ("off", "none", "loose"):
            sg = out.get("suggest")
            fix = ""
            if sg:
                fr = tr(f", frame {sg['frame']}", f"，第 {sg['frame']} 帧") if fps else ""
                fix = tr(f" Move to {sg['t']:.3f}s ({sg['position']}{fr}, tier {sg['tier']} {sg['band']}).",
                         f" 改到 {sg['t']:.3f} 秒（{sg['position']}{fr}，第 {sg['tier']} 层 {sg['band']}）。")
            if off is None:
                txt = tr(f'"{m["name"]}": no hit in the music within 0.5s.{fix}',
                         f'「{m["name"]}」：前后 0.5 秒音乐里没有起音。{fix}')
            else:
                rel = tr("after", "之后") if off > 0 else tr("before", "之前")
                txt = tr(f'"{m["name"]}": nearest hit is {abs(off):.0f} ms {rel} ({mv["hit"]["band"]}, {mv["hit"]["position"]}).{fix}',
                         f'「{m["name"]}」：最近的起音在{rel} {abs(off):.0f} 毫秒（{mv["hit"]["band"]}，{mv["hit"]["position"]}）。{fix}')
            problems.append({"t": t, "frame": f, "what": "music", "moment": out, "text": txt})
        elif light:
            sg = out.get("suggest")
            fix = ""
            if sg:
                fr = tr(f", frame {sg['frame']}", f"，第 {sg['frame']} 帧") if fps else ""
                fix = tr(f" Move to structural hit {sg['t']:.3f}s ({sg['position']}{fr}).",
                         f" 改到附近结构重拍 {sg['t']:.3f} 秒（{sg['position']}{fr}）。")
            txt = tr(f'"{m["name"]}" is weight {m["weight"]:g} on an ordinary hit.{fix}',
                     f'「{m["name"]}」权重 {m["weight"]:g}，却落在普通起音上。{fix}')
            problems.append({"t": t, "frame": f, "what": "light", "moment": out, "text": txt})

        if speech_obj is not None and m["kind"] == "cut" and t > 0.05:
            w = speech_mod.inside_word(speech_obj, t)
            if w is not None:
                pause_hits = [
                    a for a in mus.accents
                    if a["tier"] <= 2 and abs(a["t"] - music_t) <= 0.6 and speech_mod.in_pause(speech_obj, a["t"] - lead_s)
                ]
                fix_s = ""
                if pause_hits:
                    best_p = min(pause_hits, key=lambda a: abs(a["t"] - music_t))
                    pt = round(max(0.0, float(best_p["t"]) - lead_s), 4)
                    fix_s = tr(f" Move to speech pause beat at {pt:.3f}s.", f" 建议移到语音停顿拍点 {pt:.3f} 秒。")
                txt = tr(
                    f'"{m["name"]}" cuts inside spoken word "{w["word"]}" ({w["start"]:.2f}-{w["end"]:.2f}s).{fix_s}',
                    f'「{m["name"]}」切在了口播词「{w["word"]}」（{w["start"]:.2f}-{w["end"]:.2f} 秒）中间。{fix_s}',
                )
                problems.append({"t": t, "frame": f, "what": "speech_cut", "moment": out, "word": w, "text": txt})

    # Crowded cuts/hits (too short to read, flicker risk)
    min_dwell = min(0.25, 0.45 * beat)
    visible = [m for m in checked if m["kind"] in ("cut", "hit")]
    for a, b in zip(visible, visible[1:]):
        dt = b["t"] - a["t"]
        if 0 < dt < min_dwell:
            txt = tr(
                f'"{a["name"]}" -> "{b["name"]}": only {dt * 1000:.0f} ms apart (< {min_dwell * 1000:.0f} ms); too brief to read unless marked kind="tick".',
                f'「{a["name"]}」到「{b["name"]}」只隔 {dt * 1000:.0f} 毫秒（小于 {min_dwell * 1000:.0f} 毫秒）；太短看不清，如果不是小点缀（kind="tick"）请拉宽间隔。',
            )
            problems.append({"t": b["t"], "frame": b.get("frame"), "what": "crowded", "moment": b, "text": txt})

    # Missed structural tier-1 hits inside the planned span
    span_end = max([m["t"] for m in moments], default=0.0) + lead_s
    check_end = min(max_t, span_end + beat * 2) if moments else max_t
    missed = []
    for a in mus.accents:
        if a["tier"] != 1 or a["t"] > check_end:
            continue
        if a.get("why") == "start" and a["t"] < 0.5:
            continue
        if not any(abs((m["t"] + lead_s) - a["t"]) <= LOOSE_MS / 1000 for m in moments if m["kind"] != "tick"):
            vt = max(0.0, a["t"] - lead_s)
            f = int(round(vt * fps)) if fps else None
            pos = _pos(mus, a["t"])
            item = {"t": round(vt, 4), "frame": f, "why": a.get("why", ""), "band": a["band"], "position": pos}
            missed.append(item)
            txt = tr(
                f'missed structural hit ({a.get("why") or "tier 1"}, bar {pos}): nothing planned here.',
                f'漏掉结构重拍（{a.get("why") or "第 1 层"}，第 {pos} 拍）：这里没有安排卡点。',
            )
            problems.append({"t": vt, "frame": f, "what": "missed", "accent": item, "text": txt})

    problems.sort(key=lambda p: p["t"])
    timed = [m for m in checked if m["kind"] != "tick" and m["weight"] >= 1]
    summary = {
        "moments": len(checked),
        "timed": len(timed),
        "music_ok": sum(1 for m in timed if m["music"]["verdict"] == "ok"),
        "music_loose": sum(1 for m in timed if m["music"]["verdict"] == "loose"),
        "music_off": sum(1 for m in timed if m["music"]["verdict"] in ("off", "none", "out_of_range")),
        "heavy_on_light": sum(1 for m in checked if m["music"].get("light")),
        "missed_tier1": len(missed),
        "crowded": sum(1 for p in problems if p["what"] == "crowded"),
        "speech_cuts": sum(1 for p in problems if p["what"] == "speech_cut"),
        "problems": len(problems),
    }
    return {
        "music": {"source": mus.source, "duration": round(mus.duration, 3), "bpm": round(g.bpm, 3) if g else None},
        "fps": fps,
        "perceptual": bool(perceptual),
        "lead_ms": round(float(lead_ms), 2),
        "moments": checked,
        "missed": missed,
        "problems": [{"t": p["t"], "frame": p["frame"], "what": p["what"], "text": p["text"]} for p in problems],
        "summary": summary,
    }


def snap_plan(moments: list[dict], mus, fps: float | None = None, within: float = 0.4,
              lead_ms: float = 0.0, speech=None) -> tuple[dict, list[dict]]:
    """Snap off-beat or loose moments onto the nearest real hit in `mus`."""
    speech_obj = speech_mod.load(speech) if speech is not None else None
    lead_s = float(lead_ms) / 1000.0
    snapped = []
    changes = []
    for m in moments:
        t = m["t"]
        music_t = t + lead_s
        new_t = t
        if m["kind"] != "tick" and m["weight"] >= 1:
            if m["weight"] >= 2:
                hit = mus.nearest(music_t, 1, within=within) or mus.nearest(music_t, 2, within=within)
            else:
                cur = mus.nearest(music_t, 3, within=OK_MS / 1000, min_strength=HEARD)
                hit = cur if cur is not None else (mus.nearest(music_t, 2, within=within) or mus.nearest(music_t, 3, within=within, min_strength=HEARD))
            if speech_obj is not None and m["kind"] == "cut" and speech_mod.inside_word(speech_obj, t) is not None:
                cands = [
                    a for a in mus.accents
                    if a["tier"] <= 2 and abs(a["t"] - music_t) <= max(within, 0.6)
                    and speech_mod.in_pause(speech_obj, a["t"] - lead_s)
                ]
                if cands:
                    hit = min(cands, key=lambda a: abs(a["t"] - music_t))
            if hit is not None:
                cand_t = max(0.0, float(hit["t"]) - lead_s)
                if abs(cand_t - t) > 0.001:
                    new_t = round(cand_t, 4)
                    changes.append({"name": m["name"], "from_t": t, "to_t": new_t, "delta_ms": round((new_t - t) * 1000, 1)})
        item = {"t": new_t, "name": m["name"], "kind": m["kind"], "weight": m["weight"]}
        if fps:
            item["frame"] = int(round(new_t * fps))
        snapped.append(item)
    snapped.sort(key=lambda x: x["t"])
    out = {"moments": snapped}
    if fps:
        out["fps"] = fps
    if mus.grid is not None:
        out["bpm"] = round(mus.grid.bpm, 3)
    if abs(lead_ms) > 1e-6:
        out["lead_ms"] = round(float(lead_ms), 2)
    return out, changes


def format_plan_check(report: dict) -> str:
    s = report["summary"]
    mu = report["music"]
    lines = []
    bpm_txt = f"{mu['bpm']:.3f} BPM, " if mu.get("bpm") else ""
    lines.append(tr(
        f"plan check against {mu['source']} ({bpm_txt}{mu['duration']:.2f}s): {s['moments']} moments",
        f"渲染前计划检查（对照 {mu['source']}，{bpm_txt}{mu['duration']:.2f} 秒）：共 {s['moments']} 个卡点",
    ))
    ok_thr = f"-{PERCEPTUAL_EARLY_OK_MS:.0f}/+{PERCEPTUAL_LATE_OK_MS:.0f}" if report.get("perceptual") else f"{OK_MS:.0f}"
    sp_txt = tr(f"; speech cuts: {s['speech_cuts']}", f"；劈句：{s['speech_cuts']}") if s.get("speech_cuts") else ""
    lines.append(tr(
        f"  music: {s['music_ok']} of {s['timed']} on a hit (<= {ok_thr} ms), {s['music_loose']} close, {s['music_off']} off; missed tier-1: {s['missed_tier1']}; crowded: {s['crowded']}{sp_txt}",
        f"  音乐：{s['timed']} 个里 {s['music_ok']} 个在起音上（{ok_thr} 毫秒内），{s['music_loose']} 个差一点，{s['music_off']} 个没卡上；漏掉结构重拍：{s['missed_tier1']}；过密：{s['crowded']}{sp_txt}",
    ))
    probs = report["problems"]
    lines.append("")
    if not probs:
        lines.append(tr("Plan is clean. Ready to render.", "计划没有问题，可以渲染。"))
    else:
        lines.append(tr(f"{len(probs)} to fix before rendering:", f"渲染前建议先改 {len(probs)} 处："))
        for p in probs:
            fr = f"f{p['frame']:<5d} " if p["frame"] is not None else ""
            lines.append(f"  {p['t']:7.3f}s  {fr}{p['text']}")
    return "\n".join(lines)
