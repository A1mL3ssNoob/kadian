"""Tests for NLE timeline export: OTIO, FCPXML, Premiere XML, EDL, and JianYing drafts."""
import json
import xml.etree.ElementTree as ET

import pytest

from kadian import cli, export, media, synth

from .conftest import needs_ffmpeg


def _make_export_assets(tmp_path):
    song = synth.groove_song(120.0, 0.2, bars=4)
    wav = tmp_path / "music.wav"
    media.write_wav(wav, song.render(), song.sr)

    c1 = tmp_path / "clip1.mp4"
    c2 = tmp_path / "clip2.mp4"
    synth.render_video(c1, 30, 1.8, lambda f: 0 if f < 25 else 1, size=(128, 72))
    synth.render_video(c2, 30, 1.8, lambda f: 2 if f < 20 else 3, size=(128, 72))

    sfx = tmp_path / "impact.wav"
    media.write_wav(sfx, synth.kick(sr=song.sr), song.sr)

    t1 = round(song.t(2), 4)
    t2 = round(song.t(3), 4)
    shots = {
        "fps": 30,
        "width": 128,
        "height": 72,
        "music": "music.wav",
        "sfx": [{"at": t1, "src": "impact.wav", "align": "peak"}],
        "shots": [
            {"src": "clip1.mp4", "until": t1, "name": "opening"},
            {"src": "clip2.mp4", "until": t2, "name": "drop"},
        ],
    }
    shots_p = tmp_path / "shots.json"
    shots_p.write_text(json.dumps(shots, indent=2), encoding="utf-8")
    plan_p = tmp_path / "plan.json"
    plan_p.write_text(json.dumps({
        "fps": 30,
        "moments": [
            {"t": t1, "name": "drop", "kind": "cut", "weight": 3},
            {"t": t2, "name": "accent", "kind": "cut", "weight": 2},
        ],
    }), encoding="utf-8")
    return wav, shots_p, plan_p


@needs_ffmpeg
def test_export_all_formats_with_shotlist_and_music(tmp_path):
    wav, shots_p, plan_p = _make_export_assets(tmp_path)

    # 1) OTIO
    otio_p = tmp_path / "timeline.otio"
    res_otio = export.export_timeline("otio", otio_p, shots=shots_p, music=wav, plan=plan_p, fps=30, width=128, height=72)
    assert res_otio["video_clips"] == 2
    assert res_otio["audio_clips"] >= 2  # music + sfx
    assert res_otio["markers"] >= 2
    doc = json.loads(otio_p.read_text(encoding="utf-8"))
    assert doc["OTIO_SCHEMA"] == "Timeline.1"
    children = doc["tracks"]["children"]
    assert any(tr["kind"] == "Video" and len(tr["children"]) == 2 for tr in children)
    assert any(tr["kind"] == "Audio" for tr in children)
    all_markers = list(doc["tracks"]["markers"])
    for c in children[0]["children"]:
        all_markers.extend(c.get("markers", []))
    assert len(all_markers) >= 2
    assert all(m["color"] in ("RED", "BLUE", "YELLOW", "GREEN") for m in all_markers)

    # 2) FCPXML v1.10
    fcp_p = tmp_path / "timeline.fcpxml"
    res_fcp = export.export_timeline("fcpxml", fcp_p, shots=shots_p, music=wav, plan=plan_p, fps=30, width=128, height=72)
    assert res_fcp["video_clips"] == 2
    fcp_root = ET.fromstring(fcp_p.read_text(encoding="utf-8"))
    assert fcp_root.tag == "fcpxml"
    assert fcp_root.attrib.get("version") == "1.10"
    assert len(fcp_root.findall(".//asset-clip")) >= 3  # 2 video + 1 audio
    assert len(fcp_root.findall(".//marker")) >= 2

    # 3) Premiere Pro XML (<xmeml version="4">)
    pr_p = tmp_path / "timeline.xml"
    export.export_timeline("premiere", pr_p, shots=shots_p, music=wav, plan=plan_p, fps=30, width=128, height=72)
    pr_root = ET.fromstring(pr_p.read_text(encoding="utf-8"))
    assert pr_root.tag == "xmeml"
    assert pr_root.attrib.get("version") == "4"
    assert len(pr_root.findall(".//clipitem")) >= 3
    assert len(pr_root.findall(".//marker")) >= 2

    # 4) CMX 3600 EDL with Resolve color markers
    edl_p = tmp_path / "timeline.edl"
    export.export_timeline("edl", edl_p, shots=shots_p, music=wav, plan=plan_p, fps=30, width=128, height=72)
    edl_txt = edl_p.read_text(encoding="utf-8")
    assert "TITLE:" in edl_txt
    assert "FCM: NON-DROP FRAME" in edl_txt
    assert "001 " in edl_txt
    assert "002 " in edl_txt
    assert "|C:ResolveColor" in edl_txt

    # 5) JianYing / CapCut CN draft directory
    jy_dir = tmp_path / "jy_draft"
    export.export_timeline("jianying", jy_dir, shots=shots_p, music=wav, plan=plan_p, fps=30, width=128, height=72)
    content = json.loads((jy_dir / "draft_content.json").read_text(encoding="utf-8"))
    meta = json.loads((jy_dir / "draft_meta_info.json").read_text(encoding="utf-8"))
    assert (jy_dir / "README.txt").is_file()
    assert content["duration"] > 1_000_000  # microseconds
    assert meta["tm_duration"] == content["duration"]
    track_types = {t["type"] for t in content["tracks"]}
    assert {"video", "audio"} <= track_types
    assert len(content["extra_info"]["beat_markers"]) >= 2


@needs_ffmpeg
def test_export_music_only_markers_and_cli(demo, tmp_path):
    d = demo["dir"]
    otio_cli = tmp_path / "music_only.otio"
    assert cli.main([
        "export", "--format", "otio", "--music", str(d / "music.wav"),
        "--plan", str(d / "plan.json"), "--fps", "30", "--tier", "1",
        "--out", str(otio_cli), "--json", "-",
    ]) == 0
    doc = json.loads(otio_cli.read_text(encoding="utf-8"))
    assert doc["OTIO_SCHEMA"] == "Timeline.1"
    assert len(doc["tracks"]["markers"]) >= 3

    for fmt, ext in (("fcpxml", ".fcpxml"), ("edl", ".edl"), ("premiere", ".xml"), ("jianying", "_jy")):
        out = tmp_path / f"m{ext}"
        res = export.export_timeline(fmt, out, music=d / "music.wav", fps=30, marker_tier=1)
        assert res["markers"] >= 1
        assert res["audio_clips"] == 1

    # Validation / error handling
    with pytest.raises(export.ExportError):
        export.export_timeline("invalid_fmt", tmp_path / "x.out", music=d / "music.wav")
    with pytest.raises(export.ExportError):
        export.export_timeline("otio", tmp_path / "empty.otio")
