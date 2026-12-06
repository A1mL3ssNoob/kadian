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

## Sound and picture (`--perceptual` & `--lead-frames`)

People notice sound *leading* the picture sooner than sound *lagging* it: ITU-R BT.1359 puts detection thresholds asymmetrically. By default `check` uses symmetric ±35 ms (`ok`) / ±85 ms (`loose`). Pass **`--perceptual`** for asymmetric scoring: sound up to `+50 ms` *after* the visual cut counts as `ok` (`+100 ms` `loose`), while sound arriving > `25 ms` *before* the picture fails `ok` (`60 ms` `loose`). Combining this with a 1-frame visual lead (`--lead-frames 1`, stored in `plan.json` as `lead_ms`) mimics human pro-editor timing.

Always check the rendered file. Encoders and muxers shift audio: AAC adds a few ms of priming, a wrong start offset shifts the whole track. `check --music music.wav` measures the offset between the music file and the sound inside the video, and flags any shift >= 35 ms as an `av_offset` error so `--strict` fails instead of passing silently.

## Phrasing, dynamic arc, speech, loudness & SFX

- **`beat_cut` vs `phrase_flow`**: `kadian brief` labels sections with weak percussive attacks (`mode: "phrase_flow"`). Do not force rigid 1-beat jump cuts over drumless pads or spoken intros—cut on phrase boundaries, use gentle `motion` (`zoom_in`, `pan_left`) or `transition` (`dissolve`), and save rapid cuts for `beat_cut` grooves and drops.
- **Dynamic editorial arc (`--arc`) & `--style`**: Let quiet intros and pre-drop cutouts (`breaks`) breathe so the `drop` lands harder; wrap cleanly on detected `endings` (`hard_stop` / `phrase_end`). Extract a proven cut template from any reference video with `kadian style ref.mp4 --out style.json` and pass `--style style.json` into `brief`, `plan`, or `scan`.
- **Speech, dead air & caption safe zones (`--speech`, `trim-silence`, `captions`)**: Pass SRT, VTT, Whisper JSON, or ElevenLabs Scribe word JSON. Before editing narration, strip dead air with `kadian trim-silence ... --speech ... --speech-out ...`. Keep vertical `9:16` subtitles inside safe margins (`--safe-bottom-pct 0.20` default) with `kadian captions` (`bold` / `karaoke` / `minimal`) and snap entrances to beats.
- **Anchor-aligned SFX (external or `builtin:*`)**: Never drop a 0.5 s riser or whoosh at `0.00s` on a beat; align risers by `"end"` and impacts/whooshes by `"peak"` (`measure_sfx_anchor`). When you lack external sound packs, use procedural built-ins (`builtin:riser`, `builtin:whoosh`, `builtin:sub_drop`, `builtin:hit`, `builtin:tick`).
- **Broadcast LUFS loudness (`--target-lufs`, `--auto-balance`)**: Enable `--auto-balance --target-lufs -14` in `kadian assemble` to balance dialogue (`-16 LUFS` target) cleanly over BGM under ITU-R BS.1770-4 integrated metering with soft peak protection.
- **Smart subject reframing & anti-jump-cut**: In `9:16` vertical edits, never center-crop off-center speakers or focal subjects (`crop: "auto"` or `focus: [x, y]`). `kadian scan --aspect 9:16 --sheet ...` draws cyan crop boxes on thumbnails and avoids consecutive lookalike shots when matching.

## Generated music

AI music generators (and most produced music) keep the tempo steady within a section but drift across generated joins or overshoot target lengths:

1. Ask for the tempo you planned, and for the form in bars rather than seconds.
2. Generate several takes. Run `kadian brief` (or `kadian sections`): inspect `tempo_shift`, `mode`, buildups, drops, breaks/cutouts, and endings.
3. Conform by **whole bars** with `kadian conform` (`--window best` automatically slides to the strongest drop+ending window when shortening a longer take):
   ```bash
   kadian conform take.wav --duration 25 --window best --out soundtrack.wav
   # or explicit bar ranges:
   kadian conform take.wav --bars "1-4,7-12" --out soundtrack.wav
   ```
   `kadian conform` joins strictly on bar lines with a 15 ms equal-power crossfade that finishes *just before* the new bar's downbeat and automatically re-verifies the grid (`grid OK`).

## Autonomous self-audit & handoff loop

Pre-check `plan.json` in 0.5 s with `kadian plan music.wav --check plan.json --perceptual --speech subs.srt --strict`. Iterate quickly in 640p with `kadian assemble --draft` before rendering the final full-res master. After rendering, audit with `kadian check out.mp4 --plan plan.json --music soundtrack.wav --perceptual --speech subs.srt --strict --sheets diag --json check.json`. If defects exist in a shotlist edit, run `kadian repair shots.json --check check.json --out shots.fixed.json --render out.mp4`. Once clean, deliver `out.mp4` or export editable beat-marked timelines (`kadian export --format otio|fcpxml|premiere|edl|jianying --captions caps.srt`).
