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

When cutting existing video clips, AI-generated clips (Veo / Kling / Seedance), or still images to music, **do not hand-write giant `ffmpeg -filter_complex` strings**. Scan a single clip (`kadian clip clip1.mp4 --fps 30`) or batch-scan an entire media folder into an energy/color inventory and matched `shots.json`:

```bash
kadian scan footage/ --fps 30 --aspect 9:16 --sheet contact_sheet.png --match soundtrack.wav --transitions --out shots.json --fx
```

Then refine or author `shots.json` referencing the measured hit times:

```json
{
  "fps": 30,
  "width": 1080,
  "height": 1920,
  "fit": "cover",
  "music": "soundtrack.wav",
  "music_gain": 1.0,
  "target_lufs": -14.0,
  "auto_balance": true,
  "voiceover": "narration.wav",
  "speech": "narration.srt",
  "captions": "narration.srt",
  "duck_db": -9,
  "lead_frames": 1,
  "sfx": [
    {"at": 4.284, "src": "builtin:riser", "gain": 0.85},
    {"at": 8.338, "src": "builtin:whoosh", "gain": 1.0}
  ],
  "shots": [
    {"src": "intro.mp4", "in": 0.4, "until": 4.284, "speed": "fit", "crop": "auto", "keep_audio": true, "j_cut_ms": 120, "name": "opening"},
    {"src": "action.mp4", "align_source_t": 1.65, "align_video_t": 6.311, "until": 8.338, "fx": "punch", "transition": "dissolve", "transition_ms": 200, "speed_ramp": "impact", "focus": [0.7, 0.4], "name": "drop punch", "weight": 3},
    {"src": "poster.png", "until": 10.365, "fx": "flash", "motion": "zoom_in", "name": "title card", "weight": 2}
  ]
}
```

### Per-shot fields

| shot field | meaning |
|---|---|
| `src` | path to video clip or still image (`.png`, `.jpg`, `.webp`, etc.) |
| `until` / `until_frame` | end time (seconds) or end frame on the output timeline (preferred — avoids drift) |
| `duration` / `frames` | alternative to `until`: length of this shot |
| `in` | start offset inside the source clip, in seconds (use `safe_active.start_t` from `kadian clip` to skip AI wobble heads) |
| `align_source_t` + `align_video_t` | aligns a source clip's action peak directly onto a target beat time in the output |
| `fx` | grid-preserving impact overlay starting on frame 0 of the incoming shot: `none` \| `flash` \| `flash_black` \| `punch` \| `whip` |
| `motion` | camera motion on stills or clips: `none` \| `zoom_in` \| `zoom_out` \| `pan_left` \| `pan_right` |
| `transition` | zero-drift `xfade` across the cut into this shot: `none` \| `dissolve` \| `fadeblack` \| `fadewhite` \| `wipeleft` \| `wiperight` \| `slideleft` \| `zoomin` (with `transition_ms` default `200` or `transition_frames`) |
| `crop` / `focus` | smart framing center when `fit="cover"`: `crop`: `"auto"` \| `"center"` \| `"left"` \| `"right"` \| `"top"` \| `"bottom"`, or normalized `focus: [x, y]` (`0..1`) |
| `speed` | constant playback speed multiplier (e.g. `1.5`) or `"fit"` to fit source `[in..out]` cleanly across the shot duration |
| `speed_ramp` | analytic grid-preserving speed curve (`"impact"`, `"ramp_in"`, `"ramp_out"` or `{"mode": "...", "strength": 0.45}`) that finishes strictly at `until` |
| `keep_audio` | `true` to keep this clip's source audio mixed onto the bed |
| `audio_gain` / `duck` | source clip audio gain multiplier (default `1.0`); `duck: true` triggers BGM ducking during this clip |
| `j_cut_ms` / `l_cut_ms` | pull clip audio earlier than the visual cut (`j_cut_ms`) or linger past it (`l_cut_ms`) in ms |
| `sfx` | optional per-shot SFX cue (`builtin:*` or WAV path, aligned on shot start or explicit `at`) |
| `loop` | `true` to loop a short clip if the shot is longer than the clip |
| `name`, `weight` | written into the matching `plan.json` for `kadian check` |

### Top-level `shots.json` audio, loudness & captions fields

| top-level field | meaning |
|---|---|
| `music`, `music_offset`, `music_gain` | music path, start offset in seconds, and linear mix gain |
| `sfx` | list of `{"at": sec, "src": "builtin:riser|whoosh|sub_drop|hit|tick" | path, "align": "peak"\|"end"\|"onset"\|"start", "gain": float}` sample-aligned to real beats |
| `voiceover` | path (or `{"src": ..., "offset": 0.0, "gain": 1.0}`) mixed cleanly with smooth BGM auto-ducking |
| `speech` | SRT / VTT / Whisper JSON / ElevenLabs JSON path used to compute exact ducking spans |
| `duck_db` | music attenuation in dB during active speech/voiceover (default `-9`; `0` disables) |
| `target_lufs`, `auto_balance` | normalize final mix to ITU-R BS.1770-4 loudness (e.g. `-14.0` via `--target-lufs`) and auto-balance speech vs BGM (`--auto-balance`) |
| `captions` | `.ass` file or SRT/Whisper JSON path (auto-styled & beat-snapped) burned onto output (`--captions`) |
| `lead_ms` / `lead_frames` | stores perceptual visual lead in emitted `plan.json` so `check` expects music `lead` after cuts |

Render + emit exact matching `plan.json` (use `--draft` for fast 640p previews), then verify (and optionally auto-repair) immediately:

```bash
kadian assemble shots.json --draft --out draft.mp4 --plan-out plan.json
kadian assemble shots.json --auto-balance --target-lufs -14 --out out.mp4 --plan-out plan.json
kadian check out.mp4 --plan plan.json --music soundtrack.wav --perceptual --strict --sheets diag --json check.json
# If off-beat cuts or peaks slipped, deterministically patch + re-render:
kadian repair shots.json --check check.json --out shots.fixed.json --render out.mp4 --plan-out plan.json
```

`kadian assemble` enforces constant frame rate (`fps`), uniform smart-framed resolution (`cover`/`focus` or `contain`), exact integer frame counts (`trim=start_frame:end_frame` & zero-drift `xfade`), sample-exact SFX alignment, broadcast LUFS mixing, and styled ASS subtitles.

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
- **Generate `plan.json` from the same constants** the timeline uses, and run `kadian plan music.wav --check plan.json --fps 30 --perceptual --strict` **before** rendering.

---

## HyperFrames (HTML + GSAP deterministic frame rendering)

When building code-rendered videos in pure HTML/CSS/GSAP captured frame-by-frame by Playwright/Puppeteer (HyperFrames pattern):

1. Export real hit times from kadian:
   ```bash
   kadian brief music.wav --fps 30 --arc --lead-frames 1 --plan-out plan.json --json brief.json
   ```
2. Drive a paused master GSAP timeline on an exact `frame / fps` clock (`window.__seekFrame(f)`) so CSS transitions and `requestAnimationFrame` drift never contaminate frame timing:
   ```js
   const FPS = plan.fps;
   const tl = gsap.timeline({ paused: true });

   // Snap cuts / reveals ON the beat timestamp, then ease OUT afterward ("power3.out")
   for (const m of plan.moments) {
     tl.addLabel(m.name, m.t);
     if (m.kind === "cut") {
       tl.set(`#scene-${m.frame}`, { autoAlpha: 1 }, m.t);
       tl.fromTo(`#scene-${m.frame} .card`, { scale: 1.08 }, { scale: 1.0, duration: 0.25, ease: "power3.out" }, m.t);
     } else if (m.kind === "hit") {
       tl.fromTo(`#${m.name}`, { scale: 1.25, filter: "brightness(1.5)" }, { scale: 1.0, filter: "brightness(1.0)", duration: 0.3, ease: "power2.out" }, m.t);
     }
   }

   // Deterministic frame stepper called by headless capture loop
   window.__renderFrame = (frameIndex) => {
     tl.seek(frameIndex / FPS, false);
   };
   ```
3. **Avoid GSAP `power2.in` landing *on* `m.t`**: an ease-in reaches top velocity before `m.t` and slows down *into* `m.t`, which `kadian check` flags as `early N frames`. Always place keyframes at `m.t` (with `.set` or `fromTo(..., m.t)` + `.out` ease).
4. Mux rendered frames with `soundtrack.wav` using FFmpeg (`-r 30`) and immediately run `kadian check out.mp4 --plan plan.json --music soundtrack.wav --perceptual --strict --sheets diag`.

## Checking a single animation

```bash
kadian cuts out.mp4 --from 16.2 --to 16.6 --table     # change per frame: where is the peak?
kadian frames out.mp4 --at 16.446 --count 12          # what those frames look like
```

The frame with the biggest `change` is the one the eye takes as "the moment". It should be the planned frame.
