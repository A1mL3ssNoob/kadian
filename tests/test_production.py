"""Tests for production-grade assembly features:
- Anchor-aligned SFX mixing (riser end / whoosh peak landing on beat)
- Grid-preserving visual FX (flash, flash_black, punch, whip)
- Constant speed, 'fit', and analytic speed_ramp ('ramp_in', 'ramp_out', 'impact')
- Clip audio retention, J/L-cut bleed, voiceover, and BGM auto-ducking
"""
import json
import subprocess

import numpy as np

from kadian import assemble, audioedit, check, media, synth, visual

from .conftest import needs_ffmpeg


def _sine_wav(path, dur: float, freq: float = 440.0, gain: float = 0.2, sr: int = 44100):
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
def test_sfx_anchor_alignment_and_assemble_mix(tmp_path):
    sr = 44100
    # 1) Riser: 0.50s signal peaking near the end (0.46s)
    t_r = np.arange(int(0.50 * sr)) / sr
    riser_y = np.exp(-((t_r - 0.46) / 0.03) ** 2) * np.sin(2 * np.pi * (220 + 600 * t_r) * t_r)
    riser_p = tmp_path / "riser.wav"
    media.write_wav(riser_p, riser_y, sr)
    r_info = audioedit.measure_sfx_anchor(riser_p, align="end")
    assert 0.42 <= r_info["anchor_t"] <= 0.495

    # 2) Whoosh: 0.50s symmetric burst peaking at 0.25s
    t_w = np.arange(int(0.50 * sr)) / sr
    whoosh_y = 0.8 * np.exp(-((t_w - 0.25) / 0.025) ** 2) * np.sin(2 * np.pi * 880 * t_w)
    whoosh_p = tmp_path / "whoosh.wav"
    media.write_wav(whoosh_p, whoosh_y, sr)
    w_info = audioedit.measure_sfx_anchor(whoosh_p, align="peak")
    assert abs(w_info["anchor_t"] - 0.25) < 0.02

    # 3) Assemble with quiet pad bed and whoosh aimed cleanly at 1.500s cut
    bgm_p = tmp_path / "bgm.wav"
    _sine_wav(bgm_p, dur=3.5, freq=110.0, gain=0.05, sr=sr)

    c1 = tmp_path / "c1.mp4"
    c2 = tmp_path / "c2.mp4"
    synth.render_video(c1, 30, 1.8, lambda f: 0, size=(128, 72))
    synth.render_video(c2, 30, 1.8, lambda f: 2, size=(128, 72))

    spec = {
        "fps": 30,
        "width": 128,
        "height": 72,
        "music": "bgm.wav",
        "music_gain": 0.2,
        "sfx": [{"at": 1.5, "src": "whoosh.wav", "align": "peak", "gain": 0.9}],
        "shots": [
            {"src": "c1.mp4", "until": 1.5, "name": "s1"},
            {"src": "c2.mp4", "until": 3.0, "name": "s2"},
        ],
    }
    out_mp4 = tmp_path / "sfx_out.mp4"
    res = assemble.assemble(spec, out_mp4, base_dir=tmp_path)
    assert len(res["sfx_placed"]) == 1

    # Verify mixed audio peak in rendered MP4 sits right on 1.500s
    rendered_y = media.load_audio(out_mp4, sr, channels=1)
    env = np.abs(rendered_y)
    # Smooth slightly with 10ms boxcar
    win = int(0.01 * sr)
    sm = np.convolve(env, np.ones(win) / win, mode="same")
    peak_t = float(np.argmax(sm) / sr)
    assert abs(peak_t - 1.50) <= 0.020


@needs_ffmpeg
def test_grid_preserving_fx_and_speed_ramps_pass_check(tmp_path):
    song = synth.groove_song(120.0, 0.2, bars=3)  # beats at 0.2, 0.7, 1.2, 1.7, 2.2, 2.7...
    wav = tmp_path / "music.wav"
    media.write_wav(wav, song.render(), song.sr)

    # Create two clean 2.0s single-scene source clips (rich gradient + moving box for whip/punch visibility)
    src_a = tmp_path / "src_a.mp4"
    src_b = tmp_path / "src_b.mp4"
    synth.render_video(src_a, 30, 2.0, lambda f: 0, size=(128, 72))
    synth.render_video(src_b, 30, 2.0, lambda f: 3, size=(128, 72))

    # 5 cuts placed on exact beats: 0.7, 1.2, 1.7, 2.2, end at 2.7
    cuts = [round(song.t(1, b), 4) for b in (2, 3, 4)] + [round(song.t(2, 1), 4), round(song.t(2, 2), 4)]
    expected_frames = int(round(cuts[4] * 30))

    # Test 1: all FX kinds preserve frame count and exact cut landing
    spec_fx = {
        "fps": 30,
        "width": 128,
        "height": 72,
        "music": "music.wav",
        "shots": [
            {"src": "src_a.mp4", "until": cuts[0], "name": "intro"},
            {"src": "src_b.mp4", "until": cuts[1], "name": "flash_cut", "fx": "flash"},
            {"src": "src_a.mp4", "until": cuts[2], "name": "black_cut", "fx": "flash_black"},
            {"src": "src_b.mp4", "until": cuts[3], "name": "punch_cut", "fx": "punch"},
            {"src": "src_a.mp4", "until": cuts[4], "name": "whip_cut", "fx": "whip"},
        ],
    }
    fx_mp4 = tmp_path / "fx.mp4"
    fx_plan = tmp_path / "fx.plan.json"
    res_fx = assemble.assemble(spec_fx, fx_mp4, plan_out=fx_plan, base_dir=tmp_path)
    assert res_fx["frames"] == expected_frames
    assert visual.analyze(fx_mp4, fps=30).n == expected_frames

    rep_fx, _, _ = check.run(fx_mp4, fx_plan, music=wav)
    assert rep_fx["summary"]["problems"] == 0, rep_fx["problems"]

    # Test 2: constant speed, 'fit', and all speed_ramp modes preserve grid
    spec_spd = {
        "fps": 30,
        "width": 128,
        "height": 72,
        "music": "music.wav",
        "shots": [
            {"src": "src_a.mp4", "until": cuts[0], "name": "const_fast", "speed": 1.5},
            {"src": "src_b.mp4", "until": cuts[1], "name": "fit_shot", "speed": "fit"},
            {"src": "src_a.mp4", "until": cuts[2], "name": "ramp_in_shot", "speed_ramp": "ramp_in"},
            {"src": "src_b.mp4", "until": cuts[3], "name": "ramp_out_shot", "speed_ramp": "ramp_out"},
            {"src": "src_a.mp4", "until": cuts[4], "name": "impact_shot", "speed_ramp": {"mode": "impact", "strength": 0.5}},
        ],
    }
    spd_mp4 = tmp_path / "spd.mp4"
    spd_plan = tmp_path / "spd.plan.json"
    res_spd = assemble.assemble(spec_spd, spd_mp4, plan_out=spd_plan, base_dir=tmp_path)
    assert res_spd["frames"] == expected_frames
    assert visual.analyze(spd_mp4, fps=30).n == expected_frames

    rep_spd, _, _ = check.run(spd_mp4, spd_plan, music=wav)
    assert rep_spd["summary"]["problems"] == 0, rep_spd["problems"]


@needs_ffmpeg
def test_clip_audio_jl_cut_and_voiceover_auto_ducking(tmp_path):
    sr = 44100
    # Continuous BGM tone at 110 Hz
    bgm_p = tmp_path / "bgm.wav"
    _sine_wav(bgm_p, dur=4.0, freq=110.0, gain=0.4, sr=sr)

    # Voiceover active strictly in [1.0, 2.5]
    t = np.arange(int(4.0 * sr)) / sr
    vo_y = np.where((t >= 1.0) & (t <= 2.5), 0.35 * np.sin(2 * np.pi * 660.0 * t), 0.0)
    vo_p = tmp_path / "vo.wav"
    media.write_wav(vo_p, vo_y, sr)

    # 1) Direct mix_audio_bed verification on ducking attenuation & J/L-cut bleed
    clip_vid_silent = tmp_path / "cv_silent.mp4"
    synth.render_video(clip_vid_silent, 30, 2.0, lambda f: 1, size=(128, 72))
    clip_aud = tmp_path / "ca.wav"
    _sine_wav(clip_aud, dur=2.0, freq=1000.0, gain=0.25, sr=sr)
    clip_with_aud = tmp_path / "clip_aud.mov"
    _mux_audio(clip_vid_silent, clip_aud, clip_with_aud)

    # Compare BGM level in [1.2, 2.3] with voiceover muted via gain=0 + speech_spans
    # (isolating the BGM attenuation directly)
    mix_duck, meta = audioedit.mix_audio_bed(
        total_dur=4.0,
        sr=sr,
        music=bgm_p,
        voiceover={"src": str(vo_p), "offset": 0.0, "gain": 0.0},
        speech_spans=[(1.0, 2.5)],
        duck_db=-12.0,
    )
    assert meta["ducking"] is not None
    assert meta["ducking"]["min_gain_db"] <= -10.0
    mono_duck = mix_duck.mean(axis=1)
    rms_quiet = float(np.sqrt(np.mean(mono_duck[int(0.1 * sr) : int(0.7 * sr)] ** 2)))
    rms_speech = float(np.sqrt(np.mean(mono_duck[int(1.2 * sr) : int(2.3 * sr)] ** 2)))
    atten_db = 20.0 * np.log10(max(rms_speech, 1e-8) / max(rms_quiet, 1e-8))
    assert atten_db <= -8.0

    # Check J-cut & L-cut bleed without BGM
    mix_jl, _ = audioedit.mix_audio_bed(
        total_dur=4.0,
        sr=sr,
        music=None,
        clip_tracks=[{
            "src": str(clip_with_aud),
            "src_in": 0.5,
            "timeline_start": 1.0,
            "timeline_dur": 1.0,
            "j_cut_ms": 150.0,
            "l_cut_ms": 150.0,
            "gain": 1.0,
            "duck": False,
        }],
    )
    m_jl = mix_jl.mean(axis=1)
    pre_rms = float(np.sqrt(np.mean(m_jl[int(0.88 * sr) : int(0.98 * sr)] ** 2)))  # early J-cut bleed
    post_rms = float(np.sqrt(np.mean(m_jl[int(2.02 * sr) : int(2.12 * sr)] ** 2)))  # trailing L-cut bleed
    far_rms = float(np.sqrt(np.mean(m_jl[int(0.1 * sr) : int(0.4 * sr)] ** 2)))
    assert pre_rms > 0.05 and post_rms > 0.05 and far_rms < 1e-4

    # 2) Full assemble end-to-end with keep_audio + j_cut_ms + l_cut_ms + voiceover + duck_db=-12
    c0 = tmp_path / "c0.mp4"
    synth.render_video(c0, 30, 1.5, lambda f: 0, size=(128, 72))
    out_mp4 = tmp_path / "jl_vo.mp4"
    spec = {
        "fps": 30,
        "width": 128,
        "height": 72,
        "music": "bgm.wav",
        "voiceover": "vo.wav",
        "duck_db": -12.0,
        "shots": [
            {"src": "c0.mp4", "until": 1.0, "name": "open"},
            {"src": "clip_aud.mov", "in": 0.4, "until": 2.0, "keep_audio": True, "j_cut_ms": 120, "l_cut_ms": 120, "name": "broll"},
            {"src": "c0.mp4", "until": 3.0, "name": "close"},
        ],
    }
    res = assemble.assemble(spec, out_mp4, base_dir=tmp_path)
    assert res["audio_mix"]["ducking"]["duck_db"] == -12.0
    assert res["audio_mix"]["ducking"]["min_gain_db"] <= -8.0
    assert media.probe(out_mp4)["audio"] is not None
