"""Zero-dependency stdio MCP (Model Context Protocol) server exposing kadian tools."""
from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

from . import (
    __version__,
    assemble as assemble_mod,
    audioedit,
    captions as captions_mod,
    check as check_mod,
    export as export_mod,
    media,
    music as music_mod,
    plan as plan_mod,
    repair as repair_mod,
    sheet as sheet_mod,
    speech as speech_mod,
    style as style_mod,
    visual,
)


def _schema(props: dict, required: list[str] | None = None) -> dict:
    s: dict = {"type": "object", "properties": props}
    if required:
        s["required"] = required
    return s


TOOL_DEFINITIONS: list[dict] = [
    {
        "name": "kadian_brief",
        "description": "Analyze a music track's tempo, bars, sections (beat_cut vs phrase_flow), drops, breaks, buildups, natural endings, tier-1 anchors, and optional cue skeleton.",
        "inputSchema": _schema({
            "audio": {"type": "string", "description": "Path to audio or video file"},
            "fps": {"type": "number"},
            "pace": {"type": "string", "enum": ["slow", "medium", "fast"]},
            "clips": {"type": "integer"},
            "arc": {"type": "boolean"},
            "speech": {"type": "string", "description": "Optional SRT/VTT/Whisper/ElevenLabs JSON path"},
            "style": {"type": "string", "description": "Optional reference style JSON path from kadian_style"},
            "lead_ms": {"type": "number"},
            "bpm": {"type": "number"},
            "meter": {"type": "integer"},
            "bar_line": {"type": "number"},
            "offset": {"type": "number"},
            "stems": {"type": "string"},
        }, ["audio"]),
    },
    {
        "name": "kadian_beats",
        "description": "Measure exact tempo (0.001 BPM), beat grid, and bar lines of a track.",
        "inputSchema": _schema({
            "audio": {"type": "string"},
            "fps": {"type": "number"},
            "limit": {"type": "integer"},
            "offset": {"type": "number"},
            "bpm": {"type": "number"},
            "meter": {"type": "integer"},
            "bar_line": {"type": "number"},
        }, ["audio"]),
    },
    {
        "name": "kadian_hits",
        "description": "List measured attacks with strength, spectral band/role, bar.beat position, and accent tier.",
        "inputSchema": _schema({
            "audio": {"type": "string"},
            "fps": {"type": "number"},
            "tier": {"type": "integer", "enum": [1, 2, 3]},
            "start": {"type": "number"},
            "to": {"type": "number"},
            "offset": {"type": "number"},
            "stems": {"type": "string"},
            "bpm": {"type": "number"},
            "meter": {"type": "integer"},
            "bar_line": {"type": "number"},
        }, ["audio"]),
    },
    {
        "name": "kadian_sections",
        "description": "Analyze bar-by-bar energy, sections, drops, breaks, buildups, and natural endings.",
        "inputSchema": _schema({
            "audio": {"type": "string"},
            "offset": {"type": "number"},
            "bpm": {"type": "number"},
            "meter": {"type": "integer"},
            "bar_line": {"type": "number"},
        }, ["audio"]),
    },
    {
        "name": "kadian_conform",
        "description": "Splice/trim music strictly by whole bars (optionally auto-picking the best drop window) and re-verify the beat grid.",
        "inputSchema": _schema({
            "audio": {"type": "string"},
            "out": {"type": "string"},
            "bars": {"type": "string"},
            "duration": {"type": "number"},
            "window": {"type": "string", "enum": ["start", "best"]},
            "allow_loop": {"type": "boolean"},
            "fade_ms": {"type": "number"},
            "tail_s": {"type": "number"},
            "fade_out_ms": {"type": "number"},
            "bpm": {"type": "number"},
            "meter": {"type": "integer"},
            "bar_line": {"type": "number"},
        }, ["audio", "out"]),
    },
    {
        "name": "kadian_clip",
        "description": "Inspect one source video clip for active bounds, AI head/tail wobble, hidden internal cuts, color/motion energy, and action peaks.",
        "inputSchema": _schema({
            "video": {"type": "string"},
            "fps": {"type": "number"},
            "peaks": {"type": "integer"},
        }, ["video"]),
    },
    {
        "name": "kadian_scan",
        "description": "Batch-scan folders/files into a ranked segment inventory, optionally emit a labeled contact sheet PNG and energy-matched shots.json.",
        "inputSchema": _schema({
            "paths": {"type": "array", "items": {"type": "string"}},
            "fps": {"type": "number"},
            "peaks": {"type": "integer"},
            "sheet_out": {"type": "string"},
            "aspect": {"type": "string", "description": "Optional target aspect e.g. '9:16' for crop box overlay and smart reframing"},
            "match_music": {"type": "string"},
            "shots_out": {"type": "string"},
            "pace": {"type": "string", "enum": ["slow", "medium", "fast"]},
            "arc": {"type": "boolean"},
            "speech": {"type": "string"},
            "style": {"type": "string"},
            "lead_ms": {"type": "number"},
            "width": {"type": "integer"},
            "height": {"type": "integer"},
            "add_fx": {"type": "boolean"},
            "transitions": {"type": "boolean"},
        }, ["paths"]),
    },
    {
        "name": "kadian_plan_draft",
        "description": "Draft a beat-synced cue plan on real hits with optional pacing arc, speech pause avoidance, reference style transfer, and pre-cut lead.",
        "inputSchema": _schema({
            "audio": {"type": "string"},
            "fps": {"type": "number"},
            "pace": {"type": "string", "enum": ["slow", "medium", "fast"]},
            "clips": {"type": "integer"},
            "arc": {"type": "boolean"},
            "speech": {"type": "string"},
            "style": {"type": "string"},
            "lead_ms": {"type": "number"},
            "start": {"type": "number"},
            "to": {"type": "number"},
            "out": {"type": "string"},
            "bpm": {"type": "number"},
            "meter": {"type": "integer"},
            "bar_line": {"type": "number"},
            "stems": {"type": "string"},
        }, ["audio"]),
    },
    {
        "name": "kadian_plan_check",
        "description": "Pre-render check (and optional auto-snap) of a cue plan against real audio hits, perceptual windows, and speech boundaries.",
        "inputSchema": _schema({
            "audio": {"type": "string"},
            "plan": {"type": "string"},
            "fps": {"type": "number"},
            "perceptual": {"type": "boolean"},
            "speech": {"type": "string"},
            "lead_ms": {"type": "number"},
            "snap_out": {"type": "string"},
            "bpm": {"type": "number"},
            "meter": {"type": "integer"},
            "bar_line": {"type": "number"},
            "stems": {"type": "string"},
        }, ["audio", "plan"]),
    },
    {
        "name": "kadian_assemble",
        "description": "Assemble frame-accurate montage MP4 with optional FX, camera motion, xfade transitions, smart reframing, built-in SFX, LUFS normalization, and ASS captions.",
        "inputSchema": _schema({
            "shots": {"type": "string"},
            "out": {"type": "string"},
            "music": {"type": "string"},
            "music_offset": {"type": "number"},
            "fps": {"type": "number"},
            "width": {"type": "integer"},
            "height": {"type": "integer"},
            "fit": {"type": "string", "enum": ["cover", "contain"]},
            "draft": {"type": "boolean"},
            "target_lufs": {"type": "number"},
            "auto_balance": {"type": "boolean"},
            "captions": {"type": "string"},
            "plan_out": {"type": "string"},
            "voiceover": {"type": "string"},
            "speech": {"type": "string"},
            "duck_db": {"type": "number"},
            "lead_ms": {"type": "number"},
            "lead_frames": {"type": "integer"},
        }, ["shots", "out"]),
    },
    {
        "name": "kadian_check",
        "description": "Audit a rendered video against its plan, music, A/V sync, hierarchy, monotonous pulsing, and speech boundaries; optionally write diagnostic PNG strips.",
        "inputSchema": _schema({
            "video": {"type": "string"},
            "plan": {"type": "string"},
            "music": {"type": "string"},
            "music_offset": {"type": "number"},
            "fps": {"type": "number"},
            "plan_fps": {"type": "number"},
            "bpm": {"type": "number"},
            "meter": {"type": "integer"},
            "bar_line": {"type": "number"},
            "stems": {"type": "string"},
            "perceptual": {"type": "boolean"},
            "speech": {"type": "string"},
            "lead_ms": {"type": "number"},
            "sheets_dir": {"type": "string"},
        }, ["video"]),
    },
    {
        "name": "kadian_repair",
        "description": "Deterministically patch mistimed shots.json or plan.json using check diagnostics, optionally re-rendering and verifying.",
        "inputSchema": _schema({
            "target": {"type": "string", "description": "Path to shots.json or plan.json"},
            "out": {"type": "string"},
            "check_report": {"type": "string"},
            "video": {"type": "string"},
            "music": {"type": "string"},
            "plan": {"type": "string"},
            "render_out": {"type": "string"},
            "plan_out": {"type": "string"},
            "max_rounds": {"type": "integer"},
            "perceptual": {"type": "boolean"},
            "speech": {"type": "string"},
            "draft": {"type": "boolean"},
        }, ["target", "out"]),
    },
    {
        "name": "kadian_export",
        "description": "Export beat-marked NLE project (otio, fcpxml, premiere, edl, or jianying draft) preserving speed, clip audio, SFX, and caption tracks.",
        "inputSchema": _schema({
            "format": {"type": "string", "enum": ["otio", "fcpxml", "premiere", "edl", "jianying"]},
            "out": {"type": "string"},
            "shots": {"type": "string"},
            "music": {"type": "string"},
            "plan": {"type": "string"},
            "captions": {"type": "string"},
            "fps": {"type": "number"},
            "width": {"type": "integer"},
            "height": {"type": "integer"},
            "title": {"type": "string"},
            "marker_tier": {"type": "integer"},
            "bpm": {"type": "number"},
            "meter": {"type": "integer"},
            "bar_line": {"type": "number"},
            "stems": {"type": "string"},
        }, ["format", "out"]),
    },
    {
        "name": "kadian_preview",
        "description": "Generate a fast click-track MP4 (-c:v copy) for quick ear-checking.",
        "inputSchema": _schema({
            "video": {"type": "string"},
            "out": {"type": "string"},
            "music": {"type": "string"},
            "music_offset": {"type": "number"},
            "click_gain": {"type": "number"},
            "bpm": {"type": "number"},
            "meter": {"type": "integer"},
            "bar_line": {"type": "number"},
        }, ["video", "out"]),
    },
    {
        "name": "kadian_captions",
        "description": "Build vertical-safe, beat-snapped short-chunk captions (.ass or .srt) from Whisper/ElevenLabs/SRT timestamps.",
        "inputSchema": _schema({
            "speech": {"type": "string"},
            "out": {"type": "string"},
            "music": {"type": "string"},
            "offset": {"type": "number"},
            "fps": {"type": "number"},
            "style": {"type": "string", "enum": ["bold", "karaoke", "minimal"]},
            "max_words": {"type": "integer"},
            "max_chars": {"type": "integer"},
            "snap_ms": {"type": "number"},
            "width": {"type": "integer"},
            "height": {"type": "integer"},
            "safe_bottom_pct": {"type": "number"},
            "safe_top_pct": {"type": "number"},
            "highlight_color": {"type": "string"},
            "bpm": {"type": "number"},
            "meter": {"type": "integer"},
            "bar_line": {"type": "number"},
        }, ["speech", "out"]),
    },
    {
        "name": "kadian_style",
        "description": "Extract editorial pacing arc, median shot duration, and flash-cut style profile from a reference cut video.",
        "inputSchema": _schema({
            "video": {"type": "string"},
            "music": {"type": "string"},
            "fps": {"type": "number"},
            "out": {"type": "string"},
        }, ["video"]),
    },
    {
        "name": "kadian_trim_silence",
        "description": "Strip dead-air silences from speech audio/video and optionally remap transcript timestamps.",
        "inputSchema": _schema({
            "src": {"type": "string"},
            "out": {"type": "string"},
            "thresh_db": {"type": "number"},
            "min_silence_ms": {"type": "number"},
            "keep_pad_ms": {"type": "number"},
            "fade_ms": {"type": "number"},
            "speech": {"type": "string"},
            "speech_out": {"type": "string"},
        }, ["src", "out"]),
    },
]


def _dispatch_tool(name: str, args: dict) -> dict:
    if name == "kadian_brief":
        m = music_mod.analyze_file(
            args["audio"], bpm=args.get("bpm"), meter=int(args.get("meter", 4)),
            bar_line=args.get("bar_line"), offset=float(args.get("offset", 0.0)), stems=args.get("stems"),
        )
        return music_mod.build_brief(
            m, fps=args.get("fps"), pace=args.get("pace"), clips=args.get("clips"),
            arc=bool(args.get("arc", False)), speech=args.get("speech"),
            lead_ms=float(args.get("lead_ms", 0.0)), style=args.get("style"),
        )

    if name == "kadian_beats":
        m = music_mod.analyze_file(
            args["audio"], bpm=args.get("bpm"), meter=int(args.get("meter", 4)),
            bar_line=args.get("bar_line"), offset=float(args.get("offset", 0.0)),
        )
        if m.grid is None:
            raise music_mod.TempoError("No beat grid found.") if hasattr(music_mod, "TempoError") else ValueError("No beat grid found.")
        d = m.grid.to_dict(fps=args.get("fps"), limit=args.get("limit"))
        d["file"] = args["audio"]
        d["duration"] = round(m.duration, 4)
        return d

    if name == "kadian_hits":
        m = music_mod.analyze_file(
            args["audio"], bpm=args.get("bpm"), meter=int(args.get("meter", 4)),
            bar_line=args.get("bar_line"), offset=float(args.get("offset", 0.0)), stems=args.get("stems"),
        )
        start = float(args.get("start", 0.0))
        to = args.get("to") if args.get("to") is not None else m.duration
        tier = int(args.get("tier", 3))
        fps = args.get("fps")
        rows = [x for x in m.accents if start <= x["t"] <= to and x["tier"] <= tier]
        return {
            "file": args["audio"], "from": start, "to": to, "fps": fps,
            "attacks": [dict(x, frame=round(x["t"] * fps)) if fps else x for x in rows],
        }

    if name == "kadian_sections":
        m = music_mod.analyze_file(
            args["audio"], bpm=args.get("bpm"), meter=int(args.get("meter", 4)),
            bar_line=args.get("bar_line"), offset=float(args.get("offset", 0.0)),
        )
        return {
            "file": args["audio"],
            "bpm": round(m.grid.bpm, 4) if m.grid else None,
            "bars": m.bars,
            "sections": m.sections,
            "drops": m.drops,
            "breaks": m.breaks,
            "buildups": m.buildups,
            "endings": m.endings,
        }

    if name == "kadian_conform":
        return audioedit.conform(
            args["audio"], args["out"], bars=args.get("bars"), duration=args.get("duration"),
            fade_ms=float(args.get("fade_ms", 15.0)), tail_s=float(args.get("tail_s", 1.0)),
            fade_out_ms=float(args.get("fade_out_ms", 300.0)), allow_loop=bool(args.get("allow_loop", False)),
            bpm=args.get("bpm"), meter=int(args.get("meter", 4)), bar_line=args.get("bar_line"),
            window=str(args.get("window", "start")),
        )

    if name == "kadian_clip":
        return visual.inspect_clip(args["video"], fps=args.get("fps"), top_peaks=int(args.get("peaks", 8)))

    if name == "kadian_scan":
        scan_res = visual.scan_clips(args["paths"], fps=args.get("fps"), top_peaks=int(args.get("peaks", 5)))
        if args.get("sheet_out"):
            scan_res["sheet"] = visual.make_scan_sheet(scan_res, args["sheet_out"], aspect=args.get("aspect"))
        if args.get("match_music"):
            mus = music_mod.analyze_file(args["match_music"])
            fps = float(args.get("fps") or 30.0)
            shots_spec = visual.match_shots(
                scan_res, mus, fps=fps, pace=str(args.get("pace") or "medium"),
                arc=bool(args.get("arc", True)), width=args.get("width"), height=args.get("height"),
                music_path=args["match_music"], speech=args.get("speech"),
                lead_ms=float(args.get("lead_ms", 0.0)), add_fx=bool(args.get("add_fx", False)),
                style=args.get("style"), aspect=args.get("aspect"), transitions=bool(args.get("transitions", False)),
            )
            if args.get("shots_out"):
                sp = Path(args["shots_out"])
                sp.parent.mkdir(parents=True, exist_ok=True)
                sp.write_text(json.dumps(shots_spec, ensure_ascii=False, indent=2), encoding="utf-8")
                scan_res["shots_out"] = str(sp)
            scan_res["matched_shots"] = shots_spec
        return scan_res

    if name == "kadian_plan_draft":
        m = music_mod.analyze_file(
            args["audio"], bpm=args.get("bpm"), meter=int(args.get("meter", 4)),
            bar_line=args.get("bar_line"), stems=args.get("stems"),
        )
        skel = plan_mod.suggest_plan(
            m, fps=args.get("fps"), pace=str(args.get("pace") or "medium"), clips=args.get("clips"),
            t0=float(args.get("start", 0.0)), t1=args.get("to"), arc=bool(args.get("arc", False)),
            speech=args.get("speech"), lead_ms=float(args.get("lead_ms", 0.0)), style=args.get("style"),
        )
        if args.get("out"):
            op = Path(args["out"])
            op.parent.mkdir(parents=True, exist_ok=True)
            op.write_text(json.dumps(skel, ensure_ascii=False, indent=1), encoding="utf-8")
        return skel

    if name == "kadian_plan_check":
        m = music_mod.analyze_file(
            args["audio"], bpm=args.get("bpm"), meter=int(args.get("meter", 4)),
            bar_line=args.get("bar_line"), stems=args.get("stems"),
        )
        fps = args.get("fps")
        moments, meta = plan_mod.load_meta(args["plan"], fps=fps)
        eff_lead = float(meta.get("lead_ms", 0.0)) if args.get("lead_ms") is None else float(args["lead_ms"])
        rep = plan_mod.check_plan(
            moments, m, fps=fps, perceptual=bool(args.get("perceptual", False)),
            speech=args.get("speech"), lead_ms=eff_lead,
        )
        if args.get("snap_out"):
            snapped, changes = plan_mod.snap_plan(moments, m, fps=fps, lead_ms=eff_lead, speech=args.get("speech"))
            sp = Path(args["snap_out"])
            sp.parent.mkdir(parents=True, exist_ok=True)
            sp.write_text(json.dumps(snapped, ensure_ascii=False, indent=1), encoding="utf-8")
            rep["snapped_changes"] = changes
        return rep

    if name == "kadian_assemble":
        return assemble_mod.assemble(
            args["shots"], args["out"], music=args.get("music"), music_offset=args.get("music_offset"),
            fps=args.get("fps"), width=args.get("width"), height=args.get("height"), fit=args.get("fit"),
            plan_out=args.get("plan_out"), voiceover=args.get("voiceover"), speech=args.get("speech"),
            duck_db=args.get("duck_db"), lead_ms=args.get("lead_ms"), lead_frames=args.get("lead_frames"),
            draft=bool(args.get("draft", False)), target_lufs=args.get("target_lufs"),
            auto_balance=bool(args.get("auto_balance", False)), captions=args.get("captions"),
        )

    if name == "kadian_check":
        r, _, _ = check_mod.run(
            args["video"], args.get("plan"), music=args.get("music"),
            music_offset=float(args.get("music_offset", 0.0)), fps=args.get("fps"),
            bpm=args.get("bpm"), meter=int(args.get("meter", 4)), bar_line=args.get("bar_line"),
            plan_fps=args.get("plan_fps"), stems=args.get("stems"),
            perceptual=bool(args.get("perceptual", False)), speech=args.get("speech"),
            lead_ms=args.get("lead_ms"),
        )
        probs = check_mod.problems(r)
        fps = r["video"]["fps"]
        if args.get("sheets_dir") and probs:
            r["sheets"] = sheet_mod.make_diagnostic_sheets(args["video"], r, probs, args["sheets_dir"])
        r["problems"] = [
            {"t": p["t"], "frame": p["frame"], "what": p["what"], "text": check_mod.describe(p, fps), "fix": check_mod.fix_hint(p, fps)}
            for p in probs
        ]
        return r

    if name == "kadian_repair":
        return repair_mod.repair_shots(
            args["target"], args["out"], check_report=args.get("check_report"),
            video=args.get("video"), music=args.get("music"), plan=args.get("plan"),
            render_out=args.get("render_out"), plan_out=args.get("plan_out"),
            max_rounds=int(args.get("max_rounds", 1)), perceptual=bool(args.get("perceptual", False)),
            speech=args.get("speech"), draft=bool(args.get("draft", False)),
        )

    if name == "kadian_export":
        return export_mod.export_timeline(
            args["format"], args["out"], shots=args.get("shots"), music=args.get("music"),
            plan=args.get("plan"), fps=float(args.get("fps") or 30.0),
            width=int(args.get("width") or 1920), height=int(args.get("height") or 1080),
            title=args.get("title"), bpm=args.get("bpm"), meter=int(args.get("meter", 4)),
            bar_line=args.get("bar_line"), stems=args.get("stems"),
            marker_tier=int(args.get("marker_tier") or 2), captions=args.get("captions"),
        )

    if name == "kadian_preview":
        return audioedit.make_preview(
            args["video"], args["out"], music=args.get("music"),
            music_offset=float(args.get("music_offset", 0.0)),
            click_gain=float(args.get("click_gain", 0.35)), bpm=args.get("bpm"),
            meter=int(args.get("meter", 4)), bar_line=args.get("bar_line"),
        )

    if name == "kadian_captions":
        mus = music_mod.analyze_file(
            args["music"], bpm=args.get("bpm"), meter=int(args.get("meter", 4)),
            bar_line=args.get("bar_line"), offset=float(args.get("offset", 0.0)),
        ) if args.get("music") else None
        res = captions_mod.build_captions(
            args["speech"], music=mus,
            max_words=int(args.get("max_words", 4)), max_chars=int(args.get("max_chars", 26)),
            snap_ms=float(args.get("snap_ms", 60.0)), style=str(args.get("style") or "bold"),
            width=int(args.get("width") or 1080), height=int(args.get("height") or 1920),
            safe_bottom_pct=float(args.get("safe_bottom_pct", 0.20)),
            safe_top_pct=float(args.get("safe_top_pct", 0.10)),
            highlight_color=str(args.get("highlight_color") or "#FFD54F"),
            fps=args.get("fps"),
        )
        out_p = Path(args["out"])
        if out_p.suffix.lower() == ".srt":
            captions_mod.write_srt(res, out_p)
        else:
            captions_mod.write_ass(res, out_p)
        res["out"] = str(out_p)
        return res

    if name == "kadian_style":
        st = style_mod.extract_style(args["video"], music=args.get("music"), fps=args.get("fps"))
        if args.get("out"):
            op = Path(args["out"])
            op.parent.mkdir(parents=True, exist_ok=True)
            op.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
            st["out"] = str(op)
        return st

    if name == "kadian_trim_silence":
        return audioedit.trim_silence(
            args["src"], args["out"],
            thresh_db=float(args.get("thresh_db", -38.0)),
            min_silence_ms=float(args.get("min_silence_ms", 350.0)),
            keep_pad_ms=float(args.get("keep_pad_ms", 80.0)),
            fade_ms=float(args.get("fade_ms", 10.0)),
            speech=args.get("speech"), speech_out=args.get("speech_out"),
        )

    raise ValueError(f"Unknown tool: {name}")


def handle_message(msg: dict) -> dict | None:
    """Process one JSON-RPC 2.0 request/notification dict and return response dict (or None for notifications)."""
    if not isinstance(msg, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}

    method = msg.get("method", "")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if req_id is None or method.startswith("notifications/"):
        return None

    if method == "initialize":
        proto = params.get("protocolVersion") or "2024-11-05"
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": proto,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "kadian", "version": __version__},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOL_DEFINITIONS}}

    if method == "tools/call":
        tname = params.get("name", "")
        targs = params.get("arguments") or {}
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                res = _dispatch_tool(tname, targs)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=1)}],
                    "isError": False,
                },
            }
        except (
            media.MediaError,
            plan_mod.PlanError,
            audioedit.EditError,
            assemble_mod.AssembleError,
            export_mod.ExportError,
            repair_mod.RepairError,
            speech_mod.SpeechError,
            captions_mod.CaptionError,
            style_mod.StyleError,
            KeyError,
            TypeError,
            ValueError,
            OSError,
        ) as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"error: {exc}"}],
                    "isError": True,
                },
            }

    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def serve_stdio(in_stream=None, out_stream=None) -> int:
    """Run the JSON-RPC 2.0 MCP server over newline-delimited stdio."""
    inp = sys.stdin if in_stream is None else in_stream
    out = sys.stdout if out_stream is None else out_stream
    for line in inp:
        raw = line.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError as exc:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
        else:
            resp = handle_message(msg)
        if resp is not None:
            out.write(json.dumps(resp, ensure_ascii=False) + "\n")
            out.flush()
    return 0
