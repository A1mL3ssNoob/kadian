"""Picture measurements and the clock shared by picture and sound (needs ffmpeg)."""
import subprocess

import numpy as np

from kadian import check, media, synth, visual

from .conftest import needs_ffmpeg


def _numbered_video(path, n=90, fps=30):
    """Frame k is flat grey at a level that encodes k."""
    w, h = 64, 48
    raw = path.with_suffix(".raw")
    with raw.open("wb") as f:
        for k in range(n):
            f.write(bytes([20 + (k % 23) * 10]) * (w * h))
    try:
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}", "-r", str(fps), "-i", str(raw),
                        "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", "-g", "15", str(path)], check=True, stdin=subprocess.DEVNULL)
    finally:
        raw.unlink(missing_ok=True)


@needs_ffmpeg
def test_grab_frames_returns_the_exact_frames(tmp_path):
    v = tmp_path / "n.mp4"
    _numbered_video(v)
    for want in ([0, 1, 2], [37, 38], [60, 61, 89]):
        imgs = media.grab_frames(v, want, 30, width=32)
        got = [int(round((float(im.mean()) - 20) / 10)) for im in imgs]
        assert got == [k % 23 for k in want]


@needs_ffmpeg
def test_cuts_are_found_on_their_frame(tmp_path):
    v = tmp_path / "c.mp4"
    cuts = [17, 40, 41 + 22]
    synth.render_video(v, 30, 3.0, lambda f: sum(1 for c in cuts if f >= c), size=(160, 90))
    pic = visual.analyze(v)
    found = [e["frame"] for e in pic.events if e["kind"] == "cut"]
    assert found == cuts


@needs_ffmpeg
def test_audio_that_starts_late_is_on_the_video_clock(tmp_path):
    song = synth.groove_song(118.4, 0.23, bars=4)
    wav = tmp_path / "m.wav"
    media.write_wav(wav, song.render(), song.sr)
    vid = tmp_path / "late.mp4"
    synth.render_video(vid, 30, 9.0, lambda f: 0, size=(64, 48))
    # PCM, because AAC adds its own few-ms priming offset (which check reports, as it should)
    muxed = tmp_path / "muxed.mov"
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(vid), "-itsoffset", "0.5", "-i", str(wav), "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "pcm_s16le", str(muxed)], check=True, stdin=subprocess.DEVNULL)
    x = media.load_audio(wav, 22050)
    y = media.load_audio(muxed, 22050)
    off = check.estimate_offset(x, y, 22050)
    assert abs(off - 0.5) < 0.001


@needs_ffmpeg
def test_frame_features_have_one_value_per_frame(tmp_path):
    v = tmp_path / "n.mp4"
    _numbered_video(v, n=45)
    f = media.video_features(v)
    assert f["n"] == 45 and f["fps"] == 30
    assert np.all(f["diff"][1:] > 5)  # every frame differs from the last
