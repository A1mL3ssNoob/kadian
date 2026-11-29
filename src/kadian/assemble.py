"""Frame-accurate beat-montage assembly for footage, AI-generated video clips, and still images.

Eliminates the common FFmpeg pitfalls LLMs hit when hand-writing filter_complex chains:
variable frame rates, off-by-one cut rounding, aspect-ratio mismatches, audio offset drift,
and plan-vs-render divergence. Every shot is trimmed to an exact integer frame count on the
output clock and emits a matching `plan.json` from the exact same cut frames.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from . import media
from .i18n import tr

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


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


def assemble(spec, out_path, music=None, music_offset: float | None = None, fps: float | None = None,
             width: int | None = None, height: int | None = None, fit: str | None = None,
             plan_out=None, base_dir: Path | None = None) -> dict:
    """Assemble video/image shots to exact beat frames and mux music."""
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

    # Resolve inputs and determine output dimensions from explicit args, spec, or first shot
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

    music_path = music or data.get("music")
    if music_path:
        music_path = _resolve_path(str(music_path), base_dir)
    m_off = float(music_offset if music_offset is not None else data.get("music_offset", 0.0))

    # Compute exact integer frame timeline on one global clock
    timeline = []
    plan_moments = []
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

        align_src = s.get("align_source_t")
        align_vid = s.get("align_video_t")
        if align_src is not None and align_vid is not None:
            in_t = max(0.0, float(align_src) - (float(align_vid) - start_t))
        else:
            in_t = max(0.0, float(s.get("in", s.get("start", 0.0))))
        in_f = int(round(in_t * fps))

        loop = bool(s.get("loop", False))
        if not is_image and not loop:
            clip_dur = info["duration"] or 0.0
            need_end = (in_f + n_frames) / fps
            if clip_dur > 0 and need_end > clip_dur + 0.15:
                raise AssembleError(tr(
                    f"Shot #{idx + 1} ({src_path.name}) needs {need_end:.2f}s (in={in_t:.2f}s + {n_frames / fps:.2f}s), but clip is only {clip_dur:.2f}s. Shorten the shot, move 'in' earlier, or set loop=true.",
                    f"第 {idx + 1} 个镜头（{src_path.name}）需要到 {need_end:.2f} 秒（起点 {in_t:.2f} 秒 + 时长 {n_frames / fps:.2f} 秒），但素材只有 {clip_dur:.2f} 秒。请缩短镜头、提前 in，或设 loop=true。",
                ))

        name = str(s.get("name") or src_path.stem)
        weight = float(s.get("weight", 1.0))
        if idx > 0:
            plan_moments.append({"frame": start_f, "t": round(start_t, 4), "name": name, "kind": "cut", "weight": weight})
        if align_src is not None and align_vid is not None:
            av_f = int(round(float(align_vid) * fps))
            if start_f + 1 < av_f < end_f - 1:
                plan_moments.append({"frame": av_f, "t": round(av_f / fps, 4), "name": f"{name} (peak)", "kind": "hit", "weight": weight})

        timeline.append({
            "index": idx, "src": str(src_path), "is_image": is_image, "loop": loop,
            "name": name, "start_frame": start_f, "end_frame": end_f, "frames": n_frames,
            "start_t": round(start_t, 4), "end_t": round(end_f / fps, 4),
            "in_frame": in_f, "in_t": round(in_f / fps, 4),
        })
        cursor = end_f

    total_frames = cursor
    total_dur = total_frames / fps

    # Build FFmpeg command + filter_complex_script
    cmd = [media._tool("ffmpeg"), "-nostdin", "-y", "-v", "error"]
    filter_lines = []
    v_labels = []

    if fit_mode == "cover":
        scale_vf = f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},setsar=1"
    else:
        scale_vf = f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1"

    for idx, item in enumerate(timeline):
        if item["is_image"]:
            cmd += ["-loop", "1", "-t", f"{(item['frames'] + 2) / fps:.4f}", "-i", item["src"]]
            trim_vf = f"fps=fps={fps:g},trim=start_frame=0:end_frame={item['frames']},setpts=PTS-STARTPTS"
        else:
            if item["loop"]:
                cmd += ["-stream_loop", "-1"]
            cmd += ["-i", item["src"]]
            trim_vf = f"fps=fps={fps:g},trim=start_frame={item['in_frame']}:end_frame={item['in_frame'] + item['frames']},setpts=PTS-STARTPTS"
        lbl = f"v{idx}"
        filter_lines.append(f"[{idx}:v]{trim_vf},{scale_vf},format=yuv420p[{lbl}]")
        v_labels.append(f"[{lbl}]")

    if len(v_labels) == 1:
        filter_lines.append(f"{v_labels[0]}copy[vout]")
    else:
        filter_lines.append("".join(v_labels) + f"concat=n={len(v_labels)}:v=1:a=0[vout]")

    a_map = None
    if music_path is not None:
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
        # Use inline -filter_complex (universal across FFmpeg 4..9+; -filter_complex_script was removed in FFmpeg 9).
        # Only fall back to -/filter_complex file for huge graphs approaching OS command-line limits.
        if len(graph) <= 20000:
            cmd += ["-filter_complex", graph]
        else:
            sf = tempfile.NamedTemporaryFile(prefix="kadian-asm-", suffix=".txt", mode="w", encoding="utf-8", delete=False)
            sf.write(graph)
            sf.close()
            script_path = Path(sf.name)
            cmd += ["-/filter_complex", sf.name]
        cmd += ["-map", "[vout]"]
        if a_map:
            cmd += ["-map", a_map, "-c:a", "aac", "-b:a", "192k"]
        cmd += ["-filter_threads", "1", "-filter_complex_threads", "1", "-threads", "1", "-c:v", "libx264",
                "-x264-params", "threads=1:lookahead-threads=1", "-preset", "veryfast", "-crf", "18",
                "-pix_fmt", "yuv420p", "-r", f"{fps:g}", "-movflags", "+faststart", str(out)]
        proc = subprocess.run(cmd, stderr=err_file, stdin=subprocess.DEVNULL)
        err = media.stderr_text(err_file)
    finally:
        err_file.close()
        if script_path is not None:
            script_path.unlink(missing_ok=True)
    if proc.returncode != 0:
        raise media.MediaError(err or "ffmpeg assemble failed")

    plan_moments.sort(key=lambda m: m["t"])
    plan_obj = {"fps": fps, "moments": plan_moments}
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
        "frames": total_frames,
        "duration": round(total_dur, 4),
        "shots": timeline,
        "plan_moments": len(plan_moments),
    }


def format_assemble(res: dict) -> str:
    lines = [
        tr(
            f"wrote {res['out']}: {res['fps']:g} fps, {res['frames']} frames ({res['duration']:.2f}s), {res['width']}x{res['height']}, {len(res['shots'])} shots",
            f"已写入 {res['out']}：{res['fps']:g} 帧/秒，{res['frames']} 帧（{res['duration']:.2f} 秒），{res['width']}x{res['height']}，共 {len(res['shots'])} 个镜头",
        )
    ]
    for s in res["shots"]:
        lines.append(f"  f{s['start_frame']:<5d}-f{s['end_frame']:<5d} ({s['start_t']:6.3f}-{s['end_t']:6.3f}s)  {s['name']}  <- {Path(s['src']).name} @ {s['in_t']:.2f}s")
    if res["plan_out"]:
        lines.append(tr(
            f"wrote matching plan to {res['plan_out']} ({res['plan_moments']} moments)",
            f"已同步写出计划文件 {res['plan_out']}（{res['plan_moments']} 个卡点）",
        ))
    return "\n".join(lines)
