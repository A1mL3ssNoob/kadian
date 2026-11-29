import json

import pytest

from kadian import plan


def test_object_with_moments(tmp_path):
    p = tmp_path / "p.json"
    p.write_text(json.dumps({"fps": 30, "moments": [{"t": 2.0, "name": "b"}, {"frame": 30, "kind": "hit", "weight": 2}, {"t": 3, "kind": "tick"}]}))
    m = plan.load(p)
    assert [x["t"] for x in m] == [1.0, 2.0, 3.0]
    assert m[0]["kind"] == "hit" and m[0]["weight"] == 2
    assert m[1]["kind"] == "cut" and m[1]["weight"] == 1
    assert m[2]["weight"] == 0.5


def test_plain_list_of_numbers(tmp_path):
    p = tmp_path / "p.json"
    p.write_text("[0.5, 1.25]")
    assert [x["t"] for x in plan.load(p)] == [0.5, 1.25]


def test_csv(tmp_path):
    p = tmp_path / "p.csv"
    p.write_text("t,name,kind,weight\n1.5,drop,cut,3\n0.75,title,hit,\n", encoding="utf-8")
    m = plan.load(p)
    assert [(x["t"], x["name"], x["kind"], x["weight"]) for x in m] == [(0.75, "title", "hit", 1.0), (1.5, "drop", "cut", 3.0)]


def test_frames_need_fps(tmp_path):
    p = tmp_path / "p.json"
    p.write_text('[{"frame": 10}]')
    with pytest.raises(plan.PlanError):
        plan.load(p)
    assert plan.load(p, fps=20)[0]["t"] == 0.5


@pytest.mark.parametrize("bad", ['[{"name": "x"}]', '[{"t": -1}]', '[{"t": 1, "kind": "pop"}]', "{not json"])
def test_bad_plans_are_rejected(tmp_path, bad):
    p = tmp_path / "p.json"
    p.write_text(bad)
    with pytest.raises(plan.PlanError):
        plan.load(p)


def test_suggest_plan_lands_on_real_hits_and_passes_check():
    from kadian import music, synth

    s = synth.demo_song(sr=22050)
    m = music.analyze(s.render(), 22050)
    skel = plan.suggest_plan(m, fps=30, pace="medium")
    moments = plan.normalize(skel["moments"], fps=30)
    assert len(moments) >= 5
    # Drop at bar 8 must be included with weight >= 2
    assert any(abs(x["t"] - s.t(8)) < 0.03 and x["weight"] >= 2 for x in moments)
    rep = plan.check_plan(moments, m, fps=30)
    assert rep["summary"]["music_off"] == 0
    assert rep["summary"]["crowded"] == 0

    skel_n = plan.suggest_plan(m, fps=30, clips=6)
    assert len(skel_n["moments"]) == 6


def test_check_plan_catches_errors_and_snap_repairs():
    from kadian import music, synth

    s = synth.demo_song(sr=22050)
    m = music.analyze(s.render(), 22050)
    draft = plan.normalize([
        {"t": s.t(3) + 0.14, "name": "late verse", "kind": "cut"},
        {"t": s.t(4), "name": "bar 4", "kind": "cut"},
        {"t": s.t(4) + 0.10, "name": "too close", "kind": "cut"},
        {"t": s.t(8), "name": "drop", "kind": "cut", "weight": 2},
        {"t": 99.0, "name": "past end", "kind": "cut"},
    ], fps=30)
    rep = plan.check_plan(draft, m, fps=30)
    whats = {p["what"] for p in rep["problems"]}
    assert {"music", "crowded", "out_of_range"} <= whats

    snapped, changes = plan.snap_plan(draft[:4], m, fps=30)
    assert any(c["name"] == "late verse" for c in changes)
    first = next(x for x in snapped["moments"] if x["name"] == "late verse")
    assert abs(first["t"] - s.t(3)) < 0.02
