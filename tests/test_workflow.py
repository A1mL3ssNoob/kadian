"""End-to-end tests for the AI-autonomous beat-sync workflow:
brief -> conform -> clip -> plan pre-check -> assemble -> check --strict --sheets -> preview.
"""
import json
import subprocess

import numpy as np

from kadian import assemble, audioedit, check, cli, media, sheet, synth, visual

from .conftest import needs_ffmpeg


@needs_ffmpeg
def test_brief_and_plan_cli(demo, tmp_path):
    d = demo["dir"]
    brief_json = tmp_path / "brief.json"
    plan_json = tmp_path / "plan.json"
    assert cli.main(["brief", str(d / "music.wav"), "--fps", "30", "--pace", "medium",
                     "--plan-out", str(plan_json), "--json", str(brief_json)]) == 0
    b = json.loads(brief_json.read_text(encoding="utf-8"))
    assert abs(b["tempo"]["bpm"] - 118.4) < 0.02
    assert any(x["bar"] == 8 for x in b["drops"])
    assert any(x["from_bar"] == 7 and x["before_drop"] for x in b["breaks"])
    assert plan_json.is_file()

    # Pre-render plan check on the drafted plan should pass cleanly
    assert cli.main(["plan", str(d / "music.wav"), "--check", str(plan_json), "--fps", "30", "--strict"]) == 0


@needs_ffmpeg
def test_conform_bars_and_duration_keep_grid_intact(demo, tmp_path):
    d = demo["dir"]
    out_bars = tmp_path / "bars.wav"
    res_json = tmp_path / "bars.json"
    assert cli.main(["conform", str(d / "music.wav"), "--bars", "1-4,8-12", "--out", str(out_bars), "--json", str(res_json)]) == 0
    res = json.loads(res_json.read_text(encoding="utf-8"))
    assert res["bars_kept"] == 9
    assert len(res["joins"]) == 1
    assert res["verify"]["grid_ok"] is True
    assert abs(res["verify"]["bpm"] - 118.4) < 0.05
    assert res["verify"]["residual_ms"] < 5.0

    # Auto-duration mode should shorten ~25s track to ~15s while keeping the drop and valid grid
    out_dur = tmp_path / "short.wav"
    res2 = audioedit.conform(d / "music.wav", out_dur, duration=15.0)
    assert res2["verify"]["grid_ok"] is True
    assert 12.0 <= res2["duration"] <= 18.0


@needs_ffmpeg
def test_check_flags_av_offset_and_fails_strict(tmp_path):
    song = synth.groove_song(118.4, 0.23, bars=4)
    wav = tmp_path / "m.wav"
    media.write_wav(wav, song.render(), song.sr)
    vid = tmp_path / "v.mp4"
    # Clean cuts matching the music file clock
    cut_f = int(round(song.t(3) * 30))
    synth.render_video(vid, 30, 8.5, lambda f: 1 if f >= cut_f else 0, size=(128, 72))
    muxed = tmp_path / "desync.mov"
    subprocess.run(
        [media._tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-i", str(vid), "-itsoffset", "0.15", "-i", str(wav),
         "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "pcm_s16le", str(muxed)],
        check=True, stdin=subprocess.DEVNULL,
    )
    plan_p = tmp_path / "plan.json"
    plan_p.write_text(json.dumps({"fps": 30, "moments": [{"t": round(song.t(3), 4), "name": "bar 3", "kind": "cut"}]}), encoding="utf-8")

    out_json = tmp_path / "chk.json"
    code = cli.main(["check", str(muxed), "--plan", str(plan_p), "--music", str(wav), "--json", str(out_json), "--strict"])
    assert code == 1
    data = json.loads(out_json.read_text(encoding="utf-8"))
    assert data["summary"]["av_sync_error"] is True
    assert any(p["what"] == "av_offset" and p["fix"]["action"] == "shift_audio" for p in data["problems"])


@needs_ffmpeg
def test_check_quality_rules_and_diagnostic_sheets(demo, tmp_path):
    # 1) Diagnostic sheets + structured fix hints on demo
    d = demo["dir"]
    sheets_dir = tmp_path / "diag"
    out_json = tmp_path / "demo_check.json"
    code = cli.main(["check", str(d / "video.mp4"), "--plan", str(d / "plan.json"), "--music", str(d / "music.wav"),
                     "--sheets", str(sheets_dir), "--json", str(out_json), "--strict"])
    assert code == 1
    data = json.loads(out_json.read_text(encoding="utf-8"))
    assert len(data["sheets"]) >= 3
    for s in data["sheets"]:
        assert open(s["path"], "rb").read(8) == b"\x89PNG\r\n\x1a\n"
    assert all("fix" in p for p in data["problems"])

    # 2) Crowded cuts + flat_hierarchy + monotonous beat pulsing
    song = synth.groove_song(120.0, 0.2, bars=4)
    wav = tmp_path / "g.wav"
    media.write_wav(wav, song.render(), song.sr)

    # Monotonous pulsing video: a UI card bounces on every beat for 16 beats with zero scene cuts
    beat_frames = [int(round(song.t(b, bt) * 30)) for b in range(1, 5) for bt in (1, 2, 3, 4)]

    def pulse(img, f):
        s = 36
        for bf in beat_frames:
            if 0 <= f - bf <= 3:
                s = 36 + (4 - (f - bf)) * 3
        synth._box(img, 50, 20, s, (240, 240, 240))

    mono_vid = tmp_path / "mono.mp4"
    synth.render_video(mono_vid, 30, 8.5, lambda f: 0, overlays=(pulse,), audio=wav, size=(160, 90))
    r_mono, _, _ = check.run(mono_vid, [], music=wav)
    assert any(p["what"] == "monotonous" for p in check.problems(r_mono))

    # Flat hierarchy + crowded cuts: 3 hard cuts on weight=1, weak tiny box on weight=2 drop, plus a 100ms crowded cut
    c1, c2, c3, drop_f = [int(round(song.t(b) * 30)) for b in (1, 2, 3, 4)]

    def weak_drop(img, f):
        if f >= drop_f:
            img[:] = np.clip(img + 10, 0, 255)

    hier_vid = tmp_path / "hier.mp4"
    synth.render_video(hier_vid, 30, 8.5, lambda f: sum(1 for c in (c1, c2, c3) if f >= c), overlays=(weak_drop,), audio=wav, size=(160, 90))
    plan_h = [
        {"t": song.t(1), "name": "cut 1", "kind": "cut", "weight": 1},
        {"t": song.t(2), "name": "cut 2", "kind": "cut", "weight": 1},
        {"t": song.t(2) + 0.1, "name": "crowded cut", "kind": "cut", "weight": 1},
        {"t": song.t(3), "name": "cut 3", "kind": "cut", "weight": 1},
        {"t": song.t(4), "name": "weak drop", "kind": "hit", "weight": 2},
    ]
    r_h, _, _ = check.run(hier_vid, plan_h, music=wav)
    whats = {p["what"] for p in check.problems(r_h)}
    assert "crowded" in whats
    assert "flat_hierarchy" in whats


@needs_ffmpeg
def test_rgb_isoluminant_color_cut_is_detected(tmp_path):
    # Two colors with almost identical luminance (~100), pure hue swap at frame 30
    # 0.299*220 + 0.587*58 + 0.114*0 = 99.8 vs 0.299*0 + 0.587*140 + 0.114*154 = 99.7
    w, h, n, fps = 96, 54, 60, 30
    raw = tmp_path / "iso.raw"
    with raw.open("wb") as f:
        c0 = np.full((h, w, 3), (220, 58, 0), np.uint8).tobytes()
        c1 = np.full((h, w, 3), (0, 140, 154), np.uint8).tobytes()
        for k in range(n):
            f.write(c0 if k < 30 else c1)
    vid = tmp_path / "iso.mp4"
    subprocess.run(
        [media._tool("ffmpeg"), "-nostdin", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{w}x{h}", "-r", str(fps), "-i", str(raw),
         "-filter_threads", "1", "-threads", "1", "-c:v", "libx264", "-x264-params", "threads=1:lookahead-threads=1",
         "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", str(vid)],
        check=True, stdin=subprocess.DEVNULL,
    )
    pic = visual.analyze(vid)
    assert any(e["frame"] == 30 and e["kind"] == "cut" for e in pic.events)


@needs_ffmpeg
def test_clip_scanner_finds_active_bounds_internal_cut_and_peak(tmp_path):
    # 10 black leading frames, steady scene with action peak at frame 35, internal cut at frame 60
    def draw_clip(img, f):
        if f < 10:
            img[:] = 0
        elif f == 35:
            synth._box(img, 30, 15, 55, (255, 255, 255))

    clip = tmp_path / "src_clip.mp4"
    synth.render_video(clip, 30, 3.0, lambda f: 1 if f >= 60 else 0, overlays=(draw_clip,), size=(160, 90))
    out_json = tmp_path / "clip.json"
    assert cli.main(["clip", str(clip), "--fps", "30", "--json", str(out_json)]) == 0
    info = json.loads(out_json.read_text(encoding="utf-8"))
    assert info["active"]["start_frame"] >= 10
    assert any(c["frame"] == 60 for c in info["internal_cuts"])
    assert any(abs(p["frame"] - 35) <= 1 for p in info["action_peaks"])


@needs_ffmpeg
def test_end_to_end_assemble_and_preview_pass_strict_check(tmp_path):
    # Build a clean 4-bar track + 2 video clips + 1 still PNG image
    song = synth.groove_song(120.0, 0.2, bars=4)
    wav = tmp_path / "track.wav"
    media.write_wav(wav, song.render(), song.sr)

    c1 = tmp_path / "clip1.mp4"
    c2 = tmp_path / "clip2.mp4"
    # clip2 has an explicit visual flash peak at t = 1.0s (frame 30) that we'll align to bar 3 beat 3!
    def peak_at_1s(img, f):
        if f == 30:
            synth._box(img, 20, 10, 70, (255, 255, 255))

    synth.render_video(c1, 30, 4.0, lambda f: 0, size=(160, 90))
    synth.render_video(c2, 30, 4.0, lambda f: 2, overlays=(peak_at_1s,), size=(160, 90))
    still = tmp_path / "card.png"
    sheet.write_png(still, np.full((90, 160, 3), (40, 160, 110), np.uint8))

    shots = {
        "fps": 30,
        "width": 160,
        "height": 90,
        "fit": "cover",
        "music": str(wav),
        "shots": [
            {"src": str(c1), "in": 0.2, "until": round(song.t(2), 4), "name": "opening"},
            {"src": str(c2), "align_source_t": 1.0, "align_video_t": round(song.t(2, 3), 4), "until": round(song.t(3), 4), "name": "action shot"},
            {"src": str(still), "until": round(song.t(4), 4), "name": "card"},
            {"src": str(c1), "in": 0.0, "until": round(song.t(5), 4), "name": "outro"},
        ],
    }
    shots_p = tmp_path / "shots.json"
    shots_p.write_text(json.dumps(shots), encoding="utf-8")
    out_mp4 = tmp_path / "final.mp4"
    plan_p = tmp_path / "plan.json"

    assert cli.main(["assemble", str(shots_p), "--out", str(out_mp4), "--plan-out", str(plan_p)]) == 0
    assert out_mp4.is_file() and plan_p.is_file()

    # Every cut + aligned peak must land cleanly and pass --strict!
    r, _, _ = check.run(out_mp4, plan_p, music=wav)
    assert r["summary"]["cuts_on_frame"] == r["summary"]["cuts"] == 3
    assert r["summary"]["hits_on_time"] == r["summary"]["hits"] == 1
    assert r["summary"]["music_off"] == 0
    assert r["summary"]["av_sync_error"] is False

    # Quick click-track review preview works in ~1s with -c:v copy
    prev_mp4 = tmp_path / "preview.mp4"
    assert cli.main(["preview", str(out_mp4), "--out", str(prev_mp4)]) == 0
    pinfo = media.probe(prev_mp4)
    assert pinfo["video"] is not None and pinfo["audio"] is not None
    assert abs(pinfo["duration"] - r["video"]["duration"]) < 0.15
