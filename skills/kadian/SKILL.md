---
name: kadian
description: End-to-end beat-sync video creation (卡点 / 踩点) for AI agents. Measures a track's real tempo, beat grid, bar lines, sections, drops, breaks, and drum hits to the millisecond; conforms music to target length by whole bars; scans source footage for action peaks and hidden cuts; pre-checks plans before rendering; assembles frame-accurate montages; and audits rendered videos frame by frame (with diagnostic contact sheets and strict A/V sync checks) so you deliver a finished beat-synced video autonomously. Use whenever a user asks to make a beat-synced video (montages, trailers, teasers, ads, lyric/motion-graphics videos via Remotion, code, or footage/AI-generated clips), conform generated music to video length, or fix a video that is off the beat (没卡上点 / 卡点不准 / 不踩点). Needs the kadian CLI and FFmpeg.
license: MIT
compatibility: Python 3.9+, FFmpeg on PATH. Optional stem separation needs PyTorch (`pip install "kadian[stems] @ git+https://github.com/A1mL3ssNoob/kadian.git"`).
---

# kadian: autonomous beat-sync video production

You cannot hear the music and you cannot see which frame changes without measuring. Every timing decision guessed from a nominal BPM number ("120 BPM", "beat 3") drifts. kadian gives you the full autonomous loop — **listen, conform music, scan source clips, pre-check plan, assemble or code-render, audit with numbers and diagnostic frames, and fix until clean** — so the user receives a finished beat-synced video without having to act as a manual editor.

## Setup

```bash
kadian --version || pip install git+https://github.com/A1mL3ssNoob/kadian.git   # or: pip install .
ffmpeg -version                                                                # must be on PATH
```

If installed as a Claude Code plugin, the package ships with it: `pip install "${CLAUDE_PLUGIN_ROOT}"`.
Output is English or Chinese (`--lang en|zh`, or `KADIAN_LANG`). Every command accepts `--json PATH` (or `-` for stdout).

## The autonomous loop

### 1. Listen once (`brief`)
Start with a single compact musical map before designing anything:

```bash
kadian brief music.wav --fps 30 --arc --json brief.json
# Optional: extract editorial pacing/FX template from a reference edit first:
kadian style ref_edit.mp4 --out style.json
kadian brief music.wav --fps 30 --arc --style style.json --json brief.json
```

This reports tempo (to 0.001 BPM), stability & `tempo_shift`, warnings (`tempo_moves`, `low_bar_line_confidence`, `maybe_half_tempo`), bar-by-bar sections with `beat_confidence` and **`mode` (`beat_cut` vs `phrase_flow`)**, **buildups**, **drops**, **breaks / pre-drop cutouts**, **natural endings (`hard_stop` / `phrase_end`)**, and tier-1 structural anchors. Need the full beat grid or every attack? Run `kadian beats music.wav --fps 30 --json beats.json` or `kadian hits music.wav --tier 2 --fps 30 --json hits.json` (pass `--stems DIR` if you separated stems with `kadian stems`). You can also pass `--speech subs.srt --lead-frames 1 --plan-out plan.json` right from `brief`.

### 2. Conform music to target duration (`conform`)
AI-generated music almost never matches your target video length. **Never hand-write `ffmpeg acrossfade` chains** (they eat fade duration and shift every downstream beat). Cut strictly by whole bars with pre-downbeat equal-power crossfades and automatic grid re-verification:

```bash
kadian conform music.wav --duration 20 --window best --out soundtrack.wav   # slide to strongest drop+ending window
kadian conform music.wav --bars "1-4,7-12" --out soundtrack.wav             # or explicit bar ranges
```

Always confirm `post-splice check: ... -> grid OK`, then measure `soundtrack.wav` for all downstream planning.

### 3. Scan source footage / media (`scan` & `clip`)
Before cutting live footage or AI-generated clips (Veo, Kling, Seedance, etc.), either scan a single clip (`kadian clip clip1.mp4 --fps 30 --json clip1.json`) or batch-scan a whole media directory:

```bash
kadian scan footage/ --fps 30 --aspect 9:16 --sheet contact_sheet.png --match soundtrack.wav --transitions --out shots.json --fx
```

- `safe_active` trims AI head/tail wobble frames beyond black borders (`active`).
- `scan --sheet` renders a single labeled highlight PNG so vision models can see every segment with motion energy & dominant hex color; passing `--aspect 9:16` overlays cyan saliency-centered crop boxes (`focus_xy`) so you see exactly what vertical crops keep.
- `--match` pairs segment energy to section intensity (`beat_cut` vs `phrase_flow`), avoids lookalike back-to-back jump cuts, optionally transfers `--style style.json`, and sets `crop: "auto"` / `motion` / `transition` when requested.

### 4. Draft and pre-check the plan BEFORE rendering (`plan`)
Build `plan.json` exclusively from real measured hits (never BPM arithmetic):

```bash
kadian plan soundtrack.wav --fps 30 --pace medium --arc --style style.json --speech subs.srt --lead-frames 1 --out plan.json
```

Validate `plan.json` in 0.5 seconds **before spending minutes rendering**:

```bash
kadian plan soundtrack.wav --check plan.json --fps 30 --perceptual --speech subs.srt --strict
# Or auto-snap minor timing slips / mid-word speech cuts onto pause hits:
kadian plan soundtrack.wav --check plan.json --fps 30 --speech subs.srt --snap plan.json
```

Only start rendering once `plan --check --strict` passes (or every remaining warning is intentional). Full format: [plan-format.md](references/plan-format.md).

### 5. Build captions, clean narration, and assemble (`trim-silence`, `captions`, `assemble`, Remotion)
- **Narration & dynamic captions (optional)**:
  - Strip dead-air pauses and remap word timestamps: `kadian trim-silence vo_raw.wav --out vo.wav --speech vo.json --speech-out vo_trimmed.json`
  - Build vertical-safe, beat-snapped short captions (`.ass` or `.srt`): `kadian captions vo_trimmed.json --music soundtrack.wav --style bold --out caps.ass` (`bold` active-word highlight, `karaoke` `\kf` sweep, `minimal`)
- **Footage / AI clips / image montage**: enrich `shots.json` (`fx`: `flash`/`flash_black`/`punch`/`whip`, still/clip `motion`: `zoom_in`/`zoom_out`/`pan_left`/`pan_right`, zero-drift `transition`: `dissolve`/`fadeblack`/`fadewhite`/`wipeleft`/`wiperight`/`slideleft`/`zoomin`, smart framing `crop`/`focus`, `speed`/`speed_ramp`, `keep_audio`/`j_cut_ms`/`l_cut_ms`, zero-config built-in `builtin:riser|whoosh|sub_drop|hit|tick` SFX or external WAVs, `--target-lufs -14`, `--auto-balance`, `--captions`, `--draft` for fast 640p previews):
  ```bash
  # Fast 640p draft iteration:
  kadian assemble shots.json --music soundtrack.wav --draft --out draft.mp4 --plan-out plan.json
  # Final broadcast-loudness master with captions:
  kadian assemble shots.json --music soundtrack.wav --voiceover vo.wav --auto-balance --target-lufs -14 --captions caps.ass --out out.mp4 --plan-out plan.json
  ```
- **Motion graphics / UI / lyric video (Remotion or HyperFrames HTML+GSAP)**: load `beats.json` / `plan.json` directly into code, round once (`Math.round(seconds * fps)`), and put the biggest visual change *on* the beat frame (ease out *after* it). See [code-video.md](references/code-video.md).

### 6. Audit, repair, and re-verify until clean (`check` & `repair`)
Always verify the rendered file with its own muxed sound:

```bash
kadian check out.mp4 --plan plan.json --music soundtrack.wav --perceptual --speech subs.srt --strict --sheets diag --json check.json
```

- Every problem in `check.json` carries a machine-actionable `fix` (`action`, `target_frame`, `delta_frames`, `target_t`).
- For `shots.json` or `plan.json` edits, run deterministic auto-repair + re-render in one command (upgrades `flat_hierarchy` drops with `fx="flash"` and splits long shots across `missed` tier-1 hits; add `--draft` for fast verification):
  ```bash
  kadian repair shots.json --check check.json --out shots.repaired.json --render out.mp4 --plan-out plan.json
  ```
- `--perceptual` evaluates ITU-R BT.1359 asymmetric thresholds (`-25 ms` early / `+50 ms` late ok); `--speech` flags cuts inside spoken words (`speech_cut`).
- Inspect diagnostic PNG strips in `diag/` with your vision tool (gold border = target beat frame `B`, red border = actual peak frame `P`).

### 7. Deliver or export to NLE / MCP
Deliver `out.mp4` directly, or export editable beat-marked timelines (preserving speed retiming, `keep_audio` J/L-cuts, materialized `builtin:*` SFX WAVs, and subtitle tracks):
```bash
kadian export --format otio --shots shots.json --music soundtrack.wav --captions caps.srt --out timeline.otio
# Supported --format values: otio | fcpxml | premiere | edl | jianying
```
- Quick 10-second ear-check without a browser: `kadian preview out.mp4 --out preview_clicks.mp4`.
- Browser inspection: `kadian map ... --serve` + `kadian serve`.
- Stdio MCP server mode (17 tools): `kadian mcp`.

## Rules that make an edit feel on the beat

Details and evidence: [rules.md](references/rules.md).

- **Change ON the beat frame, ease out AFTER it.** An element that eases in and stops on the beat peaks 5–15 frames early and feels late and soft.
- **Respect `mode` (`beat_cut` vs `phrase_flow`).** Hard-cut drum-driven sections; let ambient/drumless `phrase_flow` sections breathe over whole phrases or subtle cross-cuts.
- **Dynamic pacing arc (`--arc`) & `--style`.** Hold calmer openings and pre-drop cutouts/breaks to amplify drops and hit hard stops cleanly, or match a reference cut's phase density.
- **Never cut inside a spoken word (`--speech`) or waste dead air.** Use `kadian trim-silence` before editing narration, land cuts in natural pauses or use `j_cut_ms`/`l_cut_ms`, and keep vertical captions above the bottom 20% UI overlay (`--safe-bottom-pct`).
- **Zero-config anchor-aligned SFX & LUFS balance.** Use `builtin:riser` (`end`), `builtin:whoosh` (`peak`), `builtin:sub_drop`/`hit`/`tick` (`onset`), and normalize with `--auto-balance` + `--target-lufs -14`.
- **Smart subject reframing & anti-jump-cut.** Never center-crop off-center subjects in `9:16` verticals (`focus`/`crop: "auto"`), and avoid placing visually similar shots back-to-back.
- **Real events & hierarchy over filler decoration.** Save structural `weight >= 2` jumps for tier-1 drops/section starts (`check` flags weak drops as `flat_hierarchy` and repeated beat-bouncing as `monotonous`).
- **Pre-cut visual lead & asymmetric tolerance.** Humans forgive sound arriving 1 frame after a visual cut much more than sound leading the picture (`--lead-frames 1`, `--perceptual`).

## Limits

- Steady tracks use one straight grid; live/drifting tempo triggers `tempo_shift` and beat-by-beat tracking. Free-time rubato and drumless pads are marked `phrase_flow` for phrase-level cutting.
- Double/half tempo ambiguities are flagged (`maybe_half_tempo`); override with `--bpm`.
- Mix band labels (`low` / `mid` / `high`) are approximate when instruments overlap; pass `--stems DIR` (after `kadian stems`) for exact kick / snare / hat / bass / vocals roles.
