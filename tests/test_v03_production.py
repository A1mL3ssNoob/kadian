"""Tests for v0.3.0 production features:
- Zero-config built-in procedural SFX (builtin:riser/whoosh/sub_drop/hit/tick)
- ITU-R BS.1770-4 LUFS metering, normalization, and dialogue/BGM auto-balancing
- Dead-air silence trimmer with transcript timestamp remapping
- Still-image camera motion, grid-preserving xfade transitions, and 640p --draft mode
- Smart saliency focus / crop="auto" reframing
"""
import json
import struct
import zlib

import numpy as np

from kadian import assemble, audioedit, check, cli, media, synth, visual

from .conftest import needs_ffmpeg


def _write_png(path, rgb: np.ndarray) -> None:
    """Write a uint8 (H, W, 3) RGB array as an uncompressed/zlib PNG without external libs."""
    h, w, _ = rgb.shape
    raw = b"".join(b"\x00" + rgb[y].astype(np.uint8).tobytes() for y in range(h))

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw)) + _chunk(b"IEND", b"")
    path.write_bytes(png)


def _sine_wav(path, dur: float, freq: float = 220.0, gain: float = 0.05, sr: int = 44100):
    t = np.arange(int(round(dur * sr))) / sr
    y = gain * np.sin(2 * np.pi * freq * t)
    media.write_wav(path, y, sr)


@needs_ffmpeg
def test_builtin_sfx_and_assemble_beat_peak(tmp_path):
    sr = 44100
    for kind in audioedit.BUILTIN_SFX:
        spec = f"builtin:{kind}"
        assert audioedit.is_builtin_sfx(spec)
        y, meta = audioedit.synth_builtin_sfx(spec, sr=sr)
        assert y.ndim == 2 and y.shape[1] == 2 and len(y) > int(0.05 * sr)
        assert float(np.abs(y).max()) > 0.2
        anc = audioedit.measure_sfx_anchor(spec)
        if kind == "riser":
            assert anc["anchor_t"] > meta["duration"] * 0.65
        elif kind == "whoosh":
            assert 0.15 * meta["duration"] <= anc["anchor_t"] <= 0.85 * meta["duration"]
        else:
            assert anc["anchor_t"] <= 0.15

    bgm_p = tmp_path / "bgm.wav"
    _sine_wav(bgm_p, dur=3.5, freq=110.0, gain=0.04, sr=sr)
    c1 = tmp_path / "c1.mp4"
    c2 = tmp_path / "c2.mp4"
    synth.render_video(c1, 30, 1.8, lambda f: 0, size=(128, 72))
    synth.render_video(c2, 30, 1.8, lambda f: 2, size=(128, 72))

    spec = {
        "fps": 30,
        "width": 128,
        "height": 72,
        "music": "bgm.wav",
        "music_gain": 0.25,
        "sfx": [{"at": 1.5, "src": "builtin:whoosh", "gain": 0.9}],
        "shots": [
            {"src": "c1.mp4", "until": 1.5, "name": "s1"},
            {"src": "c2.mp4", "until": 3.0, "name": "s2"},
        ],
    }
    out_mp4 = tmp_path / "builtin_sfx.mp4"
    res = assemble.assemble(spec, out_mp4, base_dir=tmp_path)
    assert len(res["sfx_placed"]) == 1
    assert res["sfx_placed"][0]["src"] == "builtin:whoosh"

    rendered_y = media.load_audio(out_mp4, sr, channels=1)
    win = int(0.015 * sr)
    sm = np.convolve(np.abs(rendered_y), np.ones(win) / win, mode="same")
    peak_t = float(np.argmax(sm) / sr)
    assert abs(peak_t - 1.50) <= 0.030


@needs_ffmpeg
def test_lufs_metering_normalization_and_auto_balance(tmp_path):
    sr = 44100
    t = np.arange(int(2.0 * sr)) / sr
    quiet = np.column_stack([0.05 * np.sin(2 * np.pi * 440.0 * t)] * 2)
    raw_lufs = audioedit.measure_lufs(quiet, sr)
    assert -35.0 < raw_lufs < -20.0

    norm_y, meta = audioedit.normalize_lufs(quiet, target_lufs=-14.0, sr=sr)
    assert abs(meta["after_lufs"] - (-14.0)) <= 0.5
    assert float(np.abs(norm_y).max()) <= 0.90

    # Dialogue + loud BGM -> auto_balance hits -14 LUFS total with ducking active
    vo_sig = np.zeros(int(2.2 * sr))
    v0, v1 = int(0.2 * sr), int(1.6 * sr)
    vo_sig[v0:v1] = 0.12 * np.sin(2 * np.pi * 280.0 * (np.arange(v1 - v0) / sr))
    vo_wav = tmp_path / "vo.wav"
    media.write_wav(vo_wav, vo_sig, sr)

    music_wav = tmp_path / "music.wav"
    _sine_wav(music_wav, dur=2.5, freq=130.0, gain=0.75, sr=sr)

    mix_y, mix_meta = audioedit.mix_audio_bed(
        2.2, sr=sr, music=music_wav, voiceover={"src": str(vo_wav)},
        auto_balance=True, target_lufs=-14.0,
    )
    assert mix_meta["loudness"] is not None
    assert abs(mix_meta["loudness"]["after_lufs"] - (-14.0)) <= 0.6
    assert mix_meta["ducking"] is not None
    assert mix_meta["ducking"]["min_gain_db"] <= -3.0
    assert float(np.abs(mix_y).max()) <= 0.92


@needs_ffmpeg
def test_trim_silence_and_speech_remap_cli(tmp_path):
    sr = 44100
    total_n = int(3.6 * sr)
    y = np.zeros(total_n, dtype=np.float64)
    # Two voiced bursts separated by a 1.4s silent dead-air gap (1.0s .. 2.4s)
    for a, b in ((0.2, 1.0), (2.4, 3.2)):
        i0, i1 = int(a * sr), int(b * sr)
        tt = np.arange(i1 - i0) / sr
        y[i0:i1] = 0.30 * np.sin(2 * np.pi * 320.0 * tt)

    src_wav = tmp_path / "talk_raw.wav"
    media.write_wav(src_wav, y, sr)
    sp_in = tmp_path / "speech_in.json"
    sp_in.write_text(json.dumps({
        "segments": [
            {"id": 0, "start": 0.2, "end": 1.0, "text": "First burst",
             "words": [{"word": "First", "start": 0.2, "end": 0.55}, {"word": "burst", "start": 0.6, "end": 1.0}]},
            {"id": 1, "start": 2.4, "end": 3.2, "text": "Second burst",
             "words": [{"word": "Second", "start": 2.4, "end": 2.78}, {"word": "burst", "start": 2.82, "end": 3.2}]},
        ],
    }), encoding="utf-8")

    out_wav = tmp_path / "talk_trimmed.wav"
    sp_out = tmp_path / "speech_remapped.json"
    rep_json = tmp_path / "trim_report.json"

    assert cli.main([
        "trim-silence", str(src_wav), "--out", str(out_wav),
        "--speech", str(sp_in), "--speech-out", str(sp_out),
        "--json", str(rep_json),
    ]) == 0

    rep = json.loads(rep_json.read_text(encoding="utf-8"))
    assert rep["saved_s"] >= 0.90
    assert rep["duration"] <= 2.70
    assert out_wav.is_file()
    remapped = json.loads(sp_out.read_text(encoding="utf-8"))
    assert remapped["segments"][1]["start"] < 1.65


@needs_ffmpeg
def test_still_motion_xfade_transitions_and_draft_mode(tmp_path):
    song = synth.groove_song(120.0, 0.2, bars=3)  # beats at 0.2, 0.7, 1.2, 1.7, 2.2, 2.7...
    wav = tmp_path / "music.wav"
    media.write_wav(wav, song.render(), song.sr)

    # 160x90 textured gradient PNG for visible zoom_in motion
    yy, xx = np.mgrid[0:90, 0:160]
    still_rgb = np.zeros((90, 160, 3), dtype=np.uint8)
    still_rgb[..., 0] = (40 + (xx * 180) // 160).astype(np.uint8)
    still_rgb[..., 1] = (40 + (yy * 160) // 90).astype(np.uint8)
    still_rgb[..., 2] = 180
    still_rgb[25:65, 55:105] = (240, 230, 80)
    still_png = tmp_path / "hero.png"
    _write_png(still_png, still_rgb)

    src_a = tmp_path / "clip_a.mp4"
    src_b = tmp_path / "clip_b.mp4"
    synth.render_video(src_a, 30, 2.0, lambda f: 1, size=(160, 90))
    synth.render_video(src_b, 30, 2.0, lambda f: 3, size=(160, 90))

    spec = {
        "fps": 30,
        "width": 160,
        "height": 90,
        "music": "music.wav",
        "shots": [
            {"src": "hero.png", "until": 1.20, "motion": "zoom_in", "name": "hero"},
            {"src": "clip_a.mp4", "until": 2.20, "transition": "dissolve", "transition_ms": 200, "name": "a"},
            {"src": "clip_b.mp4", "until": 3.20, "transition": "fadeblack", "transition_ms": 200, "name": "b"},
        ],
    }
    out_mp4 = tmp_path / "xfade.mp4"
    plan_p = tmp_path / "xfade.plan.json"
    res = assemble.assemble(spec, out_mp4, plan_out=plan_p, base_dir=tmp_path)

    assert res["frames"] == 96
    probe = media.probe(out_mp4)
    assert abs(probe["duration"] - 3.20) <= 0.05
    assert visual.analyze(out_mp4).n == 96

    # Verify zoom_in actually moves the still image over shot 1 frames
    still_frames = media.grab_frames(out_mp4, [1, 32], 30.0)
    assert len(still_frames) == 2
    assert float(np.abs(still_frames[1].astype(float) - still_frames[0].astype(float)).mean()) > 1.0

    # Zero drift check: fadeblack transition shouldn't miss or drift timing
    rep, _, _ = check.run(out_mp4, plan_p, music=wav)
    prob_kinds = [p["what"] for p in check.problems(rep)]
    assert "off_beat" not in prob_kinds
    assert "missed" not in prob_kinds

    # Draft mode caps resolution <= 640px cleanly
    draft_mp4 = tmp_path / "draft.mp4"
    d_res = assemble.assemble(spec, draft_mp4, width=1920, height=1080, draft=True, base_dir=tmp_path)
    assert d_res["draft"] is True
    assert max(d_res["width"], d_res["height"]) <= 640
    assert d_res["frames"] == 96


@needs_ffmpeg
def test_smart_focus_and_auto_crop_keeps_subject_in_frame(tmp_path):
    # 160x90 landscape PNG: dark background with a bright subject on far right edge
    rgb = np.full((90, 160, 3), (15, 15, 20), dtype=np.uint8)
    rgb[15:75, 125:156] = (250, 250, 250)
    img_p = tmp_path / "right_subject.png"
    _write_png(img_p, rgb)

    out_center = tmp_path / "portrait_center.mp4"
    out_auto = tmp_path / "portrait_auto.mp4"

    assemble.assemble(
        {"fps": 30, "width": 72, "height": 128, "fit": "cover", "shots": [{"src": str(img_p), "until": 1.0}]},
        out_center,
    )
    res_auto = assemble.assemble(
        {"fps": 30, "width": 72, "height": 128, "fit": "cover", "shots": [{"src": str(img_p), "until": 1.0, "crop": "auto"}]},
        out_auto,
    )

    assert res_auto["shots"][0]["focus"][0] > 0.65
    f_center = media.grab_frames(out_center, [10], 30.0)[0]
    f_auto = media.grab_frames(out_auto, [10], 30.0)[0]
    assert float(f_auto.mean()) > 40.0
    assert float(f_center.mean()) < 25.0
