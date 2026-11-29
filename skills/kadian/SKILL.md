---
name: kadian
description: Sync video edits to music (卡点 / 踩点). Measures a track's real tempo, beat grid, bar lines, sections and drum hits to the millisecond, checks frame by frame whether the cuts and animations in a rendered video land on them, and builds a beat map page where a person can watch, solo stems and mark problems. Use when cutting or animating video to music (montages, trailers, teasers, ads, lyric or motion-graphics videos; Remotion, ffmpeg, After Effects, Premiere, CapCut/剪映 edits), when choosing cut times from a soundtrack, when conforming generated music to a video, or when someone says a video is not on the beat (没卡上点 / 卡点不准 / 不踩点). Needs the kadian CLI and FFmpeg.
license: MIT
compatibility: Python 3.9+, FFmpeg on PATH. Optional stem separation needs PyTorch (`pip install "kadian[stems] @ git+https://github.com/A1mL3ssNoob/kadian.git"`).
---

# kadian: put the edit on the beat

You cannot hear the music and you cannot see which frame changes. Every timing decision made from a BPM number, a waveform guess or "it should be on beat 3" is a guess, and guesses drift. kadian turns both into numbers: where every hit is (ms), where the bar lines are, and on which frame the picture actually changes. Work from those numbers, render, measure again, and only then ask a person to look.

## Setup

```bash
kadian --version || pip install git+https://github.com/A1mL3ssNoob/kadian.git   # also: pip install . from a clone
ffmpeg -version                             # must be on PATH
```

If this skill was installed as a Claude Code plugin, the package ships with it: `pip install "${CLAUDE_PLUGIN_ROOT}"`.

Output is English or Chinese (`--lang en|zh`, or `KADIAN_LANG`). Every command takes `--json PATH` for the full data.

## The loop

1. **Measure the music** before planning anything.
   ```bash
   kadian beats music.wav --fps 30 --json beats.json   # tempo, every beat and bar line, frame numbers
   kadian sections music.wav                           # form: intro / build / drop / break, bar by bar
   kadian hits music.wav --tier 2 --fps 30             # the hits worth cutting on, with bar.beat and band
   ```
   Read the warnings: a tempo that "moves" (live music), a low bar-line confidence (pass `--bar-line T`), or "the beat may really be X BPM" (pass `--bpm X`). If the user told you the tempo, pass it as `--bpm` and look at what was measured: a generator's "120 BPM" is often 119.99, and the first beat is rarely at 0.000 s.

2. **Plan on real hits.** Choose each moment from the measured list, not from arithmetic. Biggest visual moments (the reveal, the title, the scene change into the chorus) go on **tier 1** hits: section starts and drops. Ordinary cuts go on tier 2 (kicks, snares, strong notes). Tier 3 is for small things only. Write the plan as you go (see [plan format](references/plan-format.md)): it is what `check` compares against.

3. **Build from the numbers.** Frame = `round(seconds × fps)` of the measured time. In code (Remotion, a script, an ffmpeg filter graph), load `beats.json` / the hits JSON instead of recomputing from BPM. See [code-rendered video](references/code-video.md).

4. **Render, then check the render** — the real file, with its own sound:
   ```bash
   kadian check out.mp4 --plan plan.json --music music.wav
   ```
   It prints a summary and a list of what to fix, each with the time, the frame and what to do. Fix them all, render, check again. Stop when the list is empty or every remaining item is a deliberate choice you can explain.

5. **Look at the frames** where something is wrong:
   ```bash
   kadian frames out.mp4 --frame 493 --count 12 --out f493.png   # contact sheet, the frame outlined
   kadian cuts out.mp4 --from 16.2 --to 16.6 --table             # change of every frame in a range
   ```

6. **Hand it to a person.** Timing is measurable; whether it feels right is not.
   ```bash
   kadian map out.mp4 --plan plan.json --music music.wav --out beatmap   # add --separate for drum/bass/other lanes
   kadian serve beatmap --open
   ```
   They play it, step frame by frame, solo the drums, and press M where something looks off. Their marks land in `beatmap/marks.json` (time, frame, kind, note). Read that file and fix those moments next.

## Rules that make it feel on the beat

These come from real edits that measured "on the beat" and still looked wrong. Details and reasons: [rules](references/rules.md).

- **The change happens on the beat frame.** Something that eases in and stops on the beat has its biggest change several frames *before* the beat, so it reads as late and soft. Cut, appear, flash or flip *on* the beat; ease out *after* it. `check` reports this as `early` with the frame where the change really peaks.
- **Real events carry the beat, not decoration.** A cut, a whip pan, a card turning, a person sitting down, a light switching on, a word appearing. Not a UI element bouncing on every beat, not the whole frame pulsing, not a sweep line crossing the screen: viewers read those as filler, and they make every beat look the same.
- **One continuous motion per transition.** A flip is one card turning through its edge, edge-on exactly on the beat, slowing after; not two cards popping in on separate hinges with a frame where both overlap.
- **Respect the hierarchy.** Save the biggest picture change for the biggest hit. If every beat gets a big change, none of them lands.
- **Stay readable.** Anything with text or a UI needs at least half a beat, usually one or two, on screen. Fast is not the goal; landing is.
- **Hits, not the grid.** Cut on an attack that exists, and know which layer you follow (kick and snare for cuts; hats only for fast flurries). A grid line with nothing playing on it does not feel like a beat.
- **Sound slightly after picture is fine; sound before picture is not.** People notice sound that leads the picture at about 45 ms but tolerate sound that lags up to about 125 ms (ITU-R BT.1359). `check` calls a moment on time within 35 ms either way.

## Reading `check`

- `cut ... N frames late/early`: the render does not match the plan. Usually frame rounding (`floor` instead of `round`), an off-by-one in a sequence start, or a clip trimmed differently from what the code assumes.
- `the nearest hit is X ms after/before`: the moment is off the music; it names the hit to move to (time and frame).
- `no hit in the music within 0.5 s`: something moves where the music says nothing. Move it to a hit, or make it a non-event (a slow move instead of a jump).
- `biggest change is N frames before the beat`: an ease-in into the beat (see the rules).
- `almost nothing changes on screen`: a fade or a tiny element; it cannot read as a beat.
- `big moment on an ordinary hit`: a weight-2/3 moment where the music has no structural hit. Move it, change the music, or lower the weight.
- `unplanned change ... off the hit`: a strong picture jump nobody planned (often a hidden cut in a generated clip, or an element disappearing). Put it on a beat or soften it.
- `big hit with nothing on screen`: a section start or drop that the picture ignores. That is where a cut belongs.
- `the music inside the video is N ms later than the music file`: an offset in the edit or the encoder (AAC adds a few ms). Fix the edit, or pass `--music-offset`.

## Music made by a generator

AI music (and most produced music) keeps an exact tempo but ignores requested lengths and section timings. Generate several takes, measure each with `kadian sections`, pick the one whose form matches the video, and cut it by **whole bars**: joins only on bar lines, with a short crossfade (10–20 ms) that ends just *before* the bar line so the downbeat hit is untouched. Then run `kadian beats` on the result to confirm the grid survived. Details: [rules](references/rules.md#generated-music).

## Limits

- One tempo per bar grid. Rubato, free-time intros or a tempo change mid-track are tracked beat by beat and flagged as "tempo moves"; check those beats by ear.
- Band labels (low / mid / high) are approximations from the mix. For kick / snare / hat lanes, use `kadian map --separate` (Demucs) or `--stems DIR`.
- The tempo can come out at double or half speed; the output says when that is likely. You decide with `--bpm`.
- It measures timing. It cannot tell whether a cut is a good cut.
