# Video made with code (Remotion, scripts, ffmpeg)

## Get the numbers once, use them everywhere

```bash
kadian beats public/music.wav --fps 30 --json src/beats.json
kadian hits public/music.wav --tier 2 --fps 30 --json src/hits.json
```

`beats.json` has every beat with `t`, `frame`, `bar`, `beat`, plus `bars` (bar lines only), `bpm`, `first_bar_line`. `hits.json` has every attack with `t`, `frame`, `bar`, `beat`, `grid` (`bar` / `beat` / `8th` / `16th` / `off`), `band`, `tier`, `strength`.

## Remotion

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
- **Generate the plan from the same constants** the timeline uses, e.g. a small script that imports the list of cue frames and writes `plan.json` with `{frame, name, kind, weight}`. Then `kadian check out.mp4 --plan plan.json --music public/music.wav`.

## ffmpeg / scripts

- Cut points: `-ss`/`-to` before `-i` are fast but land on keyframes when stream-copying; re-encode (or cut on keyframes you placed) when the cut must be exact. Check with `kadian cuts`.
- Concatenating clips: frame-accurate only if every clip has the same fps and you trim by frames (`trim=start_frame=..:end_frame=..`), not seconds.
- Variable frame rate input (phone footage, screen recordings): convert to constant frame rate first (`-fps_mode cfr -r 30`), or frame numbers mean nothing.

## Checking a single animation

```bash
kadian cuts out.mp4 --from 16.2 --to 16.6 --table     # change per frame: where is the peak?
kadian frames out.mp4 --at 16.446 --count 12          # what those frames look like
```

The frame with the biggest `change` is the one the eye takes as "the moment". It should be the planned frame.
