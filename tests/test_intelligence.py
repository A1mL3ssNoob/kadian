"""Tests for v0.2.0 intelligence, perceptual, speech, scan/match, repair, and MCP features."""
import io
import json
import subprocess

import numpy as np

from kadian import (
    assemble,
    audioedit,
    check,
    cli,
    mcp_server,
    media,
    music as music_mod,
    plan as plan_mod,
    repair as repair_mod,
    speech as speech_mod,
    synth,
    visual,
)

from .conftest import needs_ffmpeg


def test_musical_intelligence_mode_buildup_ending_temposhift(tmp_path):
    sr = 22050
    # 1) Sparse ambient pad track (no drums) -> phrase_flow
    s_amb = synth.Song(bpm=120.0, lead=0.15, sr=sr)
    for b in range(1, 5):
        s_amb.bar(b, bass_on=False, pad_on=True, gain=0.6)
    amb = s_amb.render()

    # Track with ambient quiet pad on bars 1-2, rising buildup 3-6, drop 7-9, hard stop 10
    s_mix = synth.Song(bpm=120.0, lead=0.15, sr=sr)
    # Bars 1-2: ambient pad only (minimal percussive hits -> phrase_flow)
    s_mix.bar(1, bass_on=False, pad_on=True, gain=0.4)
    s_mix.bar(2, bass_on=False, pad_on=True, gain=0.4)
    # Bars 3-6: rising snare/hat buildup into bar 7 drop (density + gain climb, sub-bass held back on bar 6)
    for idx_step, (b_idx, gain, n_hats) in enumerate(((3, 0.25, 0), (4, 0.35, 4), (5, 0.45, 8), (6, 0.55, 12))):
        s_mix.bar(b_idx,
                  kick_beats=(1, 3) if b_idx < 6 else (),
                  snare_beats=(2, 4) if b_idx < 6 else (1, 2, 3, 4),
                  hats=n_hats,
                  bass_on=(b_idx < 5), pad_on=True, gain=gain)
    # Bars 7-9: loud drop peak (full sub-bass + heavy kick slam)
    for b_idx in (7, 8, 9):
        s_mix.bar(b_idx, kick_beats=(1, 2.5, 3), snare_beats=(2, 4),
                  hats=8, crash_on=(b_idx == 7),
                  bass_on=True, pad_on=True, gain=1.5)
    # Bar 10: hard stop on downbeat (crash + kick + silence tail)
    s_mix.bar(10, kick_beats=(1,), crash_on=True, bass_on=False, pad_on=False, gain=1.3)
    s_mix.tail = 1.5
    m_mix = music_mod.analyze(s_mix.render(), sr, bpm=120.0, bar_line=0.15)

    assert any(sc.get("mode") == "phrase_flow" for sc in m_mix.sections)
    assert any(sc.get("mode") == "beat_cut" and sc.get("beat_confidence", 0.0) >= 0.4 for sc in m_mix.sections)
    assert any(d["bar"] == 7 for d in m_mix.drops)
    assert any(b.get("before_drop") for b in m_mix.buildups)
    assert any(e["kind"] in ("hard_stop", "phrase_end") for e in m_mix.endings)

    # Pure pad ambient -> phrase_flow
    m_amb = music_mod.analyze(amb, sr, bpm=120.0, bar_line=0.15)
    assert all(sc.get("mode") == "phrase_flow" for sc in m_amb.sections)

    # 2) Tempo-shifting track (96 -> 118 BPM across 12s) -> tempo_shift True
    bpms = np.linspace(96, 118, 28)
    beats = 0.25 + np.r_[0, np.cumsum(60 / bpms[:-1])]
    x_shift = np.zeros(int((beats[-1] + 1.5) * sr))
    for k, bt in enumerate(beats):
        snd = synth._fade_out(synth.kick(sr) if k % 2 == 0 else synth.snare(sr), sr)
        i = int(round(bt * sr))
        x_shift[i : i + len(snd)] += snd[: len(x_shift) - i]
        if k + 1 < len(beats):
            hs = synth._fade_out(synth.hat(sr), sr)
            hi = int(round(((bt + beats[k + 1]) / 2) * sr))
            x_shift[hi : hi + len(hs)] += hs[: len(x_shift) - hi]
    m_shift = music_mod.analyze(x_shift, sr, bpm=107)
    assert m_shift.grid is not None
    assert m_shift.grid.tempo_shift is True

    # 3) conform(..., window="best") picks late drop window over quiet intro
    wav_mix = tmp_path / "mix.wav"
    media.write_wav(wav_mix, s_mix.render(), sr)
    out_best = tmp_path / "best.wav"
    res_best = audioedit.conform(wav_mix, out_best, duration=8.5, window="best", bpm=120.0)
    assert res_best["verify"]["grid_ok"] is True
    # Range should start past bar 1 to capture the loud drop bars
    first_bar = int(res_best["ranges"][0].split("-")[0])
    assert first_bar >= 4


def test_perceptual_thresholds_lead_ms_and_arc_plan(tmp_path):
    # ITU-R BT.1359 asymmetric thresholds
    assert check.verdict(+42.0, perceptual=True) == "ok"
    assert check.verdict(+42.0, perceptual=False) == "loose"
    assert check.verdict(-35.0, perceptual=True) == "loose"  # sound early by 35ms fails strict 'ok'
    assert check.verdict(-20.0, perceptual=True) == "ok"
    assert check.verdict(-65.0, perceptual=True) == "off"

    s = synth.demo_song(sr=22050)
    m = music_mod.analyze(s.render(), 22050)

    # Arc plan places cues cleanly without errors
    arc_plan = plan_mod.suggest_plan(m, fps=30, pace="medium", arc=True)
    rep_arc = plan_mod.check_plan(plan_mod.normalize(arc_plan["moments"], fps=30), m, fps=30)
    assert rep_arc["summary"]["problems"] == 0

    # Pre-cut visual lead: sound 1 frame (33.3ms) after cut still passes check_plan with lead_ms=33.33
    lead_ms = 1000.0 / 30.0
    lead_plan = plan_mod.suggest_plan(m, fps=30, pace="medium", arc=True, lead_ms=lead_ms)
    assert abs(lead_plan.get("lead_ms", 0.0) - lead_ms) < 0.2
    moments = plan_mod.normalize(lead_plan["moments"], fps=30)
    rep_lead = plan_mod.check_plan(moments, m, fps=30, lead_ms=lead_ms)
    assert rep_lead["summary"]["problems"] == 0

    # Brief CLI accepts --arc and --lead-frames cleanly
    wav = tmp_path / "demo.wav"
    media.write_wav(wav, s.render(), s.sr)
    brief_j = tmp_path / "brief.json"
    out_plan = tmp_path / "plan.json"
    assert cli.main([
        "brief", str(wav), "--fps", "30", "--pace", "medium", "--arc",
        "--lead-frames", "1", "--plan-out", str(out_plan), "--json", str(brief_j),
    ]) == 0
    saved_plan = json.loads(out_plan.read_text(encoding="utf-8"))
    assert abs(saved_plan["lead_ms"] - 33.33) < 0.1


@needs_ffmpeg
def test_speech_formats_and_mid_word_cut_detection(tmp_path):
    # 1) SRT, VTT, Whisper JSON, ElevenLabs JSON parsers
    srt_p = tmp_path / "subs.srt"
    srt_p.write_text(
        "1\n00:00:00,500 --> 00:00:01,800\nHello <b>world</b>!\n\n"
        "2\n00:00:02,400 --> 00:00:03,600\nSecond phrase\n",
        encoding="utf-8",
    )
    sp_srt = speech_mod.load(srt_p)
    assert len(sp_srt["phrases"]) == 2
    assert sp_srt["phrases"][0]["text"] == "Hello world!"
    assert speech_mod.in_pause(sp_srt, 2.1) is True

    vtt_p = tmp_path / "subs.vtt"
    vtt_p.write_text("WEBVTT\n\n00:01.000 --> 00:02.200\nCue one\n", encoding="utf-8")
    sp_vtt = speech_mod.load(vtt_p)
    assert len(sp_vtt["phrases"]) == 1
    assert sp_vtt["phrases"][0]["start"] == 1.0

    wh_p = tmp_path / "whisper.json"
    wh_p.write_text(json.dumps({
        "segments": [{
            "start": 0.4, "end": 1.6, "text": "Drop it now",
            "words": [
                {"word": "Drop", "start": 0.42, "end": 0.72},
                {"word": "it", "start": 0.78, "end": 0.98},
                {"word": "now", "start": 1.05, "end": 1.48},
            ],
        }],
    }), encoding="utf-8")
    sp_wh = speech_mod.load(wh_p)
    assert len(sp_wh["words"]) == 3
    assert speech_mod.inside_word(sp_wh, 0.58)["word"] == "Drop"
    assert speech_mod.inside_word(sp_wh, 0.75) is None
    assert speech_mod.speech_spans(sp_wh) == [(0.4, 1.6)]

    el_p = tmp_path / "elevenlabs.json"
    el_p.write_text(json.dumps({
        "words": [
            {"text": "Beat", "start": 0.5, "end": 0.85, "type": "word"},
            {"text": " ", "start": 0.85, "end": 0.95, "type": "spacing"},
            {"text": "sync", "start": 0.95, "end": 1.35, "type": "word"},
        ],
    }), encoding="utf-8")
    sp_el = speech_mod.load(el_p)
    assert [w["word"] for w in sp_el["words"]] == ["Beat", "sync"]
    assert speech_mod.inside_word(sp_el, 0.65)["word"] == "Beat"

    # 2) Pre-render plan.check_plan + video check.run flag speech_cut when cut lands inside a spoken word
    song = synth.groove_song(120.0, 0.2, bars=4)  # beats at 0.2, 0.7, 1.2, 1.7, 2.2...
    wav = tmp_path / "music.wav"
    media.write_wav(wav, song.render(), song.sr)
    mus = music_mod.analyze_file(wav)

    # Put a spoken word right across the beat at 1.2s (1.10s -> 1.38s)
    word_json = tmp_path / "word.json"
    word_json.write_text(json.dumps({
        "words": [{"word": "important", "start": 1.08, "end": 1.38}],
    }), encoding="utf-8")

    cut_t = round(song.t(1, 3), 4)  # 1.20s -> inside 'important'
    bad_plan = plan_mod.normalize([{"t": cut_t, "name": "mid word cut", "kind": "cut"}], fps=30)
    pre_rep = plan_mod.check_plan(bad_plan, mus, fps=30, speech=word_json)
    assert any(p["what"] == "speech_cut" for p in pre_rep["problems"])

    # Also verify full video check flags speech_cut
    vid = tmp_path / "v.mp4"
    cut_f = int(round(cut_t * 30))
    synth.render_video(vid, 30, 3.0, lambda f: 1 if f >= cut_f else 0, audio=wav, size=(128, 72))
    plan_p = tmp_path / "p.json"
    plan_p.write_text(json.dumps({"fps": 30, "moments": [{"t": cut_t, "name": "cut 1", "kind": "cut"}]}), encoding="utf-8")
    vid_rep, _, _ = check.run(vid, plan_p, speech=word_json)
    assert vid_rep["summary"]["speech_cuts"] >= 1
    assert any(q["what"] == "speech_cut" for q in vid_rep["quality"])
    assert any(p["what"] == "speech_cut" for p in check.problems(vid_rep))


@needs_ffmpeg
def test_scan_sheet_match_and_end_to_end_assemble(tmp_path):
    media_dir = tmp_path / "footage"
    media_dir.mkdir()

    # Clip 1: calm static scene (1.8s)
    synth.render_video(media_dir / "calm.mp4", 30, 1.8, lambda f: 0, size=(128, 72))
    # Clip 2: scene with 5 black head frames then scene 2 -> active/safe_active skips head
    vid2 = media_dir / "head_black.mp4"
    synth.render_video(
        vid2, 30, 1.8, lambda f: 2,
        overlays=(lambda img, f: img.__setitem__(slice(None), 0) if f < 5 else None,),
        size=(128, 72),
    )
    clip2_info = visual.inspect_clip(vid2, fps=30)
    assert clip2_info["active"]["start_frame"] >= 5
    assert clip2_info["safe_active"]["start_frame"] >= clip2_info["active"]["start_frame"]

    # Clip 3: fast bright scene (1.8s)
    synth.render_video(media_dir / "energy.mp4", 30, 1.8, lambda f: 3, size=(128, 72))

    song = synth.groove_song(120.0, 0.2, bars=3)  # 6.2s
    wav = tmp_path / "music.wav"
    media.write_wav(wav, song.render(), song.sr)

    sheet_png = tmp_path / "scan_sheet.png"
    shots_json = tmp_path / "matched_shots.json"
    scan_json = tmp_path / "scan.json"
    assert cli.main([
        "scan", str(media_dir), "--fps", "30", "--sheet", str(sheet_png),
        "--match", str(wav), "--out", str(shots_json), "--width", "128", "--height", "72",
        "--fx", "--json", str(scan_json),
    ]) == 0
    assert sheet_png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    scan_res = json.loads(scan_json.read_text(encoding="utf-8"))
    assert scan_res["summary"]["videos"] == 3

    # Matched shots should assemble and check cleanly with --strict
    out_mp4 = tmp_path / "matched.mp4"
    out_plan = tmp_path / "matched.plan.json"
    assert cli.main(["assemble", str(shots_json), "--out", str(out_mp4), "--plan-out", str(out_plan)]) == 0
    assert cli.main(["check", str(out_mp4), "--plan", str(out_plan), "--music", str(wav), "--strict"]) == 0


@needs_ffmpeg
def test_deterministic_repair_shots_and_standalone_plan(tmp_path):
    song = synth.groove_song(120.0, 0.2, bars=3)  # beats at 0.2, 0.7, 1.2, 1.7, 2.2...
    wav = tmp_path / "music.wav"
    media.write_wav(wav, song.render(), song.sr)

    c1 = tmp_path / "c1.mp4"
    c2 = tmp_path / "c2.mp4"
    synth.render_video(c1, 30, 2.5, lambda f: 0, size=(128, 72))
    synth.render_video(c2, 30, 2.5, lambda f: 3, size=(128, 72))

    # Deliberately plant an off-beat cut (+180 ms off from beat at 1.20s -> 1.38s)
    bad_cut = 1.38
    bad_shots = {
        "fps": 30,
        "width": 128,
        "height": 72,
        "music": "music.wav",
        "shots": [
            {"src": "c1.mp4", "until": bad_cut, "name": "open"},
            {"src": "c2.mp4", "until": 2.70, "name": "drop"},
        ],
    }
    bad_shots_p = tmp_path / "bad_shots.json"
    bad_shots_p.write_text(json.dumps(bad_shots, indent=2), encoding="utf-8")

    bad_mp4 = tmp_path / "bad.mp4"
    bad_plan = tmp_path / "bad.plan.json"
    assemble.assemble(bad_shots_p, bad_mp4, plan_out=bad_plan)

    chk_json = tmp_path / "chk.json"
    assert cli.main(["check", str(bad_mp4), "--plan", str(bad_plan), "--music", str(wav), "--json", str(chk_json), "--strict"]) == 1

    fixed_shots_p = tmp_path / "fixed_shots.json"
    fixed_mp4 = tmp_path / "fixed.mp4"
    fixed_plan = tmp_path / "fixed.plan.json"
    rep_json = tmp_path / "repair_res.json"
    assert cli.main([
        "repair", str(bad_shots_p), "--check", str(chk_json),
        "--out", str(fixed_shots_p), "--render", str(fixed_mp4),
        "--plan-out", str(fixed_plan), "--json", str(rep_json),
    ]) == 0
    rep_res = json.loads(rep_json.read_text(encoding="utf-8"))
    assert rep_res["clean"] is True
    assert rep_res["after_problems"] == 0
    assert cli.main(["check", str(fixed_mp4), "--plan", str(fixed_plan), "--music", str(wav), "--strict"]) == 0

    # Standalone CSV plan repair
    csv_plan = tmp_path / "bad.csv"
    csv_plan.write_text("t,name,kind,weight\n1.38,off cut,cut,1\n", encoding="utf-8")
    fixed_csv_json = tmp_path / "fixed_from_csv.json"
    res_csv = repair_mod.repair_shots(csv_plan, fixed_csv_json, music=wav)
    assert res_csv["mode"] == "plan"
    assert res_csv["before_problems"] >= 1
    assert res_csv["after_problems"] == 0


def test_mcp_server_initialize_tools_calls_and_errors(tmp_path):
    song = synth.groove_song(120.0, 0.2, bars=2)
    wav = tmp_path / "m.wav"
    media.write_wav(wav, song.render(), song.sr)
    otio_out = tmp_path / "mcp_out.otio"

    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "ping"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "kadian_brief", "arguments": {"audio": str(wav), "fps": 30}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "kadian_export", "arguments": {"format": "otio", "out": str(otio_out), "music": str(wav), "fps": 30}}},
        {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "kadian_brief", "arguments": {"audio": str(tmp_path / "missing.wav")}}},
        {"jsonrpc": "2.0", "id": 7, "method": "unknown/method"},
    ]
    in_buf = io.StringIO("\n".join(json.dumps(r) for r in requests) + "\n")
    out_buf = io.StringIO()
    assert mcp_server.serve_stdio(in_buf, out_buf) == 0

    lines = [ln for ln in out_buf.getvalue().splitlines() if ln.strip()]
    assert len(lines) == 7  # notification produces no response line
    resps = {obj["id"]: obj for obj in (json.loads(ln) for ln in lines)}

    assert resps[1]["result"]["serverInfo"]["name"] == "kadian"
    assert resps[1]["result"]["serverInfo"]["version"] == "0.3.0"
    assert resps[2]["result"] == {}
    tools = resps[3]["result"]["tools"]
    assert len(tools) == 17
    assert all("name" in t and "inputSchema" in t for t in tools)

    brief_call = resps[4]["result"]
    assert brief_call["isError"] is False
    brief_payload = json.loads(brief_call["content"][0]["text"])
    assert abs(brief_payload["tempo"]["bpm"] - 120.0) < 0.2

    exp_call = resps[5]["result"]
    assert exp_call["isError"] is False
    assert otio_out.is_file()

    err_call = resps[6]["result"]
    assert err_call["isError"] is True
    assert "error:" in err_call["content"][0]["text"]

    assert resps[7]["error"]["code"] == -32601
