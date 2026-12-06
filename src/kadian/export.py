"""Export kadian beat timelines, markers, and shotlists to editable NLE projects.

Supported formats (zero external dependencies):
- otio: OpenTimelineIO Timeline.1 JSON (DaVinci Resolve Free & Studio, NLEs)
- fcpxml: Final Cut Pro X FCPXML v1.10
- premiere: FCP7 XML (<xmeml version="4">) for Adobe Premiere Pro & DaVinci Resolve
- edl: CMX 3600 EDL with DaVinci Resolve color marker annotations
- jianying: JianYing / CapCut CN draft directory (draft_content.json + draft_meta_info.json)
"""
from __future__ import annotations

import json
import uuid
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path
from urllib.parse import quote

from . import assemble as assemble_mod, audioedit, captions as captions_mod, media, music as music_mod, plan as plan_mod
from .i18n import tr

EXPORT_FORMATS = ("otio", "fcpxml", "premiere", "edl", "jianying")

_OTIO_COLORS = {"red": "RED", "blue": "BLUE", "yellow": "YELLOW", "green": "GREEN"}
_RESOLVE_COLORS = {
    "red": "ResolveColorRed",
    "blue": "ResolveColorBlue",
    "yellow": "ResolveColorYellow",
    "green": "ResolveColorGreen",
}
_RGBA_COLORS = {
    "red": (255, 68, 68, 255),
    "blue": (66, 165, 245, 255),
    "yellow": (255, 202, 40, 255),
    "green": (102, 187, 106, 255),
}


class ExportError(ValueError):
    pass


def _file_uri(p: Path) -> str:
    try:
        return p.resolve().as_uri()
    except ValueError:
        return "file://" + quote(str(p))


def _rational_frame_dur(fps: float) -> tuple[int, int, bool]:
    """Return (num, den, ntsc) for frame duration 1/fps."""
    if abs(fps - 29.97) < 0.02 or abs(fps - 30000 / 1001) < 0.005:
        return 1001, 30000, True
    if abs(fps - 23.976) < 0.02 or abs(fps - 24000 / 1001) < 0.005:
        return 1001, 24000, True
    if abs(fps - 59.94) < 0.02 or abs(fps - 60000 / 1001) < 0.005:
        return 1001, 60000, True
    fr = Fraction(1.0 / fps).limit_denominator(100000)
    return fr.numerator, fr.denominator, False


def _fcp_time(frames: int, fps: float) -> str:
    num, den, _ = _rational_frame_dur(fps)
    val = frames * num
    if val == 0:
        return "0s"
    fr = Fraction(val, den)
    if fr.denominator == 1:
        return f"{fr.numerator}s"
    return f"{fr.numerator}/{fr.denominator}s"


def _tc(frame: int, fps: float) -> str:
    tb = max(1, int(round(fps)))
    f = max(0, int(frame))
    ff = f % tb
    tot_s = f // tb
    ss = tot_s % 60
    mm = (tot_s // 60) % 60
    hh = tot_s // 3600
    return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"


def _materialize_sfx(raw_src: str, base_dir: Path | None, asset_dir: Path | None) -> Path | None:
    if audioedit.is_builtin_sfx(raw_src):
        if asset_dir is None:
            return None
        sfx_y, meta = audioedit.synth_builtin_sfx(raw_src, sr=audioedit.SR)
        sfx_folder = asset_dir / "kadian_sfx"
        sfx_folder.mkdir(parents=True, exist_ok=True)
        out_wav = sfx_folder / f"{meta['name']}.wav"
        if not out_wav.is_file():
            media.write_wav(out_wav, sfx_y, audioedit.SR)
        return out_wav
    sp = Path(raw_src)
    if not sp.is_file() and base_dir is not None:
        cand = base_dir / raw_src
        if cand.is_file():
            sp = cand
    return sp if sp.is_file() else None


def _build_timeline_model(shots=None, music=None, plan=None, fps: float = 30.0,
                          width: int = 1920, height: int = 1080, title: str | None = None,
                          bpm: float | None = None, meter: int = 4, bar_line: float | None = None,
                          stems=None, marker_tier: int = 2, captions=None,
                          asset_dir: Path | None = None) -> dict:
    shots_data = None
    base_dir = None
    if shots is not None:
        if isinstance(shots, (str, bytes)) or hasattr(shots, "__fspath__"):
            shots_data, base_dir = assemble_mod.load_spec(shots)
        else:
            shots_data = dict(shots)

    eff_fps = float(fps or (shots_data.get("fps") if shots_data else None) or 30.0)
    eff_w = int((shots_data.get("width") if shots_data else None) or width or 1920)
    eff_h = int((shots_data.get("height") if shots_data else None) or height or 1080)

    music_raw = music or (shots_data.get("music") if shots_data else None)
    music_path = None
    if music_raw:
        mp = Path(str(music_raw))
        if not mp.is_file() and base_dir is not None:
            cand = base_dir / str(music_raw)
            if cand.is_file():
                mp = cand
        if not mp.is_file():
            raise ExportError(tr(f"Music file not found: {music_raw}", f"找不到配乐文件：{music_raw}"))
        music_path = mp

    if shots_data is None and music_path is None and plan is None:
        raise ExportError(tr("Provide at least --shots, --music, or --plan to export.", "导出至少需要提供 --shots、--music 或 --plan 之一。"))

    video_clips: list[dict] = []
    audio_clips: list[dict] = []
    plan_moments: list[dict] = []
    per_shot_sfx: list[dict] = []

    if shots_data is not None:
        raw_shots = shots_data.get("shots") or []
        if not raw_shots:
            raise ExportError(tr("Shotlist has no shots.", "分镜表里没有镜头。"))
        cursor = 0
        for idx, s in enumerate(raw_shots):
            src_raw = str(s["src"])
            sp = Path(src_raw)
            if not sp.is_file() and base_dir is not None:
                cand = base_dir / src_raw
                if cand.is_file():
                    sp = cand
            if not sp.is_file():
                raise ExportError(tr(f"Shot #{idx + 1} source not found: {src_raw}", f"找不到第 {idx + 1} 个镜头素材：{src_raw}"))
            is_img = sp.suffix.lower() in assemble_mod.IMAGE_EXTS
            info = media.probe(sp)
            v = info["video"]
            if idx == 0 and v is not None and not shots_data.get("width"):
                eff_w = v["width"] or eff_w
                eff_h = v["height"] or eff_h
            start_f = cursor
            start_t = start_f / eff_fps
            if s.get("until_frame") is not None:
                end_f = int(s["until_frame"])
            elif s.get("until") is not None:
                end_f = int(round(float(s["until"]) * eff_fps))
            elif s.get("frames") is not None:
                end_f = start_f + int(s["frames"])
            elif s.get("duration") is not None:
                end_f = int(round((start_t + float(s["duration"])) * eff_fps))
            else:
                raise ExportError(tr(f"Shot #{idx + 1} missing duration/until.", f"第 {idx + 1} 个镜头缺少 duration/until。"))
            n_frames = max(1, end_f - start_f)
            out_dur_s = n_frames / eff_fps

            align_src = s.get("align_source_t")
            align_vid = s.get("align_video_t")
            if align_src is not None and align_vid is not None:
                in_t = max(0.0, float(align_src) - (float(align_vid) - start_t))
            else:
                in_t = max(0.0, float(s.get("in", s.get("start", 0.0))))
            in_f = int(round(in_t * eff_fps))

            raw_spd = s.get("speed")
            if raw_spd is None:
                eff_spd = 1.0
            elif isinstance(raw_spd, str) and raw_spd.strip().lower() == "fit":
                src_end = s.get("out", s.get("source_end"))
                src_span = (float(src_end) - in_t) if src_end is not None else ((info["duration"] or out_dur_s) - in_t)
                eff_spd = max(0.25, min(4.0, src_span / max(0.05, out_dur_s))) if src_span > 0.05 else 1.0
            else:
                eff_spd = max(0.1, float(raw_spd))

            dur_s = info["duration"] or (n_frames / eff_fps)
            avail_f = max(in_f + int(round(n_frames * eff_spd)), int(round(dur_s * eff_fps)))
            name = str(s.get("name") or sp.stem)
            weight = float(s.get("weight", 1.0))

            video_clips.append({
                "index": idx,
                "name": name,
                "src": str(sp),
                "abs_src": str(sp.resolve()),
                "uri": _file_uri(sp),
                "is_image": is_img,
                "start_frame": start_f,
                "end_frame": end_f,
                "frames": n_frames,
                "in_frame": 0 if is_img else in_f,
                "media_dur_frames": n_frames if is_img else avail_f,
                "width": (v or {}).get("width") or eff_w,
                "height": (v or {}).get("height") or eff_h,
                "clip_fps": (v or {}).get("fps") or eff_fps,
                "weight": weight,
                "speed": round(eff_spd, 4),
                "speed_ramp": s.get("speed_ramp"),
                "fx": s.get("fx") or "none",
                "motion": s.get("motion") or "none",
                "transition": s.get("transition") or "none",
                "focus": s.get("focus"),
            })
            if not is_img and bool(s.get("keep_audio", False)) and info.get("audio") is not None:
                j_s = max(0.0, float(s.get("j_cut_ms", 0.0)) / 1000.0)
                l_s = max(0.0, float(s.get("l_cut_ms", 0.0)) / 1000.0)
                lead_f = min(in_f, int(round(j_s * eff_fps)))
                trail_f = int(round(l_s * eff_fps))
                a_start_f = max(0, start_f - lead_f)
                used_lead = start_f - a_start_f
                a_in_f = max(0, in_f - used_lead)
                a_len = max(1, (end_f - a_start_f) + trail_f)
                a_len = min(a_len, max(1, avail_f - a_in_f))
                au_c = info["audio"]
                audio_clips.append({
                    "track": "clip_audio",
                    "name": f"{name} audio",
                    "src": str(sp),
                    "abs_src": str(sp.resolve()),
                    "uri": _file_uri(sp),
                    "start_frame": a_start_f,
                    "end_frame": a_start_f + a_len,
                    "frames": a_len,
                    "in_frame": a_in_f,
                    "media_dur_frames": avail_f,
                    "sr": au_c.get("sr") or 44100,
                    "channels": au_c.get("channels") or 2,
                    "speed": round(eff_spd, 4),
                })

            shot_sfx = s.get("sfx")
            if shot_sfx:
                if isinstance(shot_sfx, (str, bytes)) or hasattr(shot_sfx, "__fspath__"):
                    per_shot_sfx.append({"src": str(shot_sfx), "at": start_t})
                elif isinstance(shot_sfx, dict) and shot_sfx.get("src"):
                    cue = dict(shot_sfx)
                    if cue.get("at") is None:
                        cue["at"] = start_t + float(cue.pop("offset_ms", 0.0)) / 1000.0
                    per_shot_sfx.append(cue)

            if idx > 0:
                mom_k = "hit" if (s.get("transition") and str(s.get("transition")).lower() != "none") else "cut"
                plan_moments.append({"frame": start_f, "t": round(start_t, 4), "name": name, "kind": mom_k, "weight": weight})
            if align_src is not None and align_vid is not None:
                av_f = int(round(float(align_vid) * eff_fps))
                if start_f + 1 < av_f < end_f - 1:
                    plan_moments.append({"frame": av_f, "t": round(av_f / eff_fps, 4), "name": f"{name} (peak)", "kind": "hit", "weight": weight})
            cursor = end_f

    mus = None
    m_off = float(shots_data.get("music_offset", 0.0)) if shots_data else 0.0
    if music_path is not None:
        mus = music_mod.analyze_file(music_path, bpm=bpm, meter=meter, bar_line=bar_line, offset=m_off, stems=stems)
        m_info = media.probe(music_path)
        m_dur = m_info["duration"] or mus.duration
        m_frames_total = max(1, int(round(m_dur * eff_fps)))
        vid_end_f = video_clips[-1]["end_frame"] if video_clips else m_frames_total
        a_start = max(0, int(round(m_off * eff_fps)))
        a_in = max(0, int(round(-m_off * eff_fps)))
        a_len = max(1, min(m_frames_total - a_in, vid_end_f - a_start)) if video_clips else max(1, m_frames_total - a_in)
        au = m_info.get("audio") or {}
        audio_clips.append({
            "track": "music",
            "name": music_path.stem,
            "src": str(music_path),
            "abs_src": str(music_path.resolve()),
            "uri": _file_uri(music_path),
            "start_frame": a_start,
            "end_frame": a_start + a_len,
            "frames": a_len,
            "in_frame": a_in,
            "media_dur_frames": m_frames_total,
            "sr": au.get("sr") or 44100,
            "channels": au.get("channels") or 2,
        })

    if shots_data is not None:
        raw_vo = shots_data.get("voiceover")
        if raw_vo:
            vo_src = raw_vo["src"] if isinstance(raw_vo, dict) else raw_vo
            vp = Path(str(vo_src))
            if not vp.is_file() and base_dir is not None:
                vp = base_dir / str(vo_src)
            if vp.is_file():
                vi = media.probe(vp)
                vd = vi["duration"] or 1.0
                vf = max(1, int(round(vd * eff_fps)))
                voff = float(raw_vo.get("offset", 0.0)) if isinstance(raw_vo, dict) else 0.0
                vs = max(0, int(round(voff * eff_fps)))
                vin = max(0, int(round(-voff * eff_fps)))
                vlen = max(1, vf - vin)
                audio_clips.append({
                    "track": "voiceover",
                    "name": vp.stem,
                    "src": str(vp),
                    "abs_src": str(vp.resolve()),
                    "uri": _file_uri(vp),
                    "start_frame": vs,
                    "end_frame": vs + vlen,
                    "frames": vlen,
                    "in_frame": vin,
                    "media_dur_frames": vf,
                    "sr": (vi.get("audio") or {}).get("sr") or 44100,
                    "channels": (vi.get("audio") or {}).get("channels") or 2,
                })

        all_sfx = list(shots_data.get("sfx") or []) + per_shot_sfx
        for cue in all_sfx:
            if isinstance(cue, dict) and cue.get("src") and cue.get("at") is not None:
                raw_s = str(cue["src"])
                sp = _materialize_sfx(raw_s, base_dir, asset_dir)
                if sp is not None and sp.is_file():
                    if cue.get("anchor_t") is not None:
                        anc = float(cue["anchor_t"])
                    elif audioedit.is_builtin_sfx(raw_s):
                        anc = audioedit.measure_sfx_anchor(raw_s, align=cue.get("align"))["anchor_t"]
                    else:
                        anc = audioedit.measure_sfx_anchor(sp, align=str(cue.get("align") or "peak"))["anchor_t"]
                    si = media.probe(sp)
                    sd = si["duration"] or 0.5
                    sf = max(1, int(round(sd * eff_fps)))
                    st = float(cue["at"]) - anc
                    ss = int(round(st * eff_fps))
                    sin = max(0, -ss)
                    ss = max(0, ss)
                    slen = max(1, sf - sin)
                    audio_clips.append({
                        "track": "sfx",
                        "name": sp.stem,
                        "src": str(sp),
                        "abs_src": str(sp.resolve()),
                        "uri": _file_uri(sp),
                        "start_frame": ss,
                        "end_frame": ss + slen,
                        "frames": slen,
                        "in_frame": sin,
                        "media_dur_frames": sf,
                        "sr": (si.get("audio") or {}).get("sr") or 44100,
                        "channels": (si.get("audio") or {}).get("channels") or 2,
                    })

    if plan is not None:
        if isinstance(plan, (str, bytes)) or hasattr(plan, "__fspath__"):
            loaded = plan_mod.load(plan, fps=eff_fps)
        else:
            loaded = plan_mod.normalize(plan, fps=eff_fps)
        for m in loaded:
            plan_moments.append({
                "frame": int(round(m["t"] * eff_fps)),
                "t": round(float(m["t"]), 4),
                "name": m["name"],
                "kind": m["kind"],
                "weight": float(m.get("weight", 1.0)),
            })

    caption_cues: list[dict] = []
    raw_cap = captions if captions is not None else (
        shots_data.get("captions") if shots_data and shots_data.get("captions") else (shots_data.get("speech") if shots_data else None)
    )
    if raw_cap:
        cap_src = raw_cap.get("src") if isinstance(raw_cap, dict) else (shots_data.get("speech") if raw_cap is True and shots_data else raw_cap)
        if cap_src:
            cp = Path(str(cap_src))
            if not cp.is_file() and base_dir is not None:
                cand = base_dir / str(cap_src)
                if cand.is_file():
                    cp = cand
            if cp.is_file() and cp.suffix.lower() != ".ass":
                cap_data = captions_mod.build_captions(cp, music=mus, width=eff_w, height=eff_h, fps=eff_fps)
                caption_cues = cap_data.get("cues") or []

    total_frames = max(
        [c["end_frame"] for c in video_clips] + [a["end_frame"] for a in audio_clips] + [1],
    )

    markers_by_frame: dict[int, dict] = {}

    def _add_marker(frame: int, t: float, name: str, color: str, tier: int, kind: str, comment: str = ""):
        if frame < 0 or frame > total_frames + int(eff_fps):
            return
        cur = markers_by_frame.get(frame)
        if cur is None or tier < cur["tier"]:
            markers_by_frame[frame] = {
                "frame": int(frame),
                "t": round(float(t), 4),
                "name": name,
                "color": color,
                "tier": tier,
                "kind": kind,
                "comment": comment,
            }

    if mus is not None:
        for br in mus.breaks:
            bf = int(round(br["t"] * eff_fps))
            _add_marker(bf, br["t"], f"break bar {br['from_bar']}", "yellow", 2, "break", "pre-drop break" if br.get("before_drop") else "break")
        for bu in getattr(mus, "buildups", []):
            buf = int(round(bu["t"] * eff_fps))
            _add_marker(buf, bu["t"], f"buildup bars {bu['from_bar']}-{bu['to_bar']}", "yellow", 2, "buildup", "buildup")
        for a in mus.accents:
            if a["tier"] > marker_tier:
                continue
            af = int(round(a["t"] * eff_fps))
            col = "red" if a["tier"] == 1 else ("blue" if a["tier"] == 2 else "green")
            pos = f"bar {a['bar']}.{a['beat']:.2f}".rstrip("0").rstrip(".") if "bar" in a else f"{a['t']:.2f}s"
            lbl = f"{a.get('why') or a.get('role') or a['band']} ({pos})"
            _add_marker(af, a["t"], lbl, col, a["tier"], "beat", f"tier {a['tier']} {a['band']}")

    for m in plan_moments:
        col = "red" if m["weight"] >= 2 else ("green" if m["kind"] == "tick" else "blue")
        tier = 1 if m["weight"] >= 2 else (3 if m["kind"] == "tick" else 2)
        _add_marker(m["frame"], m["t"], m["name"], col, tier, m["kind"], f"plan {m['kind']} w={m['weight']:g}")

    markers = [markers_by_frame[k] for k in sorted(markers_by_frame)]
    eff_title = title or (Path(music_path).stem if music_path else "kadian_timeline")

    return {
        "title": eff_title,
        "fps": eff_fps,
        "width": eff_w,
        "height": eff_h,
        "total_frames": total_frames,
        "duration": round(total_frames / eff_fps, 4),
        "video_clips": video_clips,
        "audio_clips": audio_clips,
        "markers": markers,
        "bpm": round(mus.grid.bpm, 4) if mus and mus.grid else None,
        "beats": [round(float(b), 4) for b in mus.grid.beats] if mus and mus.grid else [],
        "captions": caption_cues,
    }


def _rt(value: float, rate: float) -> dict:
    return {"OTIO_SCHEMA": "RationalTime.1", "value": float(value), "rate": float(rate)}


def _trange(start: float, dur: float, rate: float) -> dict:
    return {"OTIO_SCHEMA": "TimeRange.1", "start_time": _rt(start, rate), "duration": _rt(dur, rate)}


def _otio_markers(markers: list[dict], fps: float, clip_start_f: int = 0, clip_dur_f: int | None = None) -> list[dict]:
    out = []
    for m in markers:
        rel_f = m["frame"] - clip_start_f
        if rel_f < 0 or (clip_dur_f is not None and rel_f >= clip_dur_f):
            continue
        out.append({
            "OTIO_SCHEMA": "Marker.2",
            "name": m["name"],
            "color": _OTIO_COLORS.get(m["color"], "BLUE"),
            "marked_range": _trange(rel_f, 1, fps),
            "comment": m.get("comment", ""),
        })
    return out


def _write_otio(model: dict, out_path: Path) -> None:
    fps = model["fps"]
    tracks = []
    if model["video_clips"]:
        v_children = []
        for c in model["video_clips"]:
            c_markers = _otio_markers(model["markers"], fps, c["start_frame"], c["frames"])
            spd = float(c.get("speed", 1.0))
            has_spd = abs(spd - 1.0) > 1e-3 and not c["is_image"]
            src_frames = max(1, int(round(c["frames"] * spd))) if has_spd else c["frames"]
            effects = (
                [{
                    "OTIO_SCHEMA": "LinearTimeWarp.1",
                    "name": "Speed",
                    "effect_name": "LinearTimeWarp",
                    "time_scalar": round(spd, 4),
                    "metadata": {},
                }]
                if has_spd else []
            )
            kmeta = {
                k: c[k]
                for k in ("speed", "speed_ramp", "fx", "motion", "transition", "focus")
                if c.get(k) not in (None, "none")
            }
            v_children.append({
                "OTIO_SCHEMA": "Clip.2",
                "name": c["name"],
                "source_range": _trange(c["in_frame"], src_frames, fps),
                "media_reference": {
                    "OTIO_SCHEMA": "ExternalReference.1",
                    "target_url": c["uri"],
                    "available_range": _trange(0, c["media_dur_frames"], fps),
                },
                "effects": effects,
                "markers": c_markers,
                "metadata": {"kadian": kmeta} if kmeta else {},
            })
        tracks.append({"OTIO_SCHEMA": "Track.1", "name": "V1", "kind": "Video", "children": v_children, "markers": []})

    by_role: dict[str, list[dict]] = {}
    for ac in model["audio_clips"]:
        by_role.setdefault(ac["track"], []).append(ac)
    for role_idx, (role, items) in enumerate(by_role.items()):
        a_children = []
        cur = 0
        for ac in sorted(items, key=lambda x: x["start_frame"]):
            if ac["start_frame"] > cur:
                a_children.append({"OTIO_SCHEMA": "Gap.1", "name": "", "source_range": _trange(0, ac["start_frame"] - cur, fps)})
            c_markers = _otio_markers(model["markers"], fps, ac["start_frame"], ac["frames"]) if (role == "music" and not model["video_clips"]) else []
            aspd = float(ac.get("speed", 1.0))
            has_aspd = abs(aspd - 1.0) > 1e-3
            asrc_frames = max(1, int(round(ac["frames"] * aspd))) if has_aspd else ac["frames"]
            aeffects = (
                [{
                    "OTIO_SCHEMA": "LinearTimeWarp.1",
                    "name": "Speed",
                    "effect_name": "LinearTimeWarp",
                    "time_scalar": round(aspd, 4),
                    "metadata": {},
                }]
                if has_aspd else []
            )
            a_children.append({
                "OTIO_SCHEMA": "Clip.2",
                "name": ac["name"],
                "source_range": _trange(ac["in_frame"], asrc_frames, fps),
                "media_reference": {
                    "OTIO_SCHEMA": "ExternalReference.1",
                    "target_url": ac["uri"],
                    "available_range": _trange(0, ac["media_dur_frames"], fps),
                },
                "effects": aeffects,
                "markers": c_markers,
            })
            cur = ac["end_frame"]
        tracks.append({
            "OTIO_SCHEMA": "Track.1",
            "name": f"A{role_idx + 1} ({role})",
            "kind": "Audio",
            "children": a_children,
            "markers": _otio_markers(model["markers"], fps) if role_idx == 0 else [],
        })

    if model.get("captions"):
        cap_children = []
        cur_f = 0
        for cue in model["captions"]:
            c_start = float(cue.get("start", cue.get("t0", 0.0)))
            c_end = float(cue.get("end", cue.get("t1", c_start + 0.25)))
            s_f = max(cur_f, int(round(c_start * fps)))
            e_f = max(s_f + 1, int(round(c_end * fps)))
            if s_f > cur_f:
                cap_children.append({"OTIO_SCHEMA": "Gap.1", "name": "", "source_range": _trange(0, s_f - cur_f, fps)})
            cap_children.append({
                "OTIO_SCHEMA": "Clip.2",
                "name": cue["text"],
                "source_range": _trange(0, e_f - s_f, fps),
                "metadata": {"kadian": {"text": cue["text"], "start": c_start, "end": c_end}},
            })
            cur_f = e_f
        tracks.append({
            "OTIO_SCHEMA": "Track.1",
            "name": "Captions",
            "kind": "Video",
            "children": cap_children,
            "markers": [],
            "metadata": {"kadian": {"role": "captions"}},
        })

    doc = {
        "OTIO_SCHEMA": "Timeline.1",
        "name": model["title"],
        "global_start_time": _rt(0, fps),
        "tracks": {
            "OTIO_SCHEMA": "Stack.1",
            "name": "tracks",
            "children": tracks,
            "markers": _otio_markers(model["markers"], fps),
        },
        "metadata": {"kadian": {"bpm": model["bpm"], "fps": fps}},
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


def _write_fcpxml(model: dict, out_path: Path) -> None:
    fps = model["fps"]
    num, den, _ = _rational_frame_dur(fps)
    root = ET.Element("fcpxml", {"version": "1.10"})
    res = ET.SubElement(root, "resources")
    ET.SubElement(res, "format", {
        "id": "r1",
        "name": f"FFVideoFormat{model['height']}p{int(round(fps))}",
        "frameDuration": f"{num}/{den}s",
        "width": str(model["width"]),
        "height": str(model["height"]),
    })

    asset_ids: dict[str, str] = {}
    rid = 2
    for c in model["video_clips"]:
        if c["abs_src"] not in asset_ids:
            aid = f"r{rid}"
            rid += 1
            asset_ids[c["abs_src"]] = aid
            a_el = ET.SubElement(res, "asset", {
                "id": aid,
                "name": c["name"],
                "start": "0s",
                "duration": "0s" if c["is_image"] else _fcp_time(c["media_dur_frames"], fps),
                "hasVideo": "1",
                "hasAudio": "0",
                "format": "r1",
            })
            ET.SubElement(a_el, "media-rep", {"kind": "original-media", "src": c["uri"]})
    for ac in model["audio_clips"]:
        if ac["abs_src"] not in asset_ids:
            aid = f"r{rid}"
            rid += 1
            asset_ids[ac["abs_src"]] = aid
            a_el = ET.SubElement(res, "asset", {
                "id": aid,
                "name": ac["name"],
                "start": "0s",
                "duration": _fcp_time(ac["media_dur_frames"], fps),
                "hasVideo": "0",
                "hasAudio": "1",
                "audioSources": "1",
                "audioChannels": str(ac["channels"]),
                "audioRate": str(ac["sr"]),
            })
            ET.SubElement(a_el, "media-rep", {"kind": "original-media", "src": ac["uri"]})

    lib = ET.SubElement(root, "library")
    evt = ET.SubElement(lib, "event", {"name": model["title"]})
    proj = ET.SubElement(evt, "project", {"name": model["title"]})
    seq = ET.SubElement(proj, "sequence", {
        "format": "r1",
        "duration": _fcp_time(model["total_frames"], fps),
        "tcStart": "0s",
        "tcFormat": "NDF",
    })
    spine = ET.SubElement(seq, "spine")

    def _attach_markers(parent_el, clip_start_f: int, clip_in_f: int, clip_dur_f: int):
        for m in model["markers"]:
            rel = m["frame"] - clip_start_f
            if 0 <= rel < clip_dur_f:
                ET.SubElement(parent_el, "marker", {
                    "start": _fcp_time(clip_in_f + rel, fps),
                    "duration": _fcp_time(1, fps),
                    "value": m["name"],
                    "note": m.get("comment") or m["color"],
                })

    if model["video_clips"]:
        first_el = None
        for idx, c in enumerate(model["video_clips"]):
            el = ET.SubElement(spine, "asset-clip", {
                "ref": asset_ids[c["abs_src"]],
                "offset": _fcp_time(c["start_frame"], fps),
                "name": c["name"],
                "start": _fcp_time(c["in_frame"], fps),
                "duration": _fcp_time(c["frames"], fps),
                "format": "r1",
            })
            spd = float(c.get("speed", 1.0))
            if abs(spd - 1.0) > 1e-3 and not c["is_image"]:
                tm = ET.SubElement(el, "timeMap")
                ET.SubElement(tm, "timept", {"time": "0s", "value": _fcp_time(c["in_frame"], fps), "interp": "linear"})
                ET.SubElement(tm, "timept", {
                    "time": _fcp_time(c["frames"], fps),
                    "value": _fcp_time(c["in_frame"] + max(1, int(round(c["frames"] * spd))), fps),
                    "interp": "linear",
                })
            _attach_markers(el, c["start_frame"], c["in_frame"], c["frames"])
            if idx == 0:
                first_el = el
        if first_el is not None:
            for ac in model["audio_clips"]:
                ael = ET.SubElement(first_el, "asset-clip", {
                    "ref": asset_ids[ac["abs_src"]],
                    "lane": "-1",
                    "offset": _fcp_time(ac["start_frame"], fps),
                    "name": ac["name"],
                    "start": _fcp_time(ac["in_frame"], fps),
                    "duration": _fcp_time(ac["frames"], fps),
                })
                aspd = float(ac.get("speed", 1.0))
                if abs(aspd - 1.0) > 1e-3:
                    tm = ET.SubElement(ael, "timeMap")
                    ET.SubElement(tm, "timept", {"time": "0s", "value": _fcp_time(ac["in_frame"], fps), "interp": "linear"})
                    ET.SubElement(tm, "timept", {
                        "time": _fcp_time(ac["frames"], fps),
                        "value": _fcp_time(ac["in_frame"] + max(1, int(round(ac["frames"] * aspd))), fps),
                        "interp": "linear",
                    })
            for idx_c, cue in enumerate(model.get("captions") or []):
                c_start = float(cue.get("start", cue.get("t0", 0.0)))
                c_end = float(cue.get("end", cue.get("t1", c_start + 0.25)))
                c_s = max(0, int(round(c_start * fps)))
                c_d = max(1, int(round((c_end - c_start) * fps)))
                cap_el = ET.SubElement(first_el, "caption", {
                    "lane": "1",
                    "offset": _fcp_time(c_s, fps),
                    "name": cue["text"],
                    "start": "0s",
                    "duration": _fcp_time(c_d, fps),
                })
                txt_el = ET.SubElement(cap_el, "text")
                ET.SubElement(txt_el, "text-style", {"ref": f"ts{idx_c + 1}"}).text = cue["text"]
    else:
        for ac in model["audio_clips"]:
            el = ET.SubElement(spine, "asset-clip", {
                "ref": asset_ids[ac["abs_src"]],
                "offset": _fcp_time(ac["start_frame"], fps),
                "name": ac["name"],
                "start": _fcp_time(ac["in_frame"], fps),
                "duration": _fcp_time(ac["frames"], fps),
            })
            _attach_markers(el, ac["start_frame"], ac["in_frame"], ac["frames"])
        for idx_c, cue in enumerate(model.get("captions") or []):
            c_start = float(cue.get("start", cue.get("t0", 0.0)))
            c_end = float(cue.get("end", cue.get("t1", c_start + 0.25)))
            c_s = max(0, int(round(c_start * fps)))
            c_d = max(1, int(round((c_end - c_start) * fps)))
            cap_el = ET.SubElement(spine, "caption", {
                "offset": _fcp_time(c_s, fps),
                "name": cue["text"],
                "start": "0s",
                "duration": _fcp_time(c_d, fps),
            })
            txt_el = ET.SubElement(cap_el, "text")
            ET.SubElement(txt_el, "text-style", {"ref": f"ts{idx_c + 1}"}).text = cue["text"]

    ET.indent(root, space="  ")
    xml_bytes = ET.tostring(root, encoding="utf-8")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n' + xml_bytes.decode("utf-8") + "\n", encoding="utf-8")


def _write_premiere(model: dict, out_path: Path) -> None:
    fps = model["fps"]
    tb = max(1, int(round(fps)))
    _, _, ntsc = _rational_frame_dur(fps)
    ntsc_str = "TRUE" if ntsc else "FALSE"

    root = ET.Element("xmeml", {"version": "4"})
    seq = ET.SubElement(root, "sequence")
    ET.SubElement(seq, "name").text = model["title"]
    ET.SubElement(seq, "duration").text = str(model["total_frames"])
    rate = ET.SubElement(seq, "rate")
    ET.SubElement(rate, "timebase").text = str(tb)
    ET.SubElement(rate, "ntsc").text = ntsc_str

    media_el = ET.SubElement(seq, "media")
    file_ids: dict[str, str] = {}
    fid_counter = 1

    def _add_file_el(parent, spec: dict, is_video: bool):
        nonlocal fid_counter
        key = spec["abs_src"]
        if key in file_ids:
            ET.SubElement(parent, "file", {"id": file_ids[key]})
            return
        fid = f"file-{fid_counter}"
        fid_counter += 1
        file_ids[key] = fid
        f_el = ET.SubElement(parent, "file", {"id": fid})
        ET.SubElement(f_el, "name").text = Path(spec["src"]).name
        ET.SubElement(f_el, "pathurl").text = spec["uri"]
        r_el = ET.SubElement(f_el, "rate")
        ET.SubElement(r_el, "timebase").text = str(tb)
        ET.SubElement(r_el, "ntsc").text = ntsc_str
        ET.SubElement(f_el, "duration").text = str(spec["media_dur_frames"])
        m_el = ET.SubElement(f_el, "media")
        if is_video:
            v_el = ET.SubElement(m_el, "video")
            sc = ET.SubElement(v_el, "samplecharacteristics")
            ET.SubElement(sc, "width").text = str(spec["width"])
            ET.SubElement(sc, "height").text = str(spec["height"])
        else:
            a_el = ET.SubElement(m_el, "audio")
            ET.SubElement(a_el, "channelcount").text = str(spec["channels"])

    v_el = ET.SubElement(media_el, "video")
    fmt = ET.SubElement(v_el, "format")
    sc = ET.SubElement(fmt, "samplecharacteristics")
    ET.SubElement(sc, "width").text = str(model["width"])
    ET.SubElement(sc, "height").text = str(model["height"])
    v_track = ET.SubElement(v_el, "track")
    for idx, c in enumerate(model["video_clips"]):
        ci = ET.SubElement(v_track, "clipitem", {"id": f"vclip-{idx + 1}"})
        ET.SubElement(ci, "name").text = c["name"]
        ET.SubElement(ci, "duration").text = str(c["media_dur_frames"])
        r = ET.SubElement(ci, "rate")
        ET.SubElement(r, "timebase").text = str(tb)
        ET.SubElement(r, "ntsc").text = ntsc_str
        ET.SubElement(ci, "start").text = str(c["start_frame"])
        ET.SubElement(ci, "end").text = str(c["end_frame"])
        spd = float(c.get("speed", 1.0))
        has_spd = abs(spd - 1.0) > 1e-3 and not c["is_image"]
        src_frames = max(1, int(round(c["frames"] * spd))) if has_spd else c["frames"]
        ET.SubElement(ci, "in").text = str(c["in_frame"])
        ET.SubElement(ci, "out").text = str(c["in_frame"] + src_frames)
        _add_file_el(ci, c, is_video=True)
        if has_spd:
            flt = ET.SubElement(ci, "filter")
            eff = ET.SubElement(flt, "effect")
            ET.SubElement(eff, "name").text = "Time Remap"
            ET.SubElement(eff, "effectid").text = "timeremap"
            ET.SubElement(eff, "effectcategory").text = "motion"
            ET.SubElement(eff, "effecttype").text = "motion"
            ET.SubElement(eff, "mediatype").text = "video"
            prm = ET.SubElement(eff, "parameter")
            ET.SubElement(prm, "name").text = "speed"
            ET.SubElement(prm, "value").text = str(round(spd * 100.0, 2))

    if model.get("captions"):
        cap_track = ET.SubElement(v_el, "track")
        for idx_c, cue in enumerate(model["captions"]):
            c_start = float(cue.get("start", cue.get("t0", 0.0)))
            c_end = float(cue.get("end", cue.get("t1", c_start + 0.25)))
            c_s = max(0, int(round(c_start * fps)))
            c_e = max(c_s + 1, int(round(c_end * fps)))
            gi = ET.SubElement(cap_track, "generatoritem", {"id": f"cap-{idx_c + 1}"})
            ET.SubElement(gi, "name").text = cue["text"]
            ET.SubElement(gi, "duration").text = str(c_e - c_s)
            r = ET.SubElement(gi, "rate")
            ET.SubElement(r, "timebase").text = str(tb)
            ET.SubElement(r, "ntsc").text = ntsc_str
            ET.SubElement(gi, "start").text = str(c_s)
            ET.SubElement(gi, "end").text = str(c_e)
            ET.SubElement(gi, "in").text = "0"
            ET.SubElement(gi, "out").text = str(c_e - c_s)
            eff = ET.SubElement(gi, "effect")
            ET.SubElement(eff, "name").text = "Text"
            ET.SubElement(eff, "effectid").text = "Text"
            ET.SubElement(eff, "effecttype").text = "generator"
            ET.SubElement(eff, "mediatype").text = "video"
            prm = ET.SubElement(eff, "parameter")
            ET.SubElement(prm, "name").text = "str"
            ET.SubElement(prm, "value").text = cue["text"]

    a_el = ET.SubElement(media_el, "audio")
    by_role: dict[str, list[dict]] = {}
    for ac in model["audio_clips"]:
        by_role.setdefault(ac["track"], []).append(ac)
    a_idx = 0
    for role_clips in by_role.values():
        a_track = ET.SubElement(a_el, "track")
        for ac in sorted(role_clips, key=lambda x: x["start_frame"]):
            a_idx += 1
            ci = ET.SubElement(a_track, "clipitem", {"id": f"aclip-{a_idx}"})
            ET.SubElement(ci, "name").text = ac["name"]
            ET.SubElement(ci, "duration").text = str(ac["media_dur_frames"])
            r = ET.SubElement(ci, "rate")
            ET.SubElement(r, "timebase").text = str(tb)
            ET.SubElement(r, "ntsc").text = ntsc_str
            ET.SubElement(ci, "start").text = str(ac["start_frame"])
            ET.SubElement(ci, "end").text = str(ac["end_frame"])
            ET.SubElement(ci, "in").text = str(ac["in_frame"])
            ET.SubElement(ci, "out").text = str(ac["in_frame"] + ac["frames"])
            _add_file_el(ci, ac, is_video=False)

    for m in model["markers"]:
        mk = ET.SubElement(seq, "marker")
        ET.SubElement(mk, "name").text = m["name"]
        ET.SubElement(mk, "comment").text = m.get("comment") or m["color"]
        ET.SubElement(mk, "in").text = str(m["frame"])
        ET.SubElement(mk, "out").text = "-1"
        r, g, b, a = _RGBA_COLORS.get(m["color"], (66, 165, 245, 255))
        col = ET.SubElement(mk, "color")
        ET.SubElement(col, "alpha").text = str(a)
        ET.SubElement(col, "red").text = str(r)
        ET.SubElement(col, "green").text = str(g)
        ET.SubElement(col, "blue").text = str(b)

    ET.indent(root, space="  ")
    xml_bytes = ET.tostring(root, encoding="utf-8")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + xml_bytes.decode("utf-8") + "\n", encoding="utf-8")


def _write_edl(model: dict, out_path: Path) -> None:
    fps = model["fps"]
    lines = [f"TITLE: {model['title']}", "FCM: NON-DROP FRAME", ""]
    idx = 1
    for c in model["video_clips"]:
        src_in = _tc(c["in_frame"], fps)
        src_out = _tc(c["in_frame"] + c["frames"], fps)
        rec_in = _tc(c["start_frame"], fps)
        rec_out = _tc(c["end_frame"], fps)
        lines.append(f"{idx:03d}  AX       V     C        {src_in} {src_out} {rec_in} {rec_out}")
        lines.append(f"* FROM CLIP NAME: {Path(c['src']).name}")
        idx += 1

    for m in model["markers"]:
        tc0 = _tc(m["frame"], fps)
        tc1 = _tc(m["frame"] + 1, fps)
        rcol = _RESOLVE_COLORS.get(m["color"], "ResolveColorBlue")
        lines.append(f"{idx:03d}  001      V     C        {tc0} {tc1} {tc0} {tc1}")
        lines.append(f" |C:{rcol} |M:{m['name']} |D:1")
        idx += 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_jianying(model: dict, out_path: Path) -> None:
    out_dir = out_path
    out_dir.mkdir(parents=True, exist_ok=True)
    us = lambda frames: int(round((frames / model["fps"]) * 1_000_000))  # noqa: E731
    draft_id = str(uuid.uuid4()).upper()
    total_us = us(model["total_frames"])

    mat_videos = []
    mat_audios = []
    mat_texts = []
    v_segments = []
    a_segments = []
    t_segments = []

    for c in model["video_clips"]:
        mid = str(uuid.uuid4()).upper()
        dur_us = us(c["frames"])
        spd = float(c.get("speed", 1.0))
        src_dur_us = max(1, int(round(dur_us * spd))) if (abs(spd - 1.0) > 1e-3 and not c["is_image"]) else dur_us
        mat_videos.append({
            "id": mid,
            "path": c["abs_src"],
            "material_name": Path(c["src"]).name,
            "type": "photo" if c["is_image"] else "video",
            "duration": us(c["media_dur_frames"]),
            "width": c["width"],
            "height": c["height"],
        })
        seg = {
            "id": str(uuid.uuid4()).upper(),
            "material_id": mid,
            "source_timerange": {"start": us(c["in_frame"]), "duration": src_dur_us},
            "target_timerange": {"start": us(c["start_frame"]), "duration": dur_us},
            "speed": round(spd, 4),
            "volume": 0.0,
        }
        for key in ("fx", "motion", "transition", "focus"):
            val = c.get(key)
            if val not in (None, "none"):
                seg[f"kadian_{key}"] = val
        v_segments.append(seg)

    for ac in model["audio_clips"]:
        mid = str(uuid.uuid4()).upper()
        dur_us = us(ac["frames"])
        aspd = float(ac.get("speed", 1.0))
        asrc_dur_us = max(1, int(round(dur_us * aspd))) if abs(aspd - 1.0) > 1e-3 else dur_us
        mat_audios.append({
            "id": mid,
            "path": ac["abs_src"],
            "name": ac["name"],
            "type": "extract_music" if ac["track"] == "music" else ac["track"],
            "duration": us(ac["media_dur_frames"]),
        })
        a_segments.append({
            "id": str(uuid.uuid4()).upper(),
            "material_id": mid,
            "source_timerange": {"start": us(ac["in_frame"]), "duration": asrc_dur_us},
            "target_timerange": {"start": us(ac["start_frame"]), "duration": dur_us},
            "speed": round(aspd, 4),
            "volume": 1.0,
        })

    for cue in model.get("captions") or []:
        tid = str(uuid.uuid4()).upper()
        c_start = float(cue.get("start", cue.get("t0", 0.0)))
        c_end = float(cue.get("end", cue.get("t1", c_start + 0.25)))
        s_us = max(0, int(round(c_start * 1_000_000)))
        d_us = max(1, int(round((c_end - c_start) * 1_000_000)))
        mat_texts.append({"id": tid, "type": "text", "content": cue["text"]})
        t_segments.append({
            "id": str(uuid.uuid4()).upper(),
            "material_id": tid,
            "target_timerange": {"start": s_us, "duration": d_us},
        })

    beat_ms = [int(round(t * 1000)) for t in model["beats"]]
    beat_markers = [
        {
            "id": str(uuid.uuid4()).upper(),
            "time_us": us(m["frame"]),
            "time_ms": int(round(m["t"] * 1000)),
            "name": m["name"],
            "color": m["color"],
            "tier": m["tier"],
        }
        for m in model["markers"]
    ]

    tracks = []
    if v_segments:
        tracks.append({"id": str(uuid.uuid4()).upper(), "type": "video", "segments": v_segments})
    if a_segments:
        tracks.append({"id": str(uuid.uuid4()).upper(), "type": "audio", "segments": a_segments})
    if t_segments:
        tracks.append({"id": str(uuid.uuid4()).upper(), "type": "text", "segments": t_segments})

    content = {
        "id": draft_id,
        "name": model["title"],
        "fps": model["fps"],
        "duration": total_us,
        "canvas_config": {"width": model["width"], "height": model["height"], "ratio": "original"},
        "materials": {
            "videos": mat_videos,
            "audios": mat_audios,
            "texts": mat_texts,
            "beats": [{"id": str(uuid.uuid4()).upper(), "ai_beats": {"beat_speed_infos": [], "beats_path": "", "melody_path": "", "melody_percents": [0.0], "melody_type": 0}, "user_beats": beat_ms}],
        },
        "tracks": tracks,
        "extra_info": {"kadian_bpm": model["bpm"], "beat_markers": beat_markers},
    }
    meta = {
        "draft_id": draft_id,
        "draft_name": model["title"],
        "draft_fold_path": str(out_dir.resolve()),
        "tm_duration": total_us,
    }
    (out_dir / "draft_content.json").write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "draft_meta_info.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "README.txt").write_text(
        tr(
            f"JianYing / CapCut CN draft generated by kadian ({model['title']}, {model['fps']:g} fps, {len(v_segments)} video segments, {len(beat_markers)} beat markers).\n"
            "Copy this folder into your JianYing Drafts directory to fine-tune transitions, subtitles, and speed curves.\n",
            f"此剪映草稿由 kadian 生成（{model['title']}，{model['fps']:g} fps，{len(v_segments)} 段视频，{len(beat_markers)} 个分级节拍标记）。\n"
            "将该文件夹整体复制到剪映「草稿目录（JianyingPro Drafts）」即可继续微调转场、字幕和变速曲线。\n",
        ),
        encoding="utf-8",
    )


def export_timeline(fmt: str, out_path, shots=None, music=None, plan=None, fps: float = 30.0,
                    width: int = 1920, height: int = 1080, title: str | None = None,
                    bpm: float | None = None, meter: int = 4, bar_line: float | None = None,
                    stems=None, marker_tier: int = 2, captions=None) -> dict:
    """Export a shotlist and/or beat-marked music timeline to otio, fcpxml, premiere, edl, or jianying."""
    fmt_l = fmt.strip().lower()
    if fmt_l not in EXPORT_FORMATS:
        raise ExportError(tr(f"Unsupported export format {fmt!r}; choose from {', '.join(EXPORT_FORMATS)}.",
                             f"不支持的导出格式 {fmt!r}；可选 {', '.join(EXPORT_FORMATS)}。"))

    out = Path(out_path)
    asset_dir = out if fmt_l == "jianying" else out.parent
    model = _build_timeline_model(
        shots=shots, music=music, plan=plan, fps=fps, width=width, height=height,
        title=title, bpm=bpm, meter=meter, bar_line=bar_line, stems=stems, marker_tier=marker_tier,
        captions=captions, asset_dir=asset_dir,
    )
    if fmt_l == "otio":
        _write_otio(model, out)
    elif fmt_l == "fcpxml":
        _write_fcpxml(model, out)
    elif fmt_l == "premiere":
        _write_premiere(model, out)
    elif fmt_l == "edl":
        _write_edl(model, out)
    else:
        _write_jianying(model, out)

    return {
        "format": fmt_l,
        "out": str(out),
        "title": model["title"],
        "fps": model["fps"],
        "width": model["width"],
        "height": model["height"],
        "frames": model["total_frames"],
        "duration": model["duration"],
        "video_clips": len(model["video_clips"]),
        "audio_clips": len(model["audio_clips"]),
        "markers": len(model["markers"]),
        "captions": len(model["captions"]),
        "bpm": model["bpm"],
    }


def format_export(res: dict) -> str:
    cap_en = f", {res['captions']} captions" if res.get("captions") else ""
    cap_zh = f"，{res['captions']} 条字幕" if res.get("captions") else ""
    return tr(
        f"exported {res['format']} to {res['out']}: {res['fps']:g} fps, {res['frames']} frames ({res['duration']:.2f}s), "
        f"{res['video_clips']} video clips, {res['audio_clips']} audio clips, {res['markers']} beat markers{cap_en}",
        f"已导出 {res['format']} 到 {res['out']}：{res['fps']:g} 帧/秒，{res['frames']} 帧（{res['duration']:.2f} 秒），"
        f"{res['video_clips']} 个视频片段，{res['audio_clips']} 个音频片段，{res['markers']} 个节拍标记{cap_zh}",
    )
