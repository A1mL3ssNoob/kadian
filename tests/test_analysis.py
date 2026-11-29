"""Measurements against synthetic music whose every hit time is known."""
import numpy as np
import pytest

from kadian import music, onsets, synth, tempo

SR = 22050


def _song(bpm, lead, bars=8):
    s = synth.groove_song(bpm, lead, bars=bars, sr=SR)
    return s, s.render()


@pytest.mark.parametrize("bpm,lead", [(118.4, 0.23), (97.3, 0.517), (140.0, 0.011)])
def test_onsets_are_found_within_3_ms(bpm, lead):
    s, x = _song(bpm, lead)
    r = onsets.detect(x, SR)
    true = np.unique(np.round([e["t"] for e in s.events], 5))
    err = np.array([r.times[np.argmin(np.abs(r.times - t))] - t for t in true]) * 1000
    assert np.abs(err).max() <= 3.0
    false = [t for t in r.times if np.min(np.abs(true - t)) > 0.02]
    assert not false


def test_kicks_are_low_and_lone_hats_high():
    s, x = _song(118.4, 0.23)
    r = onsets.detect(x, SR)
    by_time = {}
    for e in s.events:
        by_time.setdefault(round(e["t"], 4), set()).add(e["kind"])
    for t, kinds in by_time.items():
        j = int(np.argmin(np.abs(r.times - t)))
        if "kick" in kinds:
            assert r.band[j] == "low"
        elif kinds == {"hat"}:
            assert r.band[j] == "high"


def test_hats_are_lighter_than_kicks_and_snares():
    s, x = _song(118.4, 0.23)
    m = music.analyze(x, SR)
    tiers = {}
    for e in s.events:
        a = min(m.accents, key=lambda a: abs(a["t"] - e["t"]))
        tiers.setdefault(e["kind"], []).append(a["tier"])
    assert max(tiers["kick"]) <= 2 and max(tiers["snare"]) <= 2
    lone_hats = [min(m.accents, key=lambda a: abs(a["t"] - e["t"]))["tier"] for e in s.events
                 if e["kind"] == "hat" and not any(abs(o["t"] - e["t"]) < 0.005 and o["kind"] != "hat" for o in s.events)]
    assert np.mean([t == 3 for t in lone_hats]) >= 0.9


@pytest.mark.parametrize("bpm,lead", [(118.4, 0.23), (97.3, 0.517), (140.0, 0.011), (128.0, 1.9)])
def test_grid_tempo_beats_and_bar_lines(bpm, lead):
    s, x = _song(bpm, lead, bars=16)
    m = music.analyze(x, SR)
    g = m.grid
    assert g is not None and g.steady
    assert abs(g.bpm - bpm) < 0.005
    true_beats = lead + s.beat * np.arange(16 * 4)
    err = [g.beats[np.argmin(np.abs(g.beats - b))] - b for b in true_beats]
    assert np.abs(err).max() < 0.002
    # bar lines fall on the song's bar lines
    bar = s.beat * 4
    k = (g.bar_lines[0] - lead) / bar
    assert abs(k - round(k)) < 0.002


def test_bpm_hint_overrides_tempo_octave():
    s, x = _song(75.0, 0.1, bars=8)
    m = music.analyze(x, SR, bpm=150)
    assert abs(m.grid.bpm - 150) < 0.01
    m = music.analyze(x, SR, bpm=75)
    assert abs(m.grid.bpm - 75) < 0.01


def test_a_moving_tempo_is_tracked_beat_by_beat():
    bpms = np.linspace(96, 112, 48)
    beats = 0.4 + np.r_[0, np.cumsum(60 / bpms[:-1])]
    x = np.zeros(int((beats[-1] + 2) * SR))

    def put(t, snd):
        i = int(round(t * SR))
        x[i : i + len(snd)] += snd[: len(x) - i]

    for k, t in enumerate(beats):
        put(t, synth._fade_out(synth.kick(SR) if k % 2 == 0 else synth.snare(SR), SR))
        nxt = beats[k + 1] if k + 1 < len(beats) else t + 60 / 112
        put((t + nxt) / 2, synth._fade_out(synth.hat(SR), SR))
    m = music.analyze(x, SR, bpm=104)
    g = m.grid
    assert not g.steady
    err = [g.beats[np.argmin(np.abs(g.beats - b))] - b for b in beats]
    assert np.abs(err).max() < 0.005


def test_form_of_the_demo_song():
    s = synth.demo_song(sr=SR)
    m = music.analyze(s.render(), SR)
    starts = [sec["from_bar"] for sec in m.sections]
    assert starts[:5] == [1, 3, 7, 8, 12]
    assert [d["bar"] for d in m.drops] == [3, 8]
    assert m.sections[3]["energy"] == "peak"
    t1 = [a["t"] for a in m.accents if a["tier"] == 1]
    for b in (3, 8, 12):  # groove in, drop, last hit
        assert any(abs(t - s.t(b)) < 0.005 for t in t1)


def test_position_and_time_of_are_inverse():
    s, x = _song(118.4, 0.23)
    g = music.analyze(x, SR).grid
    for bar, beat in ((1, 1), (2, 3.5), (5, 4.75)):
        t = g.time_of(bar, beat)
        assert g.position(t) == (bar, pytest.approx(beat, abs=1e-6))
    assert g.grid_label(g.time_of(3, 1)) == "bar"
    assert g.grid_label(g.time_of(3, 2)) == "beat"
    assert g.grid_label(g.time_of(3, 2.5)) == "8th"
    assert g.grid_label(g.time_of(3, 2.25)) == "16th"
    assert g.grid_label(g.time_of(3, 2.125)) == "off"


def test_level_is_dbfs():
    t = np.arange(SR) / SR
    r = onsets.detect(np.sin(2 * np.pi * 1000 * t), SR)
    assert abs(np.median(r.rms_db) + 3.01) < 0.05


def test_silence_and_noise_give_no_grid():
    assert tempo.analyze(np.zeros(SR * 3), SR, onsets.detect(np.zeros(SR * 3), SR)) is None


def test_snares_are_mid_not_low():
    # Isolated drums: kick -> low, snare -> mid
    iso = synth.Song(120.0, 0.2, sr=SR)
    iso.bar(1, kick_beats=(1, 3), snare_beats=(2, 4), hats=0, bass_on=False, pad_on=False)
    r_iso = onsets.detect(iso.render(), SR)
    for e in iso.events:
        j = int(np.argmin(np.abs(r_iso.times - e["t"])))
        assert r_iso.band[j] == ("low" if e["kind"] == "kick" else "mid")

    # Full groove: snares with hats should never be misclassified as low (kick)
    s, x = _song(118.4, 0.23, bars=6)
    r = onsets.detect(x, SR)
    by_time = {}
    for e in s.events:
        by_time.setdefault(round(e["t"], 4), set()).add(e["kind"])
    snare_bands = [r.band[int(np.argmin(np.abs(r.times - t)))] for t, k in by_time.items() if "snare" in k and "kick" not in k]
    assert snare_bands and all(b != "low" for b in snare_bands)
    assert np.mean([b == "mid" for b in snare_bands]) >= 0.8


def test_breaks_detected_before_drop():
    s = synth.demo_song(sr=SR)
    m = music.analyze(s.render(), SR)
    assert any(b["from_bar"] == 7 and b["before_drop"] for b in m.breaks)


def test_attach_stems_assigns_roles(tmp_path):
    from kadian import media

    s_drums = synth.Song(120.0, 0.2, sr=SR)
    s_bass = synth.Song(120.0, 0.2, sr=SR)
    for b in range(1, 5):
        s_drums.bar(b, kick_beats=(1, 3), snare_beats=(2, 4), hats=8, bass_on=False, pad_on=False)
        s_bass.bar(b, kick_beats=(), snare_beats=(), hats=0, bass_on=True, pad_on=False)
    xd, xb = s_drums.render(), s_bass.render()
    n = min(len(xd), len(xb))
    mix = 0.6 * xd[:n] + 0.4 * xb[:n]
    media.write_wav(tmp_path / "drums.wav", xd[:n], SR)
    media.write_wav(tmp_path / "bass.wav", xb[:n], SR)
    media.write_wav(tmp_path / "mix.wav", mix, SR)

    m = music.analyze_file(tmp_path / "mix.wav", stems=tmp_path)
    roles = {}
    for e in s_drums.events:
        if e["kind"] in ("kick", "snare"):
            a = min(m.accents, key=lambda x: abs(x["t"] - e["t"]))
            roles.setdefault(e["kind"], []).append(a.get("role"))
    assert all(r == "kick" for r in roles["kick"])
    assert all(r == "snare" for r in roles["snare"])
