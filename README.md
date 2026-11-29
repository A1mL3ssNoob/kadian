<img src="assets/icon.svg" width="64" height="64" alt="">

# kadian

**Put AI-made videos on the beat.** kadian gives AI agents ears, bar-accurate music cutting, source-clip inspection, frame-accurate montage assembly, and frame-by-frame self-auditing (with diagnostic contact sheets) — so an AI can produce and verify a finished beat-synced video autonomously.

[中文说明](README.zh-CN.md)

Cutting to music ("卡点" in Chinese) is one of the hardest things for an AI making video: it cannot hear the track and cannot see which frame changes, so it guesses from a BPM number and drifts. kadian closes the entire autonomous loop: listen once (`brief`), conform music by whole bars (`conform`), scan source footage (`clip`), draft and pre-check plans before rendering (`plan`), assemble montages (`assemble`) or drive code renders (Remotion), and audit the render (`check --strict --sheets`) until every cut, hit, hierarchy level, and A/V offset lands cleanly. Quick click-track previews (`preview`) and an optional interactive beat map (`map` / `serve`) are included when a person wants to double-check by ear or frame.

```
$ kadian check video.mp4 --plan plan.json --music music.wav
video.mp4: 30 fps, 755 frames (25.17 s), 640x360
music: music.wav; 118.399 BPM, steady, first bar line at 0.229 s, one beat = 506.8 ms = 15.20 frames
  the music inside the video matches the music file (+0 ms).

plan: 12 moments
  picture: 8 of 9 cuts on their exact frame
  picture: 2 of 3 hits peak on the beat
  music: 10 of 12 on a hit (within 35 ms), 0 close (within 85 ms), 2 off
...
5 to fix:
    8.338s  f250   cut "bar 5 (rendered 2 frames late)": the picture jumps at frame 252, 2 frames late. ...
   10.230s  f307   "bar 6 (timed on a nominal 120 BPM grid)": the nearest strong hit is 135 ms after the picture (low, bar 6 beat 1). Move it to 10.365s (frame 311, ...).
   13.406s  f402   "break: a card slides in": there is no hit in the music within 0.5 s. ...
   16.446s  f493   hit "box eases in and stops on the beat": the biggest change is at frame 486, 7 frames (233 ms) before the beat - the move is mostly over before it lands, so it looks late or soft. ...
   22.527s  f676   big hit (a new section starts, bar 12 beat 1) with nothing happening on screen. ...
```

![The beat map: music lanes, the picture's frame-by-frame change, planned moments and what to fix](docs/beatmap.png)

## Install

```bash
pip install git+https://github.com/A1mL3ssNoob/kadian.git   # or, from a clone: pip install .
```

Needs Python 3.9+ and [FFmpeg](https://ffmpeg.org/download.html) (`ffmpeg` and `ffprobe` on PATH). The only Python dependency is NumPy. Stem separation for the beat map is optional: `pip install "kadian[stems] @ git+https://github.com/A1mL3ssNoob/kadian.git"` (pulls in PyTorch and Demucs). The package is not on PyPI yet.

## Try it

```bash
kadian demo demo                     # a small project with five planted timing mistakes
kadian beats demo/music.wav --fps 30
kadian check demo/video.mp4 --plan demo/plan.json --music demo/music.wav
kadian map demo/video.mp4 --plan demo/plan.json --music demo/music.wav --out demo/map --serve
```

## Commands

| command | what it tells you / does |
|---|---|
| `kadian brief MUSIC` | one-stop AI musical brief: tempo, warnings, bar-by-bar form, drops, breaks/cutouts, tier-1 anchors, plus optional cue skeleton (`--pace` / `--clips` / `--plan-out`) |
| `kadian conform MUSIC --out OUT` | cut/splice music strictly by whole bars (`--bars` or `--duration`) with pre-downbeat crossfades and automatic post-splice beat-grid verification |
| `kadian plan MUSIC` | draft a cue plan on real hits (`--pace` / `--clips` / `--out`), or pre-check (`--check PLAN --strict`) and auto-snap (`--snap OUT`) a plan in 0.5 s **before** rendering |
| `kadian clip VIDEO` | scan a source video clip before cutting: usable active range, hidden internal hard cuts, cut-free segments, and top action/motion peaks |
| `kadian assemble SHOTS --out OUT` | frame-accurate montage assembly from a shotlist JSON (video clips + images, action-peak alignment, CFR normalization, audio muxing) + exact matching `plan.json` |
| `kadian check VIDEO --plan P --music M` | audit plan vs picture vs music: A/V sync offset, exact cut frames, early ease-in peaks, hierarchy inversion, crowded cuts, monotonous pulsing; `--sheets DIR` writes diagnostic PNG strips for multimodal AI inspection |
| `kadian preview VIDEO --out OUT` | fast click-track MP4 (`-c:v copy` + subtle beat/bar/drop clicks) for a 10-second ear-check |
| `kadian beats MUSIC` | the real tempo (to 0.001 BPM), every beat and bar line, frame numbers at `--fps` |
| `kadian hits MUSIC` | every attack: time, frame, bar.beat, grid position, band (`low`/`mid`/`high`, plus exact instrument `role` with `--stems`), strength, tier |
| `kadian sections MUSIC` | the form bar by bar: level, bass, highs, density; sections; drops; breaks/cutouts |
| `kadian cuts VIDEO` | where the picture cuts or jumps (RGB + histogram-aware), frame by frame; `--table` prints every frame in a range |
| `kadian frames VIDEO --frame N` | a contact sheet (PNG) of the frames around N, each labelled, N outlined |
| `kadian map VIDEO ... --out DIR` | optional interactive beat map page (video, music/stem lanes, planned moments, findings) |
| `kadian serve DIR` | opens a beat map on this machine; marks made on the page are saved to `DIR/marks.json` |
| `kadian stems MUSIC OUT` | drums / bass / other / vocals with Demucs (optional extra) |
| `kadian demo DIR` | the example project with five planted timing mistakes |

Every command takes `--json PATH` (or `-` for stdout) with everything it measured, and `--lang en|zh` (default: `KADIAN_LANG`, then the system locale).

### Accent tiers

kadian ranks every hit so an edit can follow the music's hierarchy:

- **tier 1**: structural hits: the first hit of a section or a drop, and hits clearly louder than everything around them. The biggest visual moments belong here.
- **tier 2**: strong hits: kicks, snares, strong notes. Ordinary cuts.
- **tier 3**: light hits: hats, ghost notes, soft notes.

### The plan

`check` and `map` compare the render with a plan: the moments the edit means to put on the music. JSON or CSV, written by hand or generated from the same numbers the edit uses:

```json
{"fps": 30, "moments": [
  {"t": 4.284, "name": "cut to the street", "kind": "cut", "weight": 2},
  {"frame": 493, "name": "title lands", "kind": "hit"}
]}
```

`kind` is `cut` (a hard cut, must be exactly on its frame), `hit` (something visible happens; its biggest change should be on that frame) or `tick` (small, checked against the music only). Full format: [plan-format.md](skills/kadian/references/plan-format.md).

## As an agent skill

The repository is also an [Agent Skill](https://agentskills.io) and a Claude Code plugin. The skill ([skills/kadian/SKILL.md](skills/kadian/SKILL.md)) tells a model the loop (measure, plan on real hits, build from the numbers, render, check, look, hand to a person) and the rules that make an edit feel on the beat.

- **Claude Code plugin**: `/plugin marketplace add A1mL3ssNoob/kadian` then `/plugin install kadian@kadian` (from a local clone: `/plugin marketplace add ./kadian`).
- **Any agent that reads Agent Skills**: copy `skills/kadian` into its skills folder (for Claude Code, `~/.claude/skills/kadian`), and `pip install git+https://github.com/A1mL3ssNoob/kadian.git`.

## How accurate

Tested on synthetic drums and video whose every event time is known (`pytest`, under 30 s):

- attack times within 2 ms of the truth, no false hits on a kick/snare/hat groove;
- tempo within 0.005 BPM, every beat within 2 ms, bar lines on the right beat, at 97–140 BPM with first beats from 0.01 to 1.9 s;
- a tempo that drifts 96 → 112 BPM is detected as moving and tracked beat by beat within 5 ms;
- cuts found on their exact frame; frame grabs return exactly the frame asked for;
- the offset between a music file and the sound inside a video measured within 1 ms.

On a real 64-second teaser (AI-generated music, 60 fps, 140 planned moments) the whole check takes about 4 seconds.

## Limits

- One straight grid per track when the tempo is steady; a moving tempo is tracked beat by beat and flagged, but rubato and free time need a person's ear.
- The tempo can come out at double or half speed (the output says when that is likely); pass `--bpm`.
- Bands from the mix (low / mid / high) are approximate; use stems for kick / snare / hat.
- kadian measures timing. Whether a cut is a good cut is still a human call; that is what the beat map is for.

## Development

```bash
pip install -e ".[dev]"
pytest
```

## License

MIT
