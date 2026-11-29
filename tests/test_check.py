"""The demo edit has five planted mistakes; check must find exactly those (needs ffmpeg)."""
import json
import socket
import threading
import urllib.error
import urllib.request

import pytest

from kadian import check, cli


def _problems(demo):
    d = demo["dir"]
    r, pic, mus = check.run(d / "video.mp4", d / "plan.json", music=d / "music.wav")
    return r, check.problems(r)


def test_check_finds_the_five_planted_mistakes(demo):
    r, probs = _problems(demo)
    assert r["audio_offset_ms"] is not None and abs(r["audio_offset_ms"]) < 3
    assert abs(r["music"]["bpm"] - 118.4) < 0.01
    found = {(round(p["t"], 3), p["what"]) for p in probs}
    assert found == {
        (round(demo["late_cut"], 3), "picture"),
        (round(demo["nominal_cut"], 3), "music"),
        (round(demo["break_hit"], 3), "music"),
        (round(demo["eased_hit"], 3), "picture"),
        (round(demo["last_hit"], 3), "missed"),
    }
    by_t = {round(p["t"], 3): p for p in probs}
    late = by_t[round(demo["late_cut"], 3)]["moment"]["picture"]
    assert late["verdict"] == "late" and late["offset_frames"] == 2
    nominal = by_t[round(demo["nominal_cut"], 3)]["moment"]
    assert nominal["music"]["verdict"] == "off"
    assert nominal["suggest"]["frame"] == round(demo["bar_time"][6] * 30)
    eased = by_t[round(demo["eased_hit"], 3)]["moment"]["picture"]
    assert eased["verdict"] == "early" and eased["offset_frames"] <= -5


def test_report_text_in_both_languages(demo):
    from kadian import i18n

    r, _ = _problems(demo)
    en = check.format_report(r)
    assert "5 to fix" in en and "2 frames late" in en
    i18n.set_lang("zh")
    zh = check.format_report(r)
    assert "要改的 5 处" in zh and "晚了 2 帧" in zh


def test_cli_check_json_and_strict(demo, tmp_path, capsys):
    d = demo["dir"]
    out = tmp_path / "r.json"
    code = cli.main(["--lang", "en", "check", str(d / "video.mp4"), "--plan", str(d / "plan.json"), "--music", str(d / "music.wav"), "--json", str(out), "--strict"])
    assert code == 1
    data = json.loads(out.read_text(encoding="utf-8"))
    assert len(data["problems"]) == 5 and all(p["text"] for p in data["problems"])
    assert "5 to fix" in capsys.readouterr().out


def test_cli_commands_run(demo, tmp_path, capsys):
    d = demo["dir"]
    assert cli.main(["beats", str(d / "music.wav"), "--fps", "30", "--json", str(tmp_path / "b.json")]) == 0
    b = json.loads((tmp_path / "b.json").read_text(encoding="utf-8"))
    assert abs(b["bpm"] - 118.4) < 0.01 and b["bars"][2]["frame"] == round(demo["bar_time"][3] * 30)
    assert cli.main(["hits", str(d / "music.wav"), "--from", "14", "--to", "15", "--tier", "2"]) == 0
    assert cli.main(["sections", str(d / "music.wav")]) == 0
    assert cli.main(["cuts", str(d / "video.mp4"), "--json", str(tmp_path / "c.json")]) == 0
    cuts = json.loads((tmp_path / "c.json").read_text(encoding="utf-8"))["events"]
    assert any(e["frame"] == round(demo["bar_time"][3] * 30) and e["kind"] == "cut" for e in cuts)
    png = tmp_path / "f.png"
    assert cli.main(["frames", str(d / "video.mp4"), "--frame", "129", "--count", "6", "--out", str(png)]) == 0
    assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert cli.main(["beats", str(tmp_path / "missing.wav")]) == 2


def test_map_and_server(demo, tmp_path):
    from kadian import mapdata
    from kadian import serve as serve_mod

    d = demo["dir"]
    out = tmp_path / "map"
    res = mapdata.build(d / "video.mp4", out, music=d / "music.wav", plan=d / "plan.json", title="demo")
    assert res["problems"] == 5
    data = json.loads((out / "map.json").read_text(encoding="utf-8"))
    for key in ("grid", "sections", "accents", "events", "moments", "problems", "change"):
        assert data[key]
    assert data["problems"][0]["zh"] and data["problems"][0]["en"]
    assert (out / "index.html").is_file() and (out / "video.mp4").is_file()

    httpd = serve_mod.make_server(out, 0)
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    try:
        port = httpd.server_address[1]
        base = f"http://127.0.0.1:{port}/"
        marks = None
        last_error = None
        for _ in range(50):
            try:
                marks = json.loads(urllib.request.urlopen(base + "marks.json", timeout=1).read())
                break
            except (urllib.error.URLError, TimeoutError) as exc:
                last_error = exc
                threading.Event().wait(0.05)
        assert marks == [], last_error
        req = urllib.request.Request(base + "video.mp4", headers={"Range": "bytes=10-19"})
        with urllib.request.urlopen(req) as r:
            assert r.status == 206 and len(r.read()) == 10
        body = json.dumps([{"t": 1.0, "kind": "picture late"}]).encode()
        req = urllib.request.Request(base + "marks", data=body, method="POST", headers={"content-type": "application/json"})
        assert urllib.request.urlopen(req).status == 204
        assert json.loads((out / "marks.json").read_text(encoding="utf-8"))[0]["t"] == 1.0
        bad = urllib.request.Request(base + "marks", data=b'{"x": 1}', method="POST")
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(bad)
    finally:
        stopper = threading.Thread(target=httpd.shutdown, daemon=True)
        stopper.start()
        stopper.join(timeout=5)
        httpd.server_close()
        th.join(timeout=5)
        assert not stopper.is_alive(), "server did not shut down"


def test_serve_binds_without_reverse_dns(tmp_path, monkeypatch):
    from kadian import serve as serve_mod

    (tmp_path / "map.json").write_text("{}", encoding="utf-8")

    def fail_lookup(*_args, **_kwargs):
        raise AssertionError("socket.getfqdn should not run while binding")

    monkeypatch.setattr(socket, "getfqdn", fail_lookup)
    httpd = serve_mod.make_server(tmp_path, 0)
    try:
        host, port = httpd.server_address[:2]
        assert host == "127.0.0.1" and port > 0
        assert httpd.server_name == "127.0.0.1"
    finally:
        httpd.server_close()
