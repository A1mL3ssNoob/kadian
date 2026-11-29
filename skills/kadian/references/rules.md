# Rules for cutting to music, and why

Each rule below came from an edit that a tool said was "on the beat" and a person still said was not. The numbers are what `kadian check` measures.

## Measure the grid; never time from a nominal BPM

A track labelled 120 BPM may measure 119.991. Over one minute that is 4.5 ms, harmless; but a first beat at 0.23 s instead of 0 s shifts every cut by 0.23 s, and a stitched or re-generated track can be off by tens of ms at the joins. `kadian beats` fits one straight grid through every attack and reports how well it fits (`attacks sit within X ms`). If the fit is poor or the offsets per 8 s window wander, the tempo moves; use the per-beat list in the JSON, not a BPM.

## Hits, not grid lines

A grid line where nothing plays does not feel like a beat. Cut on attacks that exist (`kadian hits`). Know which layer you follow:

- **Kick and snare** (band `low`, and `mid`/`high` for snares): normal cuts.
- **Hats** (band `high`, tier 3): only for fast flurries (half-beat or quarter-beat montages), and only when the hats are clearly audible.
- **Melodic notes** (piano, bass): fine in quiet sections, where they are the only hits.
- **Structural hits** (tier 1: section start, drop, the strongest hits): the biggest moments.

## The change must be on the beat frame

The eye takes the moment of greatest change as "the event". When an element accelerates in and decelerates to stop on the beat, the greatest change is at the start of the move, often 5–15 frames before the beat; the arrival itself is the smallest change of all. It reads as late and soft, even though the code says it "lands on the beat". Measured on a real teaser: an animated caption sliding in to land on 0:24.5 peaked 15 frames early.

What works:

- **Cut** on the beat frame.
- **Appear** on the beat frame, slightly large, then settle (ease *out* after the beat).
- **Flash** or light change on the beat frame.
- **Turn / flip**: be edge-on (the fastest point) exactly on the beat, decelerate after.
- **Whip pan**: the blur peak on the beat, the new picture readable within 3–4 frames after.

`kadian check` reports `early N frames` for a `hit` moment whose biggest change comes before its frame.

## Real events, not decoration

Beats carried by decoration — a button bouncing every beat, the whole frame pulsing, a background throbbing, a scan line sweeping across the UI — make every beat look the same and read as filler. A person watching said of exactly this: "stop using card shakes as filler beats". Use events that mean something: a cut to the next scene, a page turning, a person sitting down, a light switching on, a word appearing, a counter rolling.

## One continuous motion per transition

A flip done as two cards (the old one hinging away on its top edge, the new one hinging in on its bottom edge) has a frame where both are visible and a pop when the new one snaps into place: it flickers. One card rotating about its centre, front face the old content and back face the new, edge-on exactly on the beat, accelerating for ~5 frames before and decelerating for ~9 after, reads as one smooth beat. Darken it slightly and add a little motion blur near edge-on so the white does not flash.

## Hierarchy

Give the biggest hits the biggest changes. A drop is where the scene change, the title or the reveal goes. If every beat gets a big change, the drop has nothing left. Use the plan's `weight` (1, 2, 3) to say which moments are big; `check` warns when a weight-2/3 moment sits on an ordinary hit.

## Readable beats

At 120 BPM a beat is 15 frames at 30 fps. A screen with text needs at least half a beat to be read, a UI screen one or two beats. Do not add events just to fill beats; show something useful or let the beat pass. Fast montages work because each image is simple.

## Sound and picture

People notice sound *leading* the picture sooner than sound *lagging* it: ITU-R BT.1359 puts the detection thresholds at about 45 ms early and 125 ms late. `check` counts within 35 ms either way as on time and within 85 ms as close, and reports the median offset (`sound comes +7 ms after the picture` is typical and fine).

Always check the rendered file. Encoders and muxers shift audio: AAC adds a few ms of priming, a wrong start offset shifts the whole track. `check --music music.wav` measures the offset between the music file and the sound inside the video, and flags any shift >= 35 ms as an `av_offset` error so `--strict` fails instead of passing silently.

## Generated music

AI music generators (and most produced music) keep the tempo exactly but do not follow requested lengths or section timings: an intro asked for 8 s may last 12. Work with that:

1. Ask for the tempo you planned, and for the form in bars rather than seconds.
2. Generate several takes. Run `kadian brief` (or `kadian sections`) on each: it shows the form bar by bar, drops, and pre-drop breaks/cutouts.
3. Pick the take whose form fits, then conform it **by whole bars** with `kadian conform`:
   ```bash
   kadian conform take.wav --duration 25 --out soundtrack.wav
   # or explicit bar ranges:
   kadian conform take.wav --bars "1-4,7-12" --out soundtrack.wav
   ```
   `kadian conform` joins strictly on bar lines with a 15 ms equal-power crossfade that finishes *just before* the new bar's downbeat (zero grid shift, untouched transient) and automatically re-runs beat detection on the output to prove `grid OK`.
4. Prefer continuing the same take over splicing different takes: different takes may be in a different key or timbre.

## Autonomous self-audit loop

Pre-check `plan.json` against the music in 0.5 s with `kadian plan music.wav --check plan.json --strict` before rendering. After rendering, run `kadian check out.mp4 --plan plan.json --music music.wav --strict --sheets diag`: fix every numeric error (A/V sync, frame drift, early peaks, hierarchy inversion, crowded cuts, monotonous filler pulsing) and visually inspect the PNG strips in `diag/` before delivering the video. If a human wants a quick ear-check, `kadian preview out.mp4 --out preview.mp4` adds a subtle click track in under a second; `kadian map` + `kadian serve` remains available when interactive frame-by-frame browser review is requested.
