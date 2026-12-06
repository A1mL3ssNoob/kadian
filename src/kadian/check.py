"""Does a rendered video land on its music? Compares three things on one clock:
the plan (what the edit meant to do), the picture (what each frame actually does) and the
music (where the hits really are).
"""
from __future__ import annotations

import numpy as np

from . import media, music as music_mod, onsets as onsets_mod, plan as plan_mod, speech as speech_mod, visual
from .i18n import tr

OK_MS, LOOSE_MS = 35.0, 85.0  # within ~1 frame at 30 fps (2 at 60) is on; within ~2.5 frames is close
PERCEPTUAL_LATE_OK_MS, PERCEPTUAL_LATE_LOOSE_MS = 50.0, 100.0
PERCEPTUAL_EARLY_OK_MS, PERCEPTUAL_EARLY_LOOSE_MS = 25.0, 60.0
AV_OFFSET_ERR_MS = 35.0  # audio inside the video shifted by this much or more is a real sync error
STRONG_EVENT = 0.45  # picture change that reads as a beat by itself
HEARD = 0.15  # weaker attacks (reverb tails, faint hats) do not count as a hit to cut on
SEEN = 0.15  # anything weaker is hard to see


def verdict(off_ms: float | None, perceptual: bool = False) -> str:
    if off_ms is None:
        return "none"
    if not perceptual:
        a = abs(off_ms)
        return "ok" if a <= OK_MS else "loose" if a <= LOOSE_MS else "off"
    if off_ms >= 0:
        return "ok" if off_ms <= PERCEPTUAL_LATE_OK_MS else "loose" if off_ms <= PERCEPTUAL_LATE_LOOSE_MS else "off"
    a = abs(off_ms)
    return "ok" if a <= PERCEPTUAL_EARLY_OK_MS else "loose" if a <= PERCEPTUAL_EARLY_LOOSE_MS else "off"


def estimate_offset(x: np.ndarray, y: np.ndarray, sr: int) -> float | None:
    """How much later the music sits in y (the video's audio) than in x (the music file), seconds."""
    ox, oy = onsets_mod.detect(x, sr), onsets_mod.detect(y, sr)
    if len(ox.times) < 4 or len(oy.times) < 4:
        return None
    a, b = ox.env, oy.env
    n = min(len(a), len(b))
    a, b = a[:n] - a[:n].mean(), b[:n] - b[:n].mean()
    max_lag = int(1.0 * ox.fps)
    f = np.fft.rfft(a, 2 * n)
    g = np.fft.rfft(b, 2 * n)
    cc = np.fft.irfft(np.conj(f) * g)
    lags = np.r_[np.arange(0, max_lag + 1), np.arange(-max_lag, 0)]
    vals = np.r_[cc[: max_lag + 1], cc[-max_lag:]]
    coarse = lags[int(np.argmax(vals))] / ox.fps
    # refine on matched attacks
    d = []
    for t in ox.times[ox.strength >= 0.3]:
        j = int(np.argmin(np.abs(oy.times - (t + coarse))))
        if abs(oy.times[j] - (t + coarse)) < 0.02:
            d.append(oy.times[j] - t)
    return float(np.median(d)) if len(d) >= 3 else float(coarse)


def run(video, plan=None, music=None, music_offset: float = 0.0, fps: float | None = None, bpm: float | None = None,
        meter: int = 4, bar_line: float | None = None, plan_fps: float | None = None, stems=None,
        perceptual: bool = False, speech=None, lead_ms: float | None = None) -> dict:
    info = media.probe(video)
    if info["video"] is None:
        raise media.MediaError(tr(f"{video} has no video stream.", f"{video} 里没有画面。"))
    pic = visual.analyze(video, fps=fps)
    sr = music_mod.SR
    av_offset = None
    if music:
        x = music_mod.load(music, sr, music_offset)
        source = str(music)
        if info["audio"] is not None:
            y = media.load_audio(video, sr)
            off = estimate_offset(x, y, sr)
            av_offset = None if off is None else round(off * 1000, 1)
    else:
        if info["audio"] is None:
            raise media.MediaError(tr("The video has no sound; pass the music with --music.", "这个视频没有声音，请用 --music 给出配乐。"))
        x = media.load_audio(video, sr)
        source = "video"
    mus = music_mod.analyze(x, sr, bpm=bpm, meter=meter, bar_line=bar_line, source=source)
    if stems:
        music_mod.attach_stems(mus, stems, offset=music_offset if music else 0.0)
    plan_meta: dict = {}
    if isinstance(plan, (str, bytes)) or hasattr(plan, "__fspath__"):
        moments, plan_meta = plan_mod.load_meta(plan, fps=plan_fps or pic.fps)
    else:
        moments = plan_mod.normalize(plan or [], fps=plan_fps or pic.fps)
    eff_lead_ms = float(plan_meta.get("lead_ms", 0.0)) if lead_ms is None else float(lead_ms)
    speech_obj = speech_mod.load(speech) if speech is not None else None

    report = {
        "video": {"path": str(video), "fps": pic.fps, "frames": pic.n, "duration": round(pic.duration, 4),
                  "width": pic.width, "height": pic.height, "variable_rate": pic.variable_rate},
        "music": music_summary(mus),
        "audio_offset_ms": av_offset,
        "perceptual": bool(perceptual),
        "lead_ms": round(eff_lead_ms, 2),
        "moments": [check_moment(m, pic, mus, perceptual=perceptual, lead_ms=eff_lead_ms) for m in moments],
    }
    report["unplanned"] = unplanned(pic, mus, moments, perceptual=perceptual, lead_ms=eff_lead_ms)
    report["missed"] = missed(pic, mus, lead_ms=eff_lead_ms)
    report["quality"] = quality_issues(report, pic, mus, speech_obj=speech_obj, lead_ms=eff_lead_ms)
    report["summary"] = summarize(report)
    return report, pic, mus


def music_summary(mus) -> dict:
    g = mus.grid
    d = {"source": mus.source, "duration": round(mus.duration, 3)}
    if g is not None:
        d.update({"bpm": round(g.bpm, 3), "steady": g.steady, "meter": g.meter, "beat_seconds": round(g.beat, 6),
                  "first_bar_line": round(float(g.bar_lines[0]), 4) if len(g.bar_lines) else None,
                  "downbeat_confidence": round(g.downbeat_confidence, 2)})
    return d


def _pos(mus, t):
    if mus.grid is None:
        return None
    bar, beat = mus.grid.position(t)
    return f"{bar}.{beat:.2f}".rstrip("0").rstrip(".")


def check_moment(m: dict, pic, mus, perceptual: bool = False, lead_ms: float = 0.0) -> dict:
    f = pic.frame(m["t"])
    music_t = m["t"] + float(lead_ms) / 1000.0
    out = dict(m)
    out["frame"] = f
    out["position"] = _pos(mus, music_t)
    # ---- picture
    if m["kind"] == "tick":
        out["picture"] = {"verdict": "skip"}
    elif f <= 0:
        out["picture"] = {"verdict": "ok", "peak_frame": 0, "offset_frames": 0, "strength": 1.0}  # the video starts here
    else:
        if m["kind"] == "cut":
            j, st = pic.around(f, 3, 3)
        else:
            j, st = pic.around(f)
        d = j - f
        if st < SEEN:
            v = "none"
        elif m["kind"] == "cut":
            v = "ok" if d == 0 else ("late" if d > 0 else "early")
        else:
            v = "ok" if abs(d) / pic.fps * 1000 <= OK_MS else ("late" if d > 0 else "early")
        out["picture"] = {"verdict": v, "peak_frame": int(j), "offset_frames": int(d), "strength": round(st, 3)}
    # ---- music: is there a clear attack right there? (any tier: a cut on a soft piano note is
    # on time). Whether the hit is big enough for the moment is a separate question.
    hit = mus.nearest(music_t, 3, within=0.5, min_strength=HEARD)
    light = False
    if m["weight"] >= 2:
        top = mus.nearest(music_t, 1, within=LOOSE_MS / 1000)
        if top is not None:
            hit = top
        elif hit is not None:
            light = True
    off = None if hit is None else round((hit["t"] - music_t) * 1000, 1)
    mv = {"verdict": verdict(off, perceptual=perceptual), "off_ms": off, "light": light}
    if hit is not None:
        mv["hit"] = {k: hit[k] for k in ("t", "tier", "band", "strength") if k in hit}
        mv["hit"]["position"] = _pos(mus, hit["t"])
        if hit.get("why"):
            mv["hit"]["why"] = hit["why"]
    out["music"] = mv
    if mv["verdict"] != "ok" or light:
        sg = suggest(m, pic, mus, lead_ms=lead_ms)
        if sg is not None and abs(sg["frame"] - f) >= 1:
            out["suggest"] = sg
    if mus.grid is not None:
        out["grid"] = mus.grid.grid_label(music_t)
    return out


def suggest(m: dict, pic, mus, lead_ms: float = 0.0):
    """The nearest strong hit (tier 1 for heavy moments) within 0.4 s, as a time and a frame."""
    lead_s = float(lead_ms) / 1000.0
    music_t = m["t"] + lead_s
    if m["weight"] >= 2:
        hit = mus.nearest(music_t, 1, within=0.4)
    else:
        hit = mus.nearest(music_t, 2, within=0.4) or mus.nearest(music_t, 3, within=0.4, min_strength=HEARD)
    if hit is None:
        return None
    vt = round(max(0.0, float(hit["t"]) - lead_s), 4)
    return {"t": vt, "frame": pic.frame(vt), "position": _pos(mus, hit["t"]), "tier": hit["tier"], "band": hit["band"]}


def unplanned(pic, mus, moments, perceptual: bool = False, lead_ms: float = 0.0) -> list:
    # frames each planned moment accounts for: a cut its own frame +-3, a hit the stretch its
    # check looks at (a move that eases into the beat peaks up to a quarter second early)
    lead_s = float(lead_ms) / 1000.0
    spans = []
    for m in moments:
        f = pic.frame(m["t"])
        if m["kind"] == "hit":
            spans.append((f - int(round(0.27 * pic.fps)), f + max(2, int(round(0.1 * pic.fps)))))
        else:
            spans.append((f - 3, f + 3))
    out = []
    for e in pic.events:
        if e["strength"] < STRONG_EVENT:
            continue
        if any(a <= e["frame"] <= b for a, b in spans):
            continue
        music_t = e["t"] + lead_s
        hit = mus.nearest(music_t, 3, within=0.5, min_strength=HEARD)
        off = None if hit is None else round((hit["t"] - music_t) * 1000, 1)
        d = dict(e)
        d.update({"off_ms": off, "verdict": verdict(off, perceptual=perceptual), "position": _pos(mus, music_t)})
        if hit is not None:
            vt = max(0.0, float(hit["t"]) - lead_s)
            d["hit"] = {"t": hit["t"], "tier": hit["tier"], "band": hit["band"], "frame": pic.frame(vt)}
        out.append(d)
    return out


def missed(pic, mus, lead_ms: float = 0.0) -> list:
    lead_s = float(lead_ms) / 1000.0
    out = []
    for a in mus.accents:
        if a["tier"] != 1 or a["t"] > pic.duration:
            continue
        if a.get("why") == "start" and a["t"] < 0.5:  # the picture is already up when the music starts
            continue
        vt = max(0.0, float(a["t"]) - lead_s)
        f = pic.frame(vt)
        near = [e for e in pic.events if abs(e["frame"] - f) <= 3 and e["strength"] >= 0.3]
        if not near:
            out.append({"t": round(vt, 4), "frame": f, "why": a.get("why", ""), "band": a["band"], "position": _pos(mus, a["t"])})
    return out


def quality_issues(r: dict, pic, mus, speech_obj=None, lead_ms: float = 0.0) -> list[dict]:
    """Catch edits that measure 'on the beat' yet fail visually:
    - crowded cuts/hits too close together to read (< min(0.25s, 0.45 * beat))
    - hierarchy inversion: big structural moments visually weaker than ordinary cuts
    - monotonous filler pulsing: >= 8 consecutive beats of uniform non-cut bobbing with no scene cuts
    """
    out = []
    beat = mus.grid.beat if mus.grid is not None else 0.5
    min_dwell = min(0.25, 0.45 * beat)
    visible = [m for m in r["moments"] if m["kind"] in ("cut", "hit")]
    for a, b in zip(visible, visible[1:]):
        dt = b["t"] - a["t"]
        if 0 < dt < min_dwell:
            out.append({
                "t": b["t"], "frame": b["frame"], "what": "crowded",
                "dt_ms": round(dt * 1000, 1), "min_ms": round(min_dwell * 1000, 1),
                "prev_name": a["name"], "moment": b,
            })

    # Hierarchy inversion: a weight >= 2 moment with a weak visual change next to hard normal cuts
    normals = [m["picture"]["strength"] for m in visible
               if m["weight"] == 1 and m["picture"].get("verdict") not in ("none", "skip")]
    if len(normals) >= 3:
        med_norm = float(np.median(normals))
        if med_norm >= 0.55:
            for m in visible:
                st = m["picture"].get("strength", 0.0)
                if m["weight"] >= 2 and m["picture"].get("verdict") not in ("none", "skip") and st < 0.5 and st < 0.65 * med_norm:
                    out.append({
                        "t": m["t"], "frame": m["frame"], "what": "flat_hierarchy",
                        "moment": m, "strength": round(st, 2), "median_normal": round(med_norm, 2),
                    })

    # Monotonous decorative pulsing across >= 8 consecutive beats with no real scene cuts
    if mus.grid is not None and len(mus.grid.beats) >= 8:
        beats = [float(b) for b in mus.grid.beats if 0.1 < b < pic.duration - 0.1]
        if len(beats) >= 8:
            tol_f = max(2, int(round(0.05 * pic.fps)))
            # A real scene cut shifts the whole picture's color/luminance distribution (hist_diff >= 20);
            # a bouncing card or pulsing background changes pixels locally while hist_diff stays low.
            scene_cut_frames = [e["frame"] for e in pic.events if e["kind"] == "cut" and e.get("hist_diff", 100.0) >= 20.0]
            beat_info = []
            for bt in beats:
                bf = pic.frame(bt)
                has_scene_cut = any(abs(cf - bf) <= tol_f for cf in scene_cut_frames)
                near = [e["strength"] for e in pic.events
                        if abs(e["frame"] - bf) <= tol_f and e["strength"] >= 0.12 and e.get("hist_diff", 0.0) < 20.0]
                beat_info.append((bt, bf, has_scene_cut, max(near) if near else None))
            i = 0
            while i < len(beat_info):
                if beat_info[i][2] or beat_info[i][3] is None:
                    i += 1
                    continue
                j = i
                pulses = []
                misses = 0
                while j < len(beat_info) and not beat_info[j][2]:
                    if beat_info[j][3] is not None:
                        pulses.append(beat_info[j][3])
                    else:
                        misses += 1
                        if misses > 2:
                            break
                    j += 1
                span_beats = j - i
                mean_p = float(np.mean(pulses)) if pulses else 0.0
                std_p = float(np.std(pulses)) if pulses else 9.0
                if span_beats >= 8 and len(pulses) >= 0.85 * span_beats and (std_p < 0.10 or (mean_p > 0 and std_p / mean_p < 0.18)):
                    out.append({
                        "t": round(beat_info[i][0], 4), "frame": int(beat_info[i][1]),
                        "end_t": round(beat_info[j - 1][0], 4), "beats": span_beats,
                        "mean_strength": round(mean_p, 2),
                        "what": "monotonous",
                    })
                    i = j
                else:
                    i += 1
    if speech_obj is not None:
        lead_s = float(lead_ms) / 1000.0
        for m in r["moments"]:
            if m["kind"] == "cut" and m["t"] > 0.05:
                w = speech_mod.inside_word(speech_obj, m["t"])
                if w is not None:
                    music_t = m["t"] + lead_s
                    pause_hits = [
                        a for a in mus.accents
                        if a["tier"] <= 2 and abs(a["t"] - music_t) <= 0.6 and speech_mod.in_pause(speech_obj, a["t"] - lead_s)
                    ]
                    item = {
                        "t": m["t"], "frame": m["frame"], "what": "speech_cut",
                        "moment": m, "word": w,
                    }
                    if pause_hits:
                        best_p = min(pause_hits, key=lambda a: abs(a["t"] - music_t))
                        st = round(max(0.0, float(best_p["t"]) - lead_s), 4)
                        item["suggest_t"] = st
                        item["suggest_frame"] = pic.frame(st)
                    out.append(item)
    return out


def summarize(r: dict) -> dict:
    ms = r["moments"]
    cuts = [m for m in ms if m["kind"] == "cut"]
    hits = [m for m in ms if m["kind"] == "hit"]
    timed = [m for m in ms if m["kind"] != "tick" and m["weight"] >= 1]
    offs = [m["music"]["off_ms"] for m in timed if m["music"]["verdict"] in ("ok", "loose")]
    offs += [u["off_ms"] for u in r["unplanned"] if u["verdict"] in ("ok", "loose")]
    t1 = r["music"]
    qual = r.get("quality", [])
    return {
        "moments": len(ms),
        "cuts_on_frame": sum(1 for m in cuts if m["picture"]["verdict"] == "ok"), "cuts": len(cuts),
        "hits_on_time": sum(1 for m in hits if m["picture"]["verdict"] == "ok"), "hits": len(hits),
        "music_ok": sum(1 for m in timed if m["music"]["verdict"] == "ok"),
        "music_loose": sum(1 for m in timed if m["music"]["verdict"] == "loose"),
        "music_off": sum(1 for m in timed if m["music"]["verdict"] in ("off", "none")),
        "timed": len(timed),
        "heavy_on_light": sum(1 for m in ms if m["music"].get("light")),
        "unplanned_strong": len(r["unplanned"]),
        "unplanned_off": sum(1 for u in r["unplanned"] if u["verdict"] in ("off", "none")),
        "missed_tier1": len(r["missed"]),
        "quality_issues": len(qual),
        "speech_cuts": sum(1 for q in qual if q.get("what") == "speech_cut"),
        "av_sync_error": bool(r.get("audio_offset_ms") is not None and abs(r["audio_offset_ms"]) >= AV_OFFSET_ERR_MS),
        "median_sound_after_picture_ms": round(float(np.median(offs)), 1) if offs else None,
        "bpm": t1.get("bpm"),
        "problems": count_problems(r),
    }


def problems(r: dict) -> list[dict]:
    """Every finding worth fixing, in time order, each with a one-line reason."""
    out = []
    av = r.get("audio_offset_ms")
    if av is not None and abs(av) >= AV_OFFSET_ERR_MS:
        out.append({"t": 0.0, "frame": 0, "what": "av_offset", "offset_ms": av})
    for m in r["moments"]:
        p, mv = m["picture"], m["music"]
        parts = []
        if p["verdict"] in ("early", "late", "none"):
            parts.append("picture")
        if m["kind"] != "tick" and m["weight"] >= 1 and mv["verdict"] in ("off", "none", "loose"):
            parts.append("music")
        elif mv.get("light"):
            parts.append("light")
        if parts:
            out.append({"t": m["t"], "frame": m["frame"], "what": "+".join(parts), "parts": parts, "moment": m})
    for u in r["unplanned"]:
        if u["verdict"] in ("off", "none"):
            out.append({"t": u["t"], "frame": u["frame"], "what": "unplanned", "event": u})
    for x in r["missed"]:
        out.append({"t": x["t"], "frame": x["frame"], "what": "missed", "accent": x})
    for q in r.get("quality", []):
        out.append(q)
    out.sort(key=lambda p: (0 if p["what"] == "av_offset" else 1, p["t"]))
    return out


def fix_hint(p: dict, fps: float) -> dict:
    """Machine-actionable patch suggestion for AI agents reading `check --json`."""
    what = p["what"]
    if what == "av_offset":
        off = p["offset_ms"]
        return {"action": "shift_audio", "offset_ms": off, "delta_frames": int(round(-off / 1000.0 * fps))}
    if "moment" in p and what != "speech_cut":
        m = p["moment"]
        if "suggest" in m:
            sg = m["suggest"]
            return {"action": "move_moment", "target_t": sg["t"], "target_frame": sg["frame"],
                    "delta_frames": int(sg["frame"] - m["frame"])}
        pv = m.get("picture", {})
        if pv.get("verdict") in ("early", "late"):
            d = int(pv["offset_frames"])
            return {"action": "shift_visual", "target_frame": m["frame"], "peak_frame": pv["peak_frame"], "delta_frames": -d}
    if what == "unplanned":
        e = p["event"]
        if e.get("hit"):
            h = e["hit"]
            return {"action": "move_or_soften", "target_frame": h["frame"], "target_t": h["t"], "delta_frames": int(h["frame"] - e["frame"])}
        return {"action": "soften_or_remove"}
    if what == "missed":
        a = p["accent"]
        return {"action": "add_moment", "target_t": a["t"], "target_frame": a["frame"]}
    if what == "flat_hierarchy":
        return {"action": "strengthen_visual", "target_frame": p["frame"]}
    if what == "crowded":
        return {"action": "widen_or_mark_tick", "target_frame": p["frame"]}
    if what == "monotonous":
        return {"action": "replace_filler_pulse", "start_t": p["t"], "end_t": p["end_t"]}
    if what == "speech_cut":
        if p.get("suggest_t") is not None:
            return {"action": "move_or_jl_cut", "target_t": p["suggest_t"], "target_frame": p["suggest_frame"],
                    "delta_frames": int(p["suggest_frame"] - p["frame"])}
        return {"action": "use_jl_cut"}
    return {}


def count_problems(r: dict) -> int:
    return len(problems(r))


# ---------------------------------------------------------------- text

def _ts(t: float) -> str:
    return f"{t:7.3f}s"


def describe(p: dict, fps: float) -> str:
    """One line per problem, saying what is wrong and what to do."""
    if "parts" in p:
        return " ".join(describe(_one(p, part), fps) for part in p["parts"])
    ms = lambda n: abs(n) / fps * 1000  # noqa: E731
    if p["what"] == "picture":
        m = p["moment"]
        pv = m["picture"]
        name = m["name"]
        if pv["verdict"] == "none":
            return tr(f'{m["kind"]} "{name}": almost nothing changes on screen around frame {m["frame"]} (strength {pv["strength"]:.2f}). Make it visible: a cut, a flash, something appearing.',
                      f'{m["kind"]}「{name}」：第 {m["frame"]} 帧前后画面几乎没变化（强度 {pv["strength"]:.2f}）。要让人看得见：切镜、闪一下、有东西出现。')
        d = pv["offset_frames"]
        if m["kind"] == "cut":
            return tr(f'cut "{name}": the picture jumps at frame {pv["peak_frame"]}, {abs(d)} frame{"s" if abs(d) != 1 else ""} {"late" if d > 0 else "early"}. The render does not match the plan: check frame rounding (frame = round(t * fps)) and the start of the clip.',
                      f'切点「{name}」：画面在第 {pv["peak_frame"]} 帧才切，{"晚" if d > 0 else "早"}了 {abs(d)} 帧。成片和计划对不上：查一下帧号取整（帧 = round(秒 × 帧率)）和片段起点。')
        if d < 0:
            return tr(f'hit "{name}": the biggest change is at frame {pv["peak_frame"]}, {abs(d)} frames ({ms(d):.0f} ms) before the beat - the move is mostly over before it lands, so it looks late or soft. Put the change on frame {m["frame"]}: appear, cut or flash on the beat; ease out after it, not into it.',
                      f'动作「{name}」：变化最大的是第 {pv["peak_frame"]} 帧，比拍点早 {abs(d)} 帧（{ms(d):.0f} 毫秒）——动作在落拍之前就快做完了，看起来反而晚、没劲。把变化放在第 {m["frame"]} 帧：在拍上出现、切换或闪一下，拍后再减速，不要减速着进拍。')
        return tr(f'hit "{name}": the biggest change is at frame {pv["peak_frame"]}, {d} frames ({ms(d):.0f} ms) after the beat. Start it {d} frames earlier.',
                  f'动作「{name}」：变化最大的是第 {pv["peak_frame"]} 帧，比拍点晚 {d} 帧（{ms(d):.0f} 毫秒）。提前 {d} 帧开始。')
    if p["what"] in ("music", "light"):
        m = p["moment"]
        mv = m["music"]
        s = m.get("suggest")
        fix = ""
        if s:
            fix = tr(f' Move it to {s["t"]:.3f}s (frame {s["frame"]}, {pos_words(s["position"])}, {s["band"]} hit, tier {s["tier"]}).',
                     f'改到 {s["t"]:.3f} 秒（第 {s["frame"]} 帧，{pos_words(s["position"])}，{_band_zh(s["band"])}，第 {s["tier"]} 层）。')
        if p["what"] == "light":
            if fix:
                return tr(f'"{m["name"]}" is a big moment (weight {m["weight"]:g}) on an ordinary hit; a structural hit is close by.{fix}',
                          f'「{m["name"]}」是重头戏（权重 {m["weight"]:g}），却落在普通的音上；附近就有结构重拍。{fix}')
            return tr(f'"{m["name"]}" is a big moment (weight {m["weight"]:g}) but the music only has an ordinary hit here. Give it a bigger hit (a crash, a drop, a stop) or a smaller weight.',
                      f'「{m["name"]}」是重头戏（权重 {m["weight"]:g}），但音乐在这里只是普通的音。要么让音乐在这里有更重的点（镲、高潮进入、急停），要么降低它的权重。')
        if mv["off_ms"] is None:
            return tr(f'"{m["name"]}": there is no hit in the music within 0.5 s. Something moves on screen and the music says nothing.{fix}',
                      f'「{m["name"]}」：前后 0.5 秒音乐里都没有重音，画面在动，音乐却没有点。{fix}')
        o = mv["off_ms"]
        rel = tr("after", "之后") if o > 0 else tr("before", "之前")
        h = mv["hit"]
        return tr(f'"{m["name"]}": the nearest {"strong " if m["weight"] >= 1 else ""}hit is {abs(o):.0f} ms {rel} the picture ({h["band"]}, {pos_words(h["position"])}).{fix}',
                  f'「{m["name"]}」：最近的重音在画面{rel} {abs(o):.0f} 毫秒（{_band_zh(h["band"])}，{pos_words(h["position"])}）。{fix}')
    if p["what"] == "unplanned":
        e = p["event"]
        if e["off_ms"] is None:
            return tr(f'unplanned {e["kind"]} at frame {e["frame"]} (strength {e["strength"]:.2f}) with no hit in the music near it. If it is a transition, put it on a beat; if not, soften it.',
                      f'计划外的{"切点" if e["kind"] == "cut" else "画面变化"}在第 {e["frame"]} 帧（强度 {e["strength"]:.2f}），附近音乐里没有重音。是转场就挪到拍上，不是就减弱它。')
        h = e["hit"]
        return tr(f'unplanned {e["kind"]} at frame {e["frame"]} (strength {e["strength"]:.2f}) is {abs(e["off_ms"]):.0f} ms off the nearest strong hit (frame {h["frame"]}). A strong change off the beat reads as a mistake: move it to frame {h["frame"]} or soften it.',
                  f'计划外的{"切点" if e["kind"] == "cut" else "画面变化"}在第 {e["frame"]} 帧（强度 {e["strength"]:.2f}），离最近的重音（第 {h["frame"]} 帧）差 {abs(e["off_ms"]):.0f} 毫秒。不在拍上的大变化看起来像失误：挪到第 {h["frame"]} 帧，或减弱它。')
    if p["what"] == "av_offset":
        o = p["offset_ms"]
        frames = abs(o) / 1000.0 * fps
        return tr(
            f'audio/video sync error: the music inside the video is {abs(o):.0f} ms (~{frames:.1f} frames) {"later" if o > 0 else "earlier"} than the music file. Fix the audio start/mux offset in the render (or pass --music-offset {o / 1000:.3f} if intentional).',
            f'音画整体偏移：视频里的配乐比配乐文件{"晚" if o > 0 else "早"}了 {abs(o):.0f} 毫秒（约 {frames:.1f} 帧）。请在渲染/混流里修正音频起点（如果是有意偏移，传 --music-offset {o / 1000:.3f}）。',
        )
    if p["what"] == "crowded":
        m = p["moment"]
        return tr(
            f'"{p["prev_name"]}" -> "{m["name"]}": only {p["dt_ms"]:.0f} ms apart (< {p["min_ms"]:.0f} ms). Too brief to read cleanly unless marked kind="tick".',
            f'「{p["prev_name"]}」到「{m["name"]}」只隔 {p["dt_ms"]:.0f} 毫秒（小于 {p["min_ms"]:.0f} 毫秒）。太短容易闪花眼，若不是小点缀（kind="tick"）请拉宽间隔。',
        )
    if p["what"] == "flat_hierarchy":
        m = p["moment"]
        return tr(
            f'"{m["name"]}" (weight {m["weight"]:g}) looks weaker on screen (strength {p["strength"]:.2f}) than ordinary cuts (median {p["median_normal"]:.2f}). Save the biggest visual jump for structural hits.',
            f'「{m["name"]}」（权重 {m["weight"]:g}）的画面变化（强度 {p["strength"]:.2f}）反而弱于普通切镜（中位数 {p["median_normal"]:.2f}）。把最大的画面跳变留给结构重拍。',
        )
    if p["what"] == "monotonous":
        return tr(
            f'mechanical beat pulsing from {p["t"]:.2f}s to {p["end_t"]:.2f}s ({p["beats"]} beats with uniform small motion, strength ~{p["mean_strength"]:.2f}, no real cuts). Replace decorative bounces with real visual events.',
            f'{p["t"]:.2f}–{p["end_t"]:.2f} 秒连续 {p["beats"]} 拍出现几乎同幅度的机械抖动（强度约 {p["mean_strength"]:.2f}，没有真正换景）。把装饰性晃动换成真实的画面事件或留白。',
        )
    if p["what"] == "speech_cut":
        m = p["moment"]
        w = p["word"]
        fix = ""
        if p.get("suggest_t") is not None:
            fix = tr(f' Move to pause beat {p["suggest_t"]:.3f}s (frame {p["suggest_frame"]}) or use a J/L-cut.',
                     f' 可移到停顿拍点 {p["suggest_t"]:.3f} 秒（第 {p["suggest_frame"]} 帧），或改用 J/L-cut。')
        else:
            fix = tr(" Use a J/L-cut so the voice continues across the edit.", " 请用 J/L-cut 让口播声跨过切点。")
        return tr(
            f'cut "{m["name"]}" splits spoken word "{w["word"]}" ({w["start"]:.2f}-{w["end"]:.2f}s).{fix}',
            f'切点「{m["name"]}」把口播词「{w["word"]}」（{w["start"]:.2f}-{w["end"]:.2f} 秒）劈成了两半。{fix}',
        )
    a = p["accent"]
    why = {"section": tr("a new section starts", "新段落开始"), "drop": tr("the drop", "高潮进来"), "start": tr("the music starts", "音乐开始"), "strongest": tr("one of the strongest hits", "全曲最重的几下之一")}.get(a["why"], a["why"])
    return tr(f'big hit ({why}, {pos_words(a["position"])}) with nothing happening on screen. This is where a cut or the biggest visual moment belongs.',
              f'结构重拍（{why}，{pos_words(a["position"])}），画面上什么都没发生。这里正该放一个切点或最大的画面动作。')


def _one(p: dict, part: str) -> dict:
    q = {k: v for k, v in p.items() if k != "parts"}
    q["what"] = part
    return q


def pos_words(p: str | None) -> str:
    """'6.2.5' -> 'bar 6 beat 2.5' / '第 6 小节第 2.5 拍'."""
    if not p:
        return "?"
    bar, _, beat = p.partition(".")
    beat = beat or "1"
    return tr(f"bar {bar} beat {beat}", f"第 {bar} 小节第 {beat} 拍")


def _band_zh(b: str) -> str:
    return {"low": "低频（底鼓/贝斯）", "mid": "中频（军鼓/和弦）", "high": "高频（镲/军鼓）"}.get(b, b)


def format_report(r: dict) -> str:
    v, mu, s = r["video"], r["music"], r["summary"]
    lines = []
    lines.append(tr(f'{v["path"]}: {v["fps"]:g} fps, {v["frames"]} frames ({v["duration"]:.2f} s), {v["width"]}x{v["height"]}',
                    f'{v["path"]}：{v["fps"]:g} 帧/秒，{v["frames"]} 帧（{v["duration"]:.2f} 秒），{v["width"]}x{v["height"]}'))
    if v["variable_rate"]:
        lines.append(tr("  warning: variable frame rate; frames were resampled to a constant rate for the check.",
                        "  注意：这是可变帧率视频，检查时按固定帧率重新取了帧。"))
    src = tr("the video's own sound", "视频自带的声音") if mu["source"] == "video" else mu["source"]
    if mu.get("bpm"):
        lines.append(tr(f'music: {src}; {mu["bpm"]:.3f} BPM, {"steady" if mu["steady"] else "tempo moves"}, first bar line at {mu["first_bar_line"]:.3f} s, one beat = {mu["beat_seconds"] * 1000:.1f} ms = {mu["beat_seconds"] * v["fps"]:.2f} frames',
                        f'配乐：{src}；{mu["bpm"]:.3f} BPM，{"速度稳定" if mu["steady"] else "速度有变化"}，第一条小节线在 {mu["first_bar_line"]:.3f} 秒，一拍 {mu["beat_seconds"] * 1000:.1f} 毫秒 = {mu["beat_seconds"] * v["fps"]:.2f} 帧'))
    else:
        lines.append(tr(f"music: {src}; no steady beat found.", f"配乐：{src}；没有找到稳定的拍子。"))
    if r["audio_offset_ms"] is not None:
        o = r["audio_offset_ms"]
        if abs(o) >= 5:
            lines.append(tr(f"  the music inside the video is {abs(o):.0f} ms {'later' if o > 0 else 'earlier'} than the music file. Everything below uses the music file's clock; fix the offset in the edit or pass --music-offset {o / 1000:.3f}.",
                            f"  视频里的配乐比配乐文件{'晚' if o > 0 else '早'} {abs(o):.0f} 毫秒。下面都按配乐文件的时间算；在剪辑里修正，或者加 --music-offset {o / 1000:.3f}。"))
        else:
            lines.append(tr(f"  the music inside the video matches the music file ({o:+.0f} ms).", f"  视频里的配乐和配乐文件对得上（{o:+.0f} 毫秒）。"))
    lines.append("")
    if s["moments"]:
        lines.append(tr(f'plan: {s["moments"]} moments', f'计划：{s["moments"]} 个卡点'))
        if s["cuts"]:
            lines.append(tr(f'  picture: {s["cuts_on_frame"]} of {s["cuts"]} cuts on their exact frame', f'  画面：{s["cuts"]} 个切点里 {s["cuts_on_frame"]} 个正好在计划的那一帧'))
        if s["hits"]:
            lines.append(tr(f'  picture: {s["hits_on_time"]} of {s["hits"]} hits peak on the beat', f'  画面：{s["hits"]} 个动作里 {s["hits_on_time"]} 个的最大变化落在拍点上'))
        ok_win = f"-{PERCEPTUAL_EARLY_OK_MS:.0f}/+{PERCEPTUAL_LATE_OK_MS:.0f}" if r.get("perceptual") else f"{OK_MS:.0f}"
        loose_win = f"-{PERCEPTUAL_EARLY_LOOSE_MS:.0f}/+{PERCEPTUAL_LATE_LOOSE_MS:.0f}" if r.get("perceptual") else f"{LOOSE_MS:.0f}"
        lines.append(tr(f'  music: {s["music_ok"]} of {s["timed"]} on a hit (within {ok_win} ms), {s["music_loose"]} close (within {loose_win} ms), {s["music_off"]} off',
                        f'  音乐：{s["timed"]} 个里 {s["music_ok"]} 个卡在重音上（{ok_win} 毫秒内），{s["music_loose"]} 个差一点（{loose_win} 毫秒内），{s["music_off"]} 个没卡上'))
    lines.append(tr(f'picture changes not in the plan that read as beats: {s["unplanned_strong"]}, of which {s["unplanned_off"]} off the music',
                    f'计划外、强到像卡点的画面变化：{s["unplanned_strong"]} 个，其中 {s["unplanned_off"]} 个不在音乐的点上'))
    lines.append(tr(f'structural hits in the music with nothing on screen: {s["missed_tier1"]}', f'音乐里的结构重拍、画面上没有回应的：{s["missed_tier1"]} 个'))
    if s["median_sound_after_picture_ms"] is not None:
        lines.append(tr(f'on the moments that land, the sound comes {s["median_sound_after_picture_ms"]:+.0f} ms after the picture (median; a few ms either way is fine)',
                        f'卡上的那些，声音比画面{"晚" if s["median_sound_after_picture_ms"] >= 0 else "早"} {abs(s["median_sound_after_picture_ms"]):.0f} 毫秒（中位数；差几毫秒没关系）'))
    probs = problems(r)
    lines.append("")
    if not probs:
        lines.append(tr("No problems found.", "没有发现问题。"))
    else:
        lines.append(tr(f"{len(probs)} to fix:", f"要改的 {len(probs)} 处："))
        for p in probs:
            lines.append(f'  {_ts(p["t"])}  f{p["frame"]:<5d} ' + describe(p, v["fps"]))
    return "\n".join(lines)
