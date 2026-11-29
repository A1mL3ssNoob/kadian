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
