"""Frame-accurate beat-montage assembly for footage, AI-generated video clips, and still images.

Eliminates the common FFmpeg pitfalls LLMs hit when hand-writing filter_complex chains:
variable frame rates, off-by-one cut rounding, aspect-ratio mismatches, audio offset drift,
and plan-vs-render divergence. Every shot is trimmed to an exact integer frame count on the
output clock and emits a matching `plan.json` from the exact same cut frames.

Supports:
- Anchor-aligned SFX cues (whoosh/impact peak or riser climax end landed on exact beat frames)
- Grid-preserving visual beat FX (`flash`, `flash_black`, `punch`, `whip`)
- Constant speed (`speed: 1.5 | "fit"`) and analytic speed ramps (`ramp_in`, `ramp_out`, `impact`)
- Source clip audio retention (`keep_audio`, `j_cut_ms`, `l_cut_ms`) + voiceover + BGM auto-ducking
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from . import audioedit, captions as captions_mod, media, speech as speech_mod, visual as visual_mod
from .i18n import tr

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
FX_KINDS = ("none", "flash", "flash_black", "punch", "whip")
RAMP_MODES = ("impact", "ramp_in", "ramp_out")
MOTION_KINDS = ("none", "zoom_in", "zoom_out", "pan_left", "pan_right")
TRANSITION_KINDS = ("none", "dissolve", "fadeblack", "fadewhite", "wipeleft", "wiperight", "slideleft", "zoomin")
_XFADE_MAP = {
    "dissolve": "fade",
    "fadeblack": "fadeblack",
    "fadewhite": "fadewhite",
    "wipeleft": "wipeleft",
    "wiperight": "wiperight",
    "slideleft": "slideleft",
    "zoomin": "zoomin",
}


class AssembleError(ValueError):
    pass


def _resolve_path(raw: str, base_dir: Path | None) -> Path:
    p = Path(raw)
    if p.is_file():
        return p
    if base_dir is not None:
        cand = base_dir / raw
        if cand.is_file():
            return cand
    raise AssembleError(tr(f"Shot source file not found: {raw}", f"找不到素材文件：{raw}"))


def _resolve_sfx_src(raw: str, base_dir: Path | None) -> str:
    if audioedit.is_builtin_sfx(raw):
        # Validate name eagerly
        audioedit.synth_builtin_sfx(raw)
        return str(raw).strip().lower()
    return str(_resolve_path(str(raw), base_dir))


def load_spec(path) -> tuple[dict, Path]:
    p = Path(path)
    if not p.is_file():
        raise AssembleError(tr(f"Shotlist file not found: {path}", f"找不到分镜表文件：{path}"))
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise AssembleError(tr(f"{path} is not valid JSON: {e}", f"{path} 不是有效的 JSON：{e}")) from e
    if isinstance(data, list):
        data = {"shots": data}
    if not isinstance(data, dict) or not isinstance(data.get("shots"), list) or not data["shots"]:
        raise AssembleError(tr(f"{path} must contain a non-empty 'shots' list.", f"{path} 必须包含非空的 'shots' 列表。"))
    return data, p.parent


def _parse_ramp(raw) -> tuple[str, float] | None:
    if not raw:
        return None
    if isinstance(raw, str):
        mode = raw.strip().lower()
        strength = 0.45
    elif isinstance(raw, dict):
        mode = str(raw.get("mode") or "impact").strip().lower()
        strength = float(raw.get("strength", 0.45))
    else:
        raise AssembleError(tr(f"Invalid speed_ramp: {raw!r}", f"无效的 speed_ramp：{raw!r}"))
    if mode not in RAMP_MODES:
        raise AssembleError(tr(f"speed_ramp mode must be one of {', '.join(RAMP_MODES)}, not {mode!r}.",
                               f"speed_ramp 模式只能是 {', '.join(RAMP_MODES)}，不是 {mode!r}。"))
    strength = max(0.05, min(0.75, strength))
    return mode, strength


def _ramp_expr(mode: str, alpha: float, u_s: float, d_s: float) -> str:
    ratio = d_s / max(1e-6, u_s)
    if mode == "ramp_in":
        return f"({ratio:.6f})*(T-({alpha:.6f}*{u_s:.6f}/PI)*sin(PI*T/{u_s:.6f}))/TB"
    if mode == "ramp_out":
        return f"({ratio:.6f})*(T+({alpha:.6f}*{u_s:.6f}/PI)*sin(PI*T/{u_s:.6f}))/TB"
    return f"({ratio:.6f})*(T-({alpha:.6f}*{u_s:.6f}/(2*PI))*sin(2*PI*T/{u_s:.6f}))/TB"


def _parse_focus(shot: dict, src_path: Path, is_image: bool) -> tuple[float, float]:
    raw_focus = shot.get("focus")
    if isinstance(raw_focus, (list, tuple)) and len(raw_focus) >= 2:
        fx = max(0.0, min(1.0, float(raw_focus[0])))
        fy = max(0.0, min(1.0, float(raw_focus[1])))
        return fx, fy
    crop = str(shot.get("crop") or "").strip().lower()
    if crop == "left":
        return 0.2, 0.5
    if crop == "right":
        return 0.8, 0.5
    if crop == "top":
        return 0.5, 0.25
    if crop == "bottom":
        return 0.5, 0.75
    if crop == "auto":
        if is_image:
            im = media.grab_frames(src_path, [0], 30.0, width=96)[0]
            fxy = visual_mod._image_focus(im)
            return float(fxy[0]), float(fxy[1])
        info_c = visual_mod.inspect_clip(src_path)
        segs = info_c.get("segments") or []
        if segs and segs[0].get("focus"):
            return float(segs[0]["focus"][0]), float(segs[0]["focus"][1])
    return 0.5, 0.5


def _fx_filter(fx: str, w: int, h: int, fps: float, n_frames: int) -> str:
    if fx == "none":
        return ""
    if fx == "flash":
        return ",eq=brightness='if(lt(n\\,3)\\,0.55*(1-n/3)\\,0)':eval=frame"
    if fx == "flash_black":
        return ",eq=brightness='if(lt(n\\,3)\\,-0.45*(1-n/3)\\,0)':eval=frame"
    if fx == "punch":
        return (
            f",zoompan=z='1+0.09*max(0\\,1-on/6)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            f":d=1:s={w}x{h}:fps={fps:g},trim=start_frame=0:end_frame={n_frames},setpts=PTS-STARTPTS"
        )
    if fx == "whip":
        bx1 = max(1, min(12, w // 8))
        bx2 = max(1, min(5, w // 16))
        return f",avgblur=sizeX={bx1}:sizeY=1:enable='lt(n\\,2)',avgblur=sizeX={bx2}:sizeY=1:enable='eq(n\\,2)'"
    raise AssembleError(tr(f"Unknown fx {fx!r}; expected one of {', '.join(FX_KINDS)}.",
                           f"不支持的特效 {fx!r}；可选 {', '.join(FX_KINDS)}。"))


def _motion_filter(motion: str, w: int, h: int, fps: float, req_frames: int, is_image: bool) -> str:
    if motion == "none":
        return ""
    denom = max(1, req_frames - 1)
    d_param = req_frames if is_image else 1
    if motion == "zoom_in":
        z_expr = f"1+0.12*on/{denom}"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion == "zoom_out":
        z_expr = f"1.12-0.12*on/{denom}"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion == "pan_left":
        z_expr = "1.12"
        x_expr = f"(iw-iw/zoom)*(1-on/{denom})"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion == "pan_right":
        z_expr = "1.12"
        x_expr = f"(iw-iw/zoom)*(on/{denom})"
        y_expr = "ih/2-(ih/zoom/2)"
    else:
        raise AssembleError(tr(f"Unknown motion {motion!r}; expected one of {', '.join(MOTION_KINDS)}.",
                               f"不支持的运镜 {motion!r}；可选 {', '.join(MOTION_KINDS)}。"))
    return (
        f",zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={d_param}:s={w}x{h}:fps={fps:g}"
        f",trim=start_frame=0:end_frame={req_frames},setpts=PTS-STARTPTS"
    )


def _ass_escape(path: Path) -> str:
    return str(path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def assemble(spec, out_path, music=None, music_offset: float | None = None, fps: float | None = None,
             width: int | None = None, height: int | None = None, fit: str | None = None,
             plan_out=None, base_dir: Path | None = None, voiceover=None, speech=None,
             duck_db: float | None = None, lead_ms: float | None = None, lead_frames: int | None = None,
             draft: bool = False, target_lufs: float | None = None, auto_balance: bool = False,
             captions=None) -> dict:
    """Assemble video/image shots to exact beat frames with FX, transitions, motion, focus framing, SFX, LUFS, and captions."""
    if isinstance(spec, (str, bytes)) or hasattr(spec, "__fspath__"):
        data, base_dir = load_spec(spec)
    else:
        data = dict(spec)
    shots = data.get("shots") or []
    if not shots:
        raise AssembleError(tr("Shot list is empty.", "分镜列表为空。"))

    fps = float(fps or data.get("fps") or 30.0)
    fit_mode = (fit or data.get("fit") or "cover").lower()
    if fit_mode not in ("cover", "contain"):
        raise AssembleError(tr(f"fit must be 'cover' or 'contain', not {fit_mode!r}.", f"fit 只能是 'cover' 或 'contain'，不是 {fit_mode!r}。"))

    if lead_ms is not None:
        eff_lead_ms = float(lead_ms)
    elif lead_frames is not None:
        eff_lead_ms = float(lead_frames) / fps * 1000.0
    elif data.get("lead_ms") is not None:
        eff_lead_ms = float(data["lead_ms"])
    elif data.get("lead_frames") is not None:
        eff_lead_ms = float(data["lead_frames"]) / fps * 1000.0
    else:
        eff_lead_ms = 0.0

    resolved = []
    for idx, s in enumerate(shots):
        if not isinstance(s, dict) or not s.get("src"):
            raise AssembleError(tr(f"Shot #{idx + 1} is missing 'src'.", f"第 {idx + 1} 个镜头缺少 'src'。"))
        src_path = _resolve_path(str(s["src"]), base_dir)
        is_image = src_path.suffix.lower() in IMAGE_EXTS
        info = media.probe(src_path)
        if info["video"] is None:
            raise AssembleError(tr(f"Shot #{idx + 1} ({src_path}) has no video/image stream.", f"第 {idx + 1} 个镜头（{src_path}）里没有画面。"))
        resolved.append((s, src_path, is_image, info))

    first_v = resolved[0][3]["video"]
    w = int(width or data.get("width") or first_v["width"] or 1280)
    h = int(height or data.get("height") or first_v["height"] or 720)
    w = max(2, w // 2 * 2)
    h = max(2, h // 2 * 2)

    if draft and max(w, h) > 640:
        scale_d = 640.0 / float(max(w, h))
        w = max(64, int(round(w * scale_d / 2)) * 2)
        h = max(64, int(round(h * scale_d / 2)) * 2)

    music_path = music or data.get("music")
    if music_path:
        music_path = _resolve_path(str(music_path), base_dir)
    m_off = float(music_offset if music_offset is not None else data.get("music_offset", 0.0))
    music_gain = float(data.get("music_gain", 1.0))

    raw_vo = voiceover if voiceover is not None else data.get("voiceover")
    vo_spec = None
    if raw_vo:
        if isinstance(raw_vo, (str, bytes)) or hasattr(raw_vo, "__fspath__"):
            vo_spec = {"src": str(_resolve_path(str(raw_vo), base_dir)), "offset": 0.0, "gain": 1.0}
        elif isinstance(raw_vo, dict) and raw_vo.get("src"):
            vo_spec = {
                "src": str(_resolve_path(str(raw_vo["src"]), base_dir)),
                "offset": float(raw_vo.get("offset", 0.0)),
                "gain": float(raw_vo.get("gain", 1.0)),
            }

    raw_speech = speech if speech is not None else data.get("speech")
    speech_spans = None
    sp_path = None
    if raw_speech:
        sp_path = _resolve_path(str(raw_speech), base_dir)
        speech_spans = speech_mod.speech_spans(speech_mod.load(sp_path))

    eff_duck_db = duck_db if duck_db is not None else data.get("duck_db")
    if eff_duck_db is not None and eff_duck_db is not False:
        eff_duck_db = float(eff_duck_db)

    eff_target_lufs = target_lufs if target_lufs is not None else data.get("target_lufs")
    if eff_target_lufs is not None:
        eff_target_lufs = float(eff_target_lufs)
    eff_auto_balance = bool(auto_balance or data.get("auto_balance", False))

    sfx_cues: list[dict] = []
    for raw_sfx in data.get("sfx") or []:
        if isinstance(raw_sfx, dict) and raw_sfx.get("src") and raw_sfx.get("at") is not None:
            cue = dict(raw_sfx)
            cue["src"] = _resolve_sfx_src(str(raw_sfx["src"]), base_dir)
            sfx_cues.append(cue)

    # First pass: compute base boundaries & transitions
    raw_bounds = []
    cursor = 0
    for idx, (s, src_path, is_image, info) in enumerate(resolved):
        start_f = cursor
        start_t = start_f / fps
        if s.get("until_frame") is not None:
            end_f = int(s["until_frame"])
        elif s.get("until") is not None:
            end_f = int(round(float(s["until"]) * fps))
        elif s.get("frames") is not None:
            end_f = start_f + int(s["frames"])
        elif s.get("duration") is not None:
            end_f = int(round((start_t + float(s["duration"])) * fps))
        else:
            raise AssembleError(tr(
                f"Shot #{idx + 1} ({src_path.name}) needs 'until', 'until_frame', 'duration', or 'frames'.",
                f"第 {idx + 1} 个镜头（{src_path.name}）需要指定 'until'、'until_frame'、'duration' 或 'frames'。",
            ))
        n_frames = end_f - start_f
        if n_frames < 1:
            raise AssembleError(tr(
                f"Shot #{idx + 1} ({src_path.name}) has non-positive length ({start_f} -> {end_f}).",
                f"第 {idx + 1} 个镜头（{src_path.name}）长度无效（{start_f} -> {end_f}）。",
            ))
        raw_bounds.append((start_f, end_f, n_frames))
        cursor = end_f

    trans_list: list[tuple[str, int]] = []
    for idx, (s, _, _, _) in enumerate(resolved):
        tr_kind = str(s.get("transition") or "none").strip().lower()
        if tr_kind not in TRANSITION_KINDS:
            raise AssembleError(tr(
                f"Shot #{idx + 1}: unknown transition {tr_kind!r}; expected one of {', '.join(TRANSITION_KINDS)}.",
                f"第 {idx + 1} 个镜头：未知转场 {tr_kind!r}；可选 {', '.join(TRANSITION_KINDS)}。",
            ))
        if idx == 0 or tr_kind == "none":
            trans_list.append(("none", 0))
            continue
        prev_n = raw_bounds[idx - 1][2]
        cur_n = raw_bounds[idx][2]
        req_f = int(s["transition_frames"]) if s.get("transition_frames") is not None else int(round(float(s.get("transition_ms", 200.0)) / 1000.0 * fps))
        max_half = min(prev_n - 1, cur_n - 1)
        half = min(req_f // 2, max_half)
        if half < 1:
            trans_list.append(("none", 0))
        else:
            trans_list.append((tr_kind, 2 * half))

    timeline = []
    plan_moments = []
    clip_tracks = []
    for idx, (s, src_path, is_image, info) in enumerate(resolved):
        start_f, end_f, n_frames = raw_bounds[idx]
        start_t = start_f / fps
        out_dur_s = n_frames / fps

        fx = str(s.get("fx") or "none").strip().lower()
        if fx not in FX_KINDS:
            raise AssembleError(tr(f"Shot #{idx + 1}: unknown fx {fx!r}.", f"第 {idx + 1} 个镜头：未知特效 {fx!r}。"))

        motion = str(s.get("motion") or "none").strip().lower()
        if motion not in MOTION_KINDS:
            raise AssembleError(tr(f"Shot #{idx + 1}: unknown motion {motion!r}.", f"第 {idx + 1} 个镜头：未知运镜 {motion!r}。"))

        ramp = _parse_ramp(s.get("speed_ramp"))
        focus_xy = _parse_focus(s, src_path, is_image)

        align_src = s.get("align_source_t")
        align_vid = s.get("align_video_t")
        if align_src is not None and align_vid is not None:
            in_t = max(0.0, float(align_src) - (float(align_vid) - start_t))
        else:
            in_t = max(0.0, float(s.get("in", s.get("start", 0.0))))
        in_f = int(round(in_t * fps))

        raw_speed = s.get("speed")
        if raw_speed is None:
            eff_speed = 1.0
        elif isinstance(raw_speed, str) and raw_speed.strip().lower() == "fit":
            src_end = s.get("out", s.get("source_end"))
            if src_end is not None:
                src_span_s = float(src_end) - in_t
            elif info["duration"]:
                src_span_s = float(info["duration"]) - in_t
            else:
                src_span_s = out_dur_s
            if src_span_s <= 0.05:
                raise AssembleError(tr(
                    f"Shot #{idx + 1} ({src_path.name}) has invalid source span for speed='fit'.",
                    f"第 {idx + 1} 个镜头（{src_path.name}）可用于 speed='fit' 的素材时长无效。",
                ))
            eff_speed = max(0.25, min(4.0, src_span_s / out_dur_s))
        else:
            eff_speed = float(raw_speed)
            if eff_speed <= 0:
                raise AssembleError(tr(f"Shot #{idx + 1}: speed must be positive.", f"第 {idx + 1} 个镜头：speed 必须大于 0。"))

        loop = bool(s.get("loop", False))
        src_frames = max(1, int(round(n_frames * eff_speed)))
        if not is_image and not loop:
            clip_dur = info["duration"] or 0.0
            need_end = (in_f + src_frames) / fps
            if clip_dur > 0 and need_end > clip_dur + 0.15:
                raise AssembleError(tr(
                    f"Shot #{idx + 1} ({src_path.name}) needs {need_end:.2f}s (in={in_t:.2f}s + {src_frames / fps:.2f}s), but clip is only {clip_dur:.2f}s. Shorten the shot, move 'in' earlier, or set loop=true.",
                    f"第 {idx + 1} 个镜头（{src_path.name}）需要到 {need_end:.2f} 秒（起点 {in_t:.2f} 秒 + 时长 {src_frames / fps:.2f} 秒），但素材只有 {clip_dur:.2f} 秒。请缩短镜头、提前 in，或设 loop=true。",
                ))

        shot_sfx = s.get("sfx")
        if shot_sfx:
            if isinstance(shot_sfx, (str, bytes)) or hasattr(shot_sfx, "__fspath__"):
                sfx_cues.append({"src": _resolve_sfx_src(str(shot_sfx), base_dir), "at": start_t, "gain": 0.8})
            elif isinstance(shot_sfx, dict) and shot_sfx.get("src"):
                cue = dict(shot_sfx)
                cue["src"] = _resolve_sfx_src(str(shot_sfx["src"]), base_dir)
                if cue.get("at") is None:
                    cue["at"] = start_t + float(cue.pop("offset_ms", 0.0)) / 1000.0
                sfx_cues.append(cue)

        if not is_image and bool(s.get("keep_audio", False)):
            clip_tracks.append({
                "src": str(src_path),
                "src_in": in_t,
                "timeline_start": start_t,
                "timeline_dur": out_dur_s,
                "j_cut_ms": float(s.get("j_cut_ms", 0.0)),
                "l_cut_ms": float(s.get("l_cut_ms", 0.0)),
                "gain": float(s.get("audio_gain", 1.0)),
                "duck": bool(s.get("duck", False)),
                "speed": eff_speed,
            })

        name = str(s.get("name") or src_path.stem)
        weight = float(s.get("weight", 1.0))
        tr_kind, tr_f = trans_list[idx]
        if idx > 0:
            mom_kind = "hit" if tr_f > 0 else "cut"
            mom = {"frame": start_f, "t": round(start_t, 4), "name": name, "kind": mom_kind, "weight": weight}
            if tr_f > 0:
                mom["transition"] = tr_kind
            plan_moments.append(mom)
        if align_src is not None and align_vid is not None:
            av_f = int(round(float(align_vid) * fps))
            if start_f + 1 < av_f < end_f - 1:
                plan_moments.append({"frame": av_f, "t": round(av_f / fps, 4), "name": f"{name} (peak)", "kind": "hit", "weight": weight})

        extra_head = tr_f // 2
        extra_tail = (trans_list[idx + 1][1] // 2) if idx + 1 < len(trans_list) else 0
        timeline.append({
            "index": idx, "src": str(src_path), "is_image": is_image, "loop": loop,
            "name": name, "start_frame": start_f, "end_frame": end_f, "frames": n_frames,
            "req_frames": n_frames + extra_head + extra_tail,
            "extra_head": extra_head, "extra_tail": extra_tail,
            "transition": tr_kind, "transition_frames": tr_f,
            "start_t": round(start_t, 4), "end_t": round(end_f / fps, 4),
            "in_frame": in_f, "in_t": round(in_f / fps, 4),
            "fx": fx, "motion": motion, "focus": [round(focus_xy[0], 3), round(focus_xy[1], 3)],
            "speed": round(eff_speed, 4), "speed_ramp": ramp[0] if ramp else None,
        })

    total_frames = cursor
    total_dur = total_frames / fps
    any_transition = any(item["transition_frames"] > 0 for item in timeline)

    # Resolve optional captions burn-in
    raw_cap = captions if captions is not None else data.get("captions")
    cap_ass_path: Path | None = None
    tmp_ass_path: Path | None = None
    if raw_cap:
        if not media.has_filter("ass"):
            raise AssembleError(tr(
                "Burning in captions needs an FFmpeg built with libass (the `ass` filter), and this one has none. "
                "On macOS: `brew install ffmpeg-full`. Or leave captions out and add the .ass file in your editor.",
                "烧录字幕需要带 libass（`ass` 滤镜）的 FFmpeg，当前这个没有。"
                "macOS 可执行 `brew install ffmpeg-full`；或者不烧录，把 .ass 文件导入剪辑软件。",
            ))
        cap_style = "bold"
        cap_color = "#FFD54F"
        cap_snap_ms = 60.0
        cap_max_words = 4
        if isinstance(raw_cap, dict):
            cap_src_raw = raw_cap.get("src") or raw_speech
            cap_style = str(raw_cap.get("style") or "bold")
            cap_color = str(raw_cap.get("highlight_color") or raw_cap.get("color") or "#FFD54F")
            cap_snap_ms = float(raw_cap.get("snap_ms", 60.0))
            cap_max_words = int(raw_cap.get("max_words", 4))
        elif raw_cap is True:
            cap_src_raw = raw_speech
        else:
            cap_src_raw = raw_cap
        if not cap_src_raw:
            raise AssembleError(tr("Captions requested without a subtitle/speech path.", "启用烧录字幕时缺少字幕/语音文件路径。"))
        cap_src_p = _resolve_path(str(cap_src_raw), base_dir)
        if cap_src_p.suffix.lower() == ".ass":
            cap_ass_path = cap_src_p
        else:
            cap_data = captions_mod.build_captions(
                cap_src_p, music=music_path, max_words=cap_max_words, snap_ms=cap_snap_ms,
                style=cap_style, width=w, height=h, highlight_color=cap_color, fps=fps,
            )
            tf_ass = tempfile.NamedTemporaryFile(prefix="kadian-cap-", suffix=".ass", delete=False)
            tf_ass.close()
            tmp_ass_path = Path(tf_ass.name)
            captions_mod.write_ass(cap_data, tmp_ass_path)
            cap_ass_path = tmp_ass_path

    # Build FFmpeg command + filter_complex
    cmd = [media._tool("ffmpeg"), "-nostdin", "-y", "-v", "error"]
    filter_lines = []
    v_labels = []

    for idx, item in enumerate(timeline):
        req_f = item["req_frames"]
        ex_h = item["extra_head"]
        ex_t = item["extra_tail"]
        ramp_val = _parse_ramp(shots[idx].get("speed_ramp"))
        spd = item["speed"]
        fx_c, fy_c = item["focus"]
        if fit_mode == "cover":
            scale_vf = (
                f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={w}:{h}:x='max(0\\,min(iw-{w}\\,iw*{fx_c:.4f}-{w}/2))':y='max(0\\,min(ih-{h}\\,ih*{fy_c:.4f}-{h}/2))',setsar=1"
            )
            scale_2x = (
                f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={w * 2}:{h * 2}:x='max(0\\,min(iw-{w * 2}\\,iw*{fx_c:.4f}-{w}))':y='max(0\\,min(ih-{h * 2}\\,ih*{fy_c:.4f}-{h}))',setsar=1"
            )
        else:
            scale_vf = f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1"
            scale_2x = f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=decrease:flags=lanczos,pad={w * 2}:{h * 2}:(ow-iw)/2:(oh-ih)/2:black,setsar=1"

        if item["is_image"]:
            if item["motion"] != "none":
                cmd += ["-i", item["src"]]
                mot_vf = _motion_filter(item["motion"], w, h, fps, req_f, is_image=True)
                fx_vf = _fx_filter(item["fx"], w, h, fps, req_f)
                lbl = f"v{idx}"
                tb_vf = ",settb=1/30000" if any_transition else ""
                filter_lines.append(f"[{idx}:v]{scale_2x}{mot_vf}{fx_vf}{tb_vf},format=yuv420p[{lbl}]")
                v_labels.append(f"[{lbl}]")
                continue
            cmd += ["-loop", "1", "-t", f"{(req_f + 2) / fps:.4f}", "-i", item["src"]]
            trim_vf = f"fps=fps={fps:g},trim=start_frame=0:end_frame={req_f},setpts=PTS-STARTPTS"
        else:
            if item["loop"]:
                cmd += ["-stream_loop", "-1"]
            cmd += ["-i", item["src"]]
            in_f = item["in_frame"]
            in_f_eff = max(0, in_f - ex_h)
            pad_start_f = ex_h - (in_f - in_f_eff)
            core_out_f = max(1, req_f - pad_start_f)
            src_f = max(1, int(round(core_out_f * spd)))
            pad_tail_s = (ex_t / fps + 0.25) if (ex_t > 0 or ramp_val is not None or abs(spd - 1.0) > 1e-4) else 0.0
            pad_pre = f"tpad=start_mode=clone:start_duration={pad_start_f / fps:.6f}," if pad_start_f > 0 else ""

            if ramp_val is not None:
                rmode, alpha = ramp_val
                u_s = src_f / fps
                d_s = core_out_f / fps
                expr = _ramp_expr(rmode, alpha, u_s, d_s)
                trim_vf = (
                    f"fps=fps={fps:g},trim=start_frame={in_f_eff}:end_frame={in_f_eff + src_f},setpts=PTS-STARTPTS,"
                    f"setpts='{expr}',{pad_pre}tpad=stop_mode=clone:stop_duration={max(0.2, pad_tail_s):.4f},"
                    f"fps=fps={fps:g},trim=start_frame=0:end_frame={req_f},setpts=PTS-STARTPTS"
                )
            elif abs(spd - 1.0) > 1e-4:
                trim_vf = (
                    f"fps=fps={fps:g},trim=start_frame={in_f_eff}:end_frame={in_f_eff + src_f},"
                    f"setpts=(PTS-STARTPTS)/{spd:.6f},{pad_pre}tpad=stop_mode=clone:stop_duration={max(0.2, pad_tail_s):.4f},"
                    f"fps=fps={fps:g},trim=start_frame=0:end_frame={req_f},setpts=PTS-STARTPTS"
                )
            elif pad_start_f > 0 or ex_t > 0:
                trim_vf = (
                    f"fps=fps={fps:g},trim=start_frame={in_f_eff}:end_frame={in_f_eff + src_f},setpts=PTS-STARTPTS,"
                    f"{pad_pre}tpad=stop_mode=clone:stop_duration={max(0.2, pad_tail_s):.4f},"
                    f"fps=fps={fps:g},trim=start_frame=0:end_frame={req_f},setpts=PTS-STARTPTS"
                )
            else:
                trim_vf = f"fps=fps={fps:g},trim=start_frame={in_f}:end_frame={in_f + req_f},setpts=PTS-STARTPTS"

        mot_vf = _motion_filter(item["motion"], w, h, fps, req_f, is_image=False)
        fx_vf = _fx_filter(item["fx"], w, h, fps, req_f)
        lbl = f"v{idx}"
        tb_vf = ",settb=1/30000" if any_transition else ""
        filter_lines.append(f"[{idx}:v]{trim_vf},{scale_vf}{mot_vf}{fx_vf}{tb_vf},format=yuv420p[{lbl}]")
        v_labels.append(f"[{lbl}]")

    if len(v_labels) == 1:
        filter_lines.append(f"{v_labels[0]}copy[vraw]")
    elif not any_transition:
        filter_lines.append("".join(v_labels) + f"concat=n={len(v_labels)}:v=1:a=0[vraw]")
    else:
        acc_lbl = v_labels[0].strip("[]")
        for idx in range(1, len(timeline)):
            item = timeline[idx]
            nxt_lbl = v_labels[idx].strip("[]")
            out_lbl = f"x{idx}"
            tr_f = item["transition_frames"]
            if tr_f > 0:
                half = tr_f // 2
                xf = _XFADE_MAP[item["transition"]]
                dur_s = tr_f / fps
                off_s = (item["start_frame"] - half) / fps
                filter_lines.append(
                    f"[{acc_lbl}][{nxt_lbl}]xfade=transition={xf}:duration={dur_s:.6f}:offset={off_s:.6f},settb=1/30000[{out_lbl}]"
                )
            else:
                filter_lines.append(f"[{acc_lbl}][{nxt_lbl}]concat=n=2:v=1:a=0,settb=1/30000[{out_lbl}]")
            acc_lbl = out_lbl
        filter_lines.append(
            f"[{acc_lbl}]fps=fps={fps:g},trim=start_frame=0:end_frame={total_frames},setpts=PTS-STARTPTS,format=yuv420p[vraw]"
        )

    if cap_ass_path is not None:
        filter_lines.append(f"[vraw]ass='{_ass_escape(cap_ass_path)}',format=yuv420p[vout]")
    else:
        filter_lines.append("[vraw]copy[vout]")

    use_bed = (
        bool(sfx_cues)
        or vo_spec is not None
        or bool(clip_tracks)
        or (eff_duck_db is not None and eff_duck_db is not False)
        or abs(music_gain - 1.0) > 1e-6
        or speech_spans is not None
        or eff_target_lufs is not None
        or eff_auto_balance
    )

    tmp_mix_wav = None
    audio_mix_meta: dict = {"sfx_placed": [], "ducking": None, "loudness": None}
    a_map = None
    a_input_idx = None

    if use_bed and (music_path is not None or vo_spec is not None or clip_tracks or sfx_cues):
        mix_y, audio_mix_meta = audioedit.mix_audio_bed(
            total_dur, sr=audioedit.SR,
            music=music_path, music_offset=m_off, music_gain=music_gain,
            voiceover=vo_spec, clip_tracks=clip_tracks, sfx_cues=sfx_cues,
            speech_spans=speech_spans, duck_db=eff_duck_db,
            target_lufs=eff_target_lufs, auto_balance=eff_auto_balance,
        )
        tw = tempfile.NamedTemporaryFile(prefix="kadian-mix-", suffix=".wav", delete=False)
        tw.close()
        tmp_mix_wav = Path(tw.name)
        media.write_wav(tmp_mix_wav, mix_y, audioedit.SR)
        a_input_idx = len(timeline)
        cmd += ["-i", str(tmp_mix_wav)]
    elif music_path is not None:
        a_idx = len(timeline)
        cmd += ["-i", str(music_path)]
        af_parts = []
        if m_off < 0:
            af_parts.append(f"atrim=start={abs(m_off):.6f},asetpts=PTS-STARTPTS")
        elif m_off > 0:
            ms = int(round(m_off * 1000))
            af_parts.append(f"adelay={ms}:all=1")
        af_parts.append(f"atrim=duration={total_dur:.6f},asetpts=PTS-STARTPTS")
        filter_lines.append(f"[{a_idx}:a]" + ",".join(af_parts) + "[aout]")
        a_map = "[aout]"

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    graph = ";".join(filter_lines)
    script_path = None
    err_file = media.stderr_file()
    try:
        if len(graph) <= 20000:
            cmd += ["-filter_complex", graph]
        else:
            sf = tempfile.NamedTemporaryFile(prefix="kadian-asm-", suffix=".txt", mode="w", encoding="utf-8", delete=False)
            sf.write(graph)
            sf.close()
            script_path = Path(sf.name)
            cmd += ["-/filter_complex", sf.name]
        cmd += ["-map", "[vout]"]
        if a_input_idx is not None:
            cmd += ["-map", f"{a_input_idx}:a", *media.aac_args("192k")]
        elif a_map:
            cmd += ["-map", a_map, *media.aac_args("192k")]
        preset = "ultrafast" if draft else "veryfast"
        crf = "28" if draft else "18"
        cmd += ["-filter_threads", "1", "-filter_complex_threads", "1", "-threads", "1", "-c:v", "libx264",
                "-x264-params", "threads=1:lookahead-threads=1", "-preset", preset, "-crf", crf,
                "-pix_fmt", "yuv420p", "-r", f"{fps:g}", "-movflags", "+faststart", str(out)]
        proc = subprocess.run(cmd, stderr=err_file, stdin=subprocess.DEVNULL)
        err = media.stderr_text(err_file)
    finally:
        err_file.close()
        if script_path is not None:
            script_path.unlink(missing_ok=True)
        if tmp_mix_wav is not None:
            tmp_mix_wav.unlink(missing_ok=True)
        if tmp_ass_path is not None:
            tmp_ass_path.unlink(missing_ok=True)
    if proc.returncode != 0:
        raise media.MediaError(err or "ffmpeg assemble failed")

    plan_moments.sort(key=lambda m: m["t"])
    plan_obj: dict = {"fps": fps, "moments": plan_moments}
    if abs(eff_lead_ms) > 1e-6:
        plan_obj["lead_ms"] = round(eff_lead_ms, 2)
    if plan_out:
        pout = Path(plan_out)
        pout.parent.mkdir(parents=True, exist_ok=True)
        pout.write_text(json.dumps(plan_obj, ensure_ascii=False, indent=1), encoding="utf-8")

    return {
        "out": str(out),
        "plan_out": str(plan_out) if plan_out else None,
        "fps": fps,
        "width": w,
        "height": h,
        "draft": bool(draft),
        "frames": total_frames,
        "duration": round(total_dur, 4),
        "lead_ms": round(eff_lead_ms, 2),
        "captions_burned": str(cap_ass_path) if cap_ass_path else None,
        "shots": timeline,
        "plan_moments": len(plan_moments),
        "sfx_placed": audio_mix_meta.get("sfx_placed", []),
        "audio_mix": audio_mix_meta,
    }


def format_assemble(res: dict) -> str:
    draft_tag = tr(" [DRAFT]", " [草稿代理]") if res.get("draft") else ""
    lines = [
        tr(
            f"wrote {res['out']}{draft_tag}: {res['fps']:g} fps, {res['frames']} frames ({res['duration']:.2f}s), {res['width']}x{res['height']}, {len(res['shots'])} shots",
            f"已写入 {res['out']}{draft_tag}：{res['fps']:g} 帧/秒，{res['frames']} 帧（{res['duration']:.2f} 秒），{res['width']}x{res['height']}，共 {len(res['shots'])} 个镜头",
        )
    ]
    for s in res["shots"]:
        extras = []
        if s.get("transition") and s["transition"] != "none":
            extras.append(f"tr={s['transition']}")
        if s.get("motion") and s["motion"] != "none":
            extras.append(f"motion={s['motion']}")
        if s.get("fx") and s["fx"] != "none":
            extras.append(f"fx={s['fx']}")
        if s.get("speed_ramp"):
            extras.append(f"ramp={s['speed_ramp']}")
        elif abs(s.get("speed", 1.0) - 1.0) > 1e-3:
            extras.append(f"speed={s['speed']:g}x")
        tag = f"  [{', '.join(extras)}]" if extras else ""
        lines.append(f"  f{s['start_frame']:<5d}-f{s['end_frame']:<5d} ({s['start_t']:6.3f}-{s['end_t']:6.3f}s)  {s['name']}  <- {Path(s['src']).name} @ {s['in_t']:.2f}s{tag}")
    if res.get("sfx_placed"):
        lines.append(tr(f"placed {len(res['sfx_placed'])} anchor-aligned SFX cues", f"已对齐混入 {len(res['sfx_placed'])} 条卡点音效"))
    if res.get("audio_mix", {}).get("ducking"):
        dk = res["audio_mix"]["ducking"]
        lines.append(tr(f"BGM auto-ducking active ({dk['duck_db']:g} dB)", f"已启用人声自动闪避（BGM 压低 {dk['duck_db']:g} dB）"))
    if res.get("audio_mix", {}).get("loudness"):
        ld = res["audio_mix"]["loudness"]
        lines.append(tr(
            f"loudness balanced: {ld['before_lufs']:.1f} -> {ld['after_lufs']:.1f} LUFS (peak {ld['peak_dbfs']:.1f} dBFS)",
            f"响度配平：{ld['before_lufs']:.1f} -> {ld['after_lufs']:.1f} LUFS（峰值 {ld['peak_dbfs']:.1f} dBFS）",
        ))
    if res.get("captions_burned"):
        lines.append(tr("burned beat-synced captions overlay", "已烧录卡点字幕层"))
    if res["plan_out"]:
        lines.append(tr(
            f"wrote matching plan to {res['plan_out']} ({res['plan_moments']} moments)",
            f"已同步写出计划文件 {res['plan_out']}（{res['plan_moments']} 个卡点）",
        ))
    return "\n".join(lines)
