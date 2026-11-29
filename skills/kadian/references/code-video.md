# Building beat-synced video (Montage assembly & Code video)

## Get the numbers once, use them everywhere

```bash
kadian brief public/music.wav --fps 30 --json brief.json
kadian beats public/music.wav --fps 30 --json src/beats.json
kadian hits public/music.wav --tier 2 --fps 30 --json src/hits.json
```

`beats.json` has every beat with `t`, `frame`, `bar`, `beat`, plus `bars`, `bpm`, `first_bar_line`. `hits.json` has every attack with `t`, `frame`, `bar`, `beat`, `grid` (`bar` / `beat` / `8th` / `16th` / `off`), `band` (`low` = kick/bass, `mid` = snare/chords, `high` = hats), optional `role` (with `--stems`), `tier`, and `strength`.

---

## Montage assembly with `kadian assemble` (footage, AI video clips, photos)

When cutting existing video clips, AI-generated clips (Veo / Kling / Seedance), or still images to music, **do not hand-write giant `ffmpeg -filter_complex` strings**. First inspect each source clip:

```bash
kadian clip clip1.mp4 --fps 30
```

Then write a `shots.json` shotlist referencing the measured hit times:

```json
{
  "fps": 30,
  "width": 1280,
  "height": 720,
  "fit": "cover",
  "music": "soundtrack.wav",
  "shots": [
    {"src": "intro.mp4", "in": 0.4, "until": 4.284, "name": "opening"},
    {"src": "action.mp4", "align_source_t": 1.65, "align_video_t": 6.311, "until": 8.338, "name": "drop punch", "weight": 2},
    {"src": "poster.png", "until": 10.365, "name": "title card", "weight": 1}
  ]
}
```

| shot field | meaning |
|---|---|
| `src` | path to video clip or still image (`.png`, `.jpg`, `.webp`, etc.) |
| `until` / `until_frame` | end time (seconds) or end frame on the output timeline (preferred — avoids drift) |
| `duration` / `frames` | alternative to `until`: length of this shot |
| `in` | start offset inside the source clip, in seconds (default `0`) |
| `align_source_t` + `align_video_t` | aligns a source clip's action peak (from `kadian clip`) directly onto a target beat time in the output |
| `loop` | `true` to loop a short clip if the shot is longer than the clip |
| `name`, `weight` | written into the matching `plan.json` for `kadian check` |

Render + emit exact matching `plan.json`, then verify immediately:

```bash
kadian assemble shots.json --out out.mp4 --plan-out plan.json
kadian check out.mp4 --plan plan.json --music soundtrack.wav --strict --sheets diag
```

`kadian assemble` enforces constant frame rate (`fps`), uniform resolution (`cover` or `contain`), exact integer frame counts (`trim=start_frame:end_frame`), and sample-aligned audio muxing.

---

## Remotion & code-rendered motion graphics

```ts
import beats from './beats.json';

const FPS = 30; // the composition's fps, the same one passed to kadian --fps
// Bar n, beat k (both from 1), as a frame. Never `n * 4 * 60 / bpm * FPS`: that ignores where
// the first beat really is and accumulates rounding.
export const at = (bar: number, beat = 1) =>
  beats.beats.find((b) => b.bar === bar && b.beat === beat)!.frame;

// Half beats and sixteenths: interpolate between measured beats, then round once.
export const atFrac = (bar: number, beat: number) => {
  const i = beats.beats.findIndex((b) => b.bar === bar && b.beat === Math.floor(beat));
  const a = beats.beats[i], b = beats.beats[i + 1];
  return Math.round((a.t + (beat % 1) * (b.t - a.t)) * FPS);
};

<Sequence from={at(9)} durationInFrames={at(10) - at(9)}>...</Sequence>
```

Rules for the code:

- **Round once**, at the end: `Math.round(seconds * fps)`. Rounding intermediate values (frames per beat) accumulates error: 15.203 frames per beat rounded to 15 is 6 frames off after 30 beats.
- **Make the change on the frame.** For a hit at frame `f`, the visible change happens between `f - 1` and `f`: `opacity = frame >= f ? 1 : 0`, or a spring that *starts* at `f` (overshoot after), not an interpolation that *ends* at `f`.
- **Ease out, after the beat**: `interpolate(frame, [f, f + 8], [1.15, 1], {easing: Easing.out(Easing.cubic)})`.
- **Transitions**: put the midpoint (edge-on, the blur peak, the white frame) on `f`.
- **Generate `plan.json` from the same constants** the timeline uses, and run `kadian plan music.wav --check plan.json --fps 30 --strict` **before** rendering.

## Checking a single animation

```bash
kadian cuts out.mp4 --from 16.2 --to 16.6 --table     # change per frame: where is the peak?
kadian frames out.mp4 --at 16.446 --count 12          # what those frames look like
```

The frame with the biggest `change` is the one the eye takes as "the moment". It should be the planned frame.
