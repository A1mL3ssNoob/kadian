"""Tests for v0.3.0 workflow & export features:
- Beat-synced chunked captions (bold/karaoke ASS, vertical safe zones, FFmpeg burn-in)
- Reference pacing style extraction and cross-track plan transfer
- Complete NLE export (speed TimeWarp/timeMap/Time Remap, keep_audio J/L-cut, materialized builtin SFX, caption tracks)
- Smart repair upgrades (flat_hierarchy -> fx='flash', missed tier-1 split, --draft mode)
- Scan aspect crop-box PNG overlay + lookalike jump-cut avoidance
- MCP v0.3.0 tools (kadian_captions, kadian_style, kadian_trim_silence)
"""
import io
import json
import subprocess
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from kadian import cli, export, mcp_server, media, repair, synth

from .conftest import needs_ffmpeg


def _sine_wav(path, dur: float, freq: float = 330.0, gain: float = 0.2, sr: int = 44100):
    t = np.arange(int(round(dur * sr))) / sr
    y = gain * np.sin(2 * np.pi * freq * t)
    media.write_wav(path, y, sr)


def _mux_audio(video_path, wav_path, out_path):
    subprocess.run(
        [media._tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-i", str(video_path), "-i", str(wav_path),
         "-c:v", "copy", "-c:a", "pcm_s16le", "-shortest", str(out_path)],
        check=True, stdin=subprocess.DEVNULL,
    )


@needs_ffmpeg
def test_captions_chunking_beat_snap_safe_zone_and_burn_in(tmp_path):
    song = synth.groove_song(120.0, 0.2, bars=2)  # beats at 0.2, 0.7, 1.2, 1.7...
    wav = tmp_path / "music.wav"
    media.write_wav(wav, song.render(), song.sr)

    sp_json = tmp_path / "whisper.json"
    sp_json.write_text(json.dumps({
        "segments": [{
            "start": 0.25,
            "end": 2.10,
            "text": "One two three four five six seven eight",
            "words": [
                {"word": "One", "start": 0.25, "end": 0.45},
                {"word": "two", "start": 0.46, "end": 0.65},
                {"word": "three", "start": 0.66, "end": 0.85},
                {"word": "four", "start": 0.86, "end": 1.05},
                {"word": "Five", "start": 1.23, "end": 1.40},  # 30ms off 1.20s beat -> snaps
                {"word": "six", "start": 1.42, "end": 1.62},
                {"word": "seven", "start": 1.64, "end": 1.85},
                {"word": "eight", "start": 1.86, "end": 2.08},
            ],
        }],
    }), encoding="utf-8")

    ass_bold = tmp_path / "bold.ass"
    cap_json = tmp_path / "caps.json"
    assert cli.main([
        "captions", str(sp_json), "--music", str(wav), "--style", "bold",
        "--width", "1080", "--height", "1920", "--out", str(ass_bold), "--json", str(cap_json),
    ]) == 0

    data = json.loads(cap_json.read_text(encoding="utf-8"))
    assert len(data["cues"]) == 2
    assert all(len(c["words"]) <= 4 for c in data["cues"])
    assert data["snapped"] >= 1
    assert data["margin_v"] == 384
    assert data["safe_zone_ok"] is True
    assert "\\fscx108" in ass_bold.read_text(encoding="utf-8")

    ass_kar = tmp_path / "karaoke.ass"
    assert cli.main(["captions", str(sp_json), "--style", "karaoke", "--out", str(ass_kar)]) == 0
    assert "\\kf" in ass_kar.read_text(encoding="utf-8")

    # Assemble plain vs burned-in ASS captions onto a 160x90 video
    clip = tmp_path / "bg.mp4"
    synth.render_video(clip, 30, 2.2, lambda f: 0, size=(160, 90))
    plain_mp4 = tmp_path / "plain.mp4"
    cap_mp4 = tmp_path / "captioned.mp4"
    base_spec = {"fps": 30, "width": 160, "height": 90, "shots": [{"src": str(clip), "until": 2.0}]}
    from kadian import assemble as assemble_mod
    assemble_mod.assemble(base_spec, plain_mp4)
    if not media.has_filter("ass"):
        # e.g. Homebrew's ffmpeg: no libass, so burn-in must fail with a clear message.
        with pytest.raises(assemble_mod.AssembleError, match="libass"):
            assemble_mod.assemble(base_spec, cap_mp4, captions=str(sp_json))
        return
    assemble_mod.assemble(base_spec, cap_mp4, captions=str(sp_json))

    f_p = media.grab_frames(plain_mp4, [42], 30.0)[0]
    f_c = media.grab_frames(cap_mp4, [42], 30.0)[0]
    assert float(np.abs(f_c.astype(float) - f_p.astype(float)).mean()) > 0.5


@needs_ffmpeg
def test_style_extract_and_cross_track_transfer(tmp_path):
    # Reference video: slow 0..2.0s intro, then rapid high-contrast cuts every 0.4s (12 frames) with +55 luma flash boost
    ref_mp4 = tmp_path / "ref.mp4"
    flash_frames = {60, 72, 84, 96, 108}
    scene_fn = lambda f: 0 if f < 60 else (1 if ((f - 60) // 12) % 2 == 0 else 4)

    def flash_overlay(img, f):
        if f in flash_frames:
            img[:] = np.clip(img.astype(np.int16) + 60, 0, 255).astype(np.uint8)

    synth.render_video(ref_mp4, 30, 4.0, scene_fn, overlays=(flash_overlay,), size=(128, 72))

    style_p = tmp_path / "style.json"
    assert cli.main(["style", str(ref_mp4), "--out", str(style_p)]) == 0
    st = json.loads(style_p.read_text(encoding="utf-8"))
    assert st["cuts"] >= 4
    assert st["phase_density"]["climax"] > st["phase_density"]["intro"]
    assert st["flash_ratio"] > 0.0

    song = synth.groove_song(120.0, 0.2, bars=4)
    wav = tmp_path / "track.wav"
    media.write_wav(wav, song.render(), song.sr)
    plan_p = tmp_path / "styled_plan.json"
    assert cli.main(["plan", str(wav), "--style", str(style_p), "--fps", "30", "--out", str(plan_p)]) == 0
    plan_obj = json.loads(plan_p.read_text(encoding="utf-8"))
    assert plan_obj["style_applied"] is True
    assert len(plan_obj["moments"]) >= 3


@needs_ffmpeg
def test_complete_nle_export_speed_audio_builtin_sfx_and_captions(tmp_path):
    clip_silent = tmp_path / "silent.mp4"
    synth.render_video(clip_silent, 30, 2.5, lambda f: 0, size=(128, 72))
    clip_aud_wav = tmp_path / "clip_a.wav"
    _sine_wav(clip_aud_wav, dur=2.5, freq=520.0, gain=0.25)
    clip_av = tmp_path / "clip_av.mp4"
    _mux_audio(clip_silent, clip_aud_wav, clip_av)

    song = synth.groove_song(120.0, 0.2, bars=3)
    wav = tmp_path / "music.wav"
    media.write_wav(wav, song.render(), song.sr)

    sp_json = tmp_path / "speech.json"
    sp_json.write_text(json.dumps({
        "segments": [{"start": 0.2, "end": 1.1, "text": "Beat export test"}],
    }), encoding="utf-8")

    shots_p = tmp_path / "shots.json"
    shots_p.write_text(json.dumps({
        "fps": 30,
        "width": 128,
        "height": 72,
        "music": "music.wav",
        "sfx": [{"at": 1.2, "src": "builtin:riser"}],
        "shots": [
            {"src": "clip_av.mp4", "in": 0.3, "until": 1.2, "speed": 2.0, "keep_audio": True, "j_cut_ms": 200, "name": "fast_shot"},
            {"src": "clip_av.mp4", "in": 0.5, "until": 2.2, "name": "second_shot"},
        ],
    }), encoding="utf-8")

    otio_p = tmp_path / "proj.otio"
    fcpxml_p = tmp_path / "proj.fcpxml"
    xml_p = tmp_path / "proj.xml"
    jy_dir = tmp_path / "jy_draft"

    res_otio = export.export_timeline("otio", otio_p, shots=shots_p, music=wav, fps=30, captions=sp_json)
    assert res_otio["captions"] == 1
    otio_doc = json.loads(otio_p.read_text(encoding="utf-8"))
    tracks = otio_doc["tracks"]["children"]
    v_clip = tracks[0]["children"][0]
    assert v_clip["effects"][0]["OTIO_SCHEMA"] == "LinearTimeWarp.1"
    assert v_clip["effects"][0]["time_scalar"] == 2.0
    t_names = [t["name"] for t in tracks]
    assert any("clip_audio" in n for n in t_names)
    assert any("sfx" in n for n in t_names)
    assert "Captions" in t_names
    assert any(tmp_path.rglob("*riser*.wav"))

    export.export_timeline("fcpxml", fcpxml_p, shots=shots_p, music=wav, fps=30, captions=sp_json)
    fcpxml_txt = fcpxml_p.read_text(encoding="utf-8")
    ET.fromstring(fcpxml_txt)
    assert "<timeMap>" in fcpxml_txt
    assert "<caption" in fcpxml_txt

    export.export_timeline("premiere", xml_p, shots=shots_p, music=wav, fps=30, captions=sp_json)
    xml_txt = xml_p.read_text(encoding="utf-8")
    ET.fromstring(xml_txt)
    assert "<effectid>timeremap</effectid>" in xml_txt
    assert "<generatoritem" in xml_txt

    export.export_timeline("jianying", jy_dir, shots=shots_p, music=wav, fps=30, captions=sp_json)
    jy_content = json.loads((jy_dir / "draft_content.json").read_text(encoding="utf-8"))
    v_seg0 = next(t["segments"][0] for t in jy_content["tracks"] if t["type"] == "video")
    assert v_seg0["speed"] == 2.0
    assert len(jy_content["materials"]["texts"]) == 1
    assert any(t["type"] == "text" for t in jy_content["tracks"])
    assert any(jy_dir.rglob("*riser*.wav"))


@needs_ffmpeg
def test_repair_missed_split_flat_hierarchy_and_draft(tmp_path):
    song = synth.groove_song(120.0, 0.2, bars=3)
    wav = tmp_path / "music.wav"
    media.write_wav(wav, song.render(), song.sr)

    c1 = tmp_path / "c1.mp4"
    c2 = tmp_path / "c2.mp4"
    synth.render_video(c1, 30, 2.5, lambda f: 0, size=(128, 72))
    synth.render_video(c2, 30, 2.5, lambda f: 3, size=(128, 72))

    shots_p = tmp_path / "shots.json"
    shots_p.write_text(json.dumps({
        "fps": 30,
        "width": 128,
        "height": 72,
        "music": "music.wav",
        "shots": [
            {"src": "c1.mp4", "until": 1.2, "name": "s1"},
            {"src": "c2.mp4", "until": 2.7, "name": "s2"},
        ],
    }), encoding="utf-8")

    # Part A: flat_hierarchy -> upgrades shot fx='flash' and renders with --draft
    chk_flat = {
        "video": {"fps": 30, "width": 128, "height": 72},
        "summary": {"problems": 1},
        "problems": [{
            "t": 1.2, "frame": 36, "what": "flat_hierarchy",
            "fix": {"action": "strengthen_visual", "target_frame": 36},
            "moment": {"frame": 36, "t": 1.2, "name": "s2", "kind": "cut", "weight": 2},
        }],
    }
    flat_out = tmp_path / "flat_fixed.json"
    flat_mp4 = tmp_path / "flat_fixed.mp4"
    res_flat = repair.repair_shots(shots_p, flat_out, check_report=chk_flat, music=wav, render_out=flat_mp4, draft=True)
    assert any(c["action"] == "boost_visual" for c in res_flat["changes"])
    assert json.loads(flat_out.read_text(encoding="utf-8"))["shots"][1]["fx"] == "flash"
    assert flat_mp4.is_file()

    # Part B: missed tier-1 hit mid-shot -> splits long shot with fx='flash'
    chk_missed = {
        "video": {"fps": 30, "width": 128, "height": 72},
        "summary": {"problems": 1},
        "problems": [{
            "t": 1.9, "frame": 57, "what": "missed",
            "fix": {"action": "add_moment", "target_frame": 57},
        }],
    }
    missed_out = tmp_path / "missed_fixed.json"
    res_missed = repair.repair_shots(shots_p, missed_out, check_report=chk_missed, music=wav)
    assert any(c["action"] == "split_missed" for c in res_missed["changes"])
    patched_shots = json.loads(missed_out.read_text(encoding="utf-8"))["shots"]
    assert len(patched_shots) == 3
    assert patched_shots[2]["fx"] == "flash"


@needs_ffmpeg
def test_scan_aspect_crop_box_and_lookalike_avoidance(tmp_path):
    mdir = tmp_path / "footage"
    mdir.mkdir()
    # Two lookalike clips with identical scene color (PALETTE[0]) + one contrasting clip (PALETTE[3])
    synth.render_video(mdir / "blue_1.mp4", 30, 1.8, lambda f: 0, size=(160, 90))
    synth.render_video(mdir / "blue_2.mp4", 30, 1.8, lambda f: 0, size=(160, 90))
    synth.render_video(mdir / "gold_1.mp4", 30, 1.8, lambda f: 3, size=(160, 90))

    song = synth.groove_song(120.0, 0.2, bars=3)
    wav = tmp_path / "music.wav"
    media.write_wav(wav, song.render(), song.sr)

    sheet_png = tmp_path / "sheet_9_16.png"
    shots_p = tmp_path / "shots_9_16.json"
    assert cli.main([
        "scan", str(mdir), "--fps", "30", "--aspect", "9:16",
        "--sheet", str(sheet_png), "--match", str(wav), "--out", str(shots_p),
    ]) == 0

    assert sheet_png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    native_w = media.probe(sheet_png)["video"]["width"]
    sheet_rgb = media.grab_frames(sheet_png, [0], 30.0, width=native_w)[0]
    cyan_mask = (sheet_rgb[..., 0] < 90) & (sheet_rgb[..., 1] > 205) & (sheet_rgb[..., 2] > 235)
    assert int(cyan_mask.sum()) >= 100

    matched = json.loads(shots_p.read_text(encoding="utf-8"))
    shots = matched["shots"]
    assert all(s.get("crop") == "auto" or s.get("focus") for s in shots)
    # With contrasting gold_1 available, consecutive shots shouldn't reuse the same source back-to-back
    for a, b in zip(shots, shots[1:]):
        assert a["src"] != b["src"]


@needs_ffmpeg
def test_mcp_v03_new_tools(tmp_path):
    sp_json = tmp_path / "sp.json"
    sp_json.write_text(json.dumps({
        "segments": [{"start": 0.2, "end": 1.0, "text": "Hello MCP captions"}],
    }), encoding="utf-8")
    cap_ass = tmp_path / "mcp.ass"

    ref_mp4 = tmp_path / "ref.mp4"
    synth.render_video(ref_mp4, 30, 2.0, lambda f: 0 if f < 30 else 2, size=(128, 72))
    st_json = tmp_path / "mcp_style.json"

    sr = 44100
    talk = np.zeros(int(2.4 * sr))
    talk[int(0.1 * sr) : int(0.6 * sr)] = 0.25 * np.sin(2 * np.pi * 300.0 * np.arange(int(0.5 * sr)) / sr)
    talk[int(1.6 * sr) : int(2.1 * sr)] = 0.25 * np.sin(2 * np.pi * 300.0 * np.arange(int(0.5 * sr)) / sr)
    talk_wav = tmp_path / "talk.wav"
    media.write_wav(talk_wav, talk, sr)
    trimmed_wav = tmp_path / "trimmed.wav"

    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "kadian_captions", "arguments": {"speech": str(sp_json), "out": str(cap_ass)}}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "kadian_style", "arguments": {"video": str(ref_mp4), "out": str(st_json)}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "kadian_trim_silence", "arguments": {"src": str(talk_wav), "out": str(trimmed_wav)}}},
    ]
    in_buf = io.StringIO("\n".join(json.dumps(r) for r in requests) + "\n")
    out_buf = io.StringIO()
    assert mcp_server.serve_stdio(in_buf, out_buf) == 0

    resps = {obj["id"]: obj for obj in (json.loads(ln) for ln in out_buf.getvalue().splitlines() if ln.strip())}
    assert resps[1]["result"]["serverInfo"]["version"] == "0.3.0"
    for idx in (2, 3, 4):
        assert resps[idx]["result"]["isError"] is False
    assert cap_ass.is_file()
    assert st_json.is_file()
    assert trimmed_wav.is_file()
    trim_payload = json.loads(resps[4]["result"]["content"][0]["text"])
    assert trim_payload["saved_s"] >= 0.4
