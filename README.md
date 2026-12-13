<div align="center">

<img src="assets/icon.svg" width="84" height="84" alt="kadian icon">

# kadian

**Put AI-made videos on the beat (卡点).**

An autonomous beat-sync CLI & [Agent Skill](https://agentskills.io) that gives AI agents ears, bar-accurate music cutting, source-clip inspection, frame-accurate montage assembly, and frame-by-frame self-auditing.

[![Tests](https://github.com/A1mL3ssNoob/kadian/actions/workflows/test.yml/badge.svg)](https://github.com/A1mL3ssNoob/kadian/actions/workflows/test.yml)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white)
![License: MIT](https://img.shields.io/badge/license-MIT-34A853)
![Deps: NumPy + FFmpeg](https://img.shields.io/badge/deps-NumPy%20%2B%20FFmpeg-1A73E8)

**English** · [简体中文](README.zh-CN.md) · [`SKILL.md`](skills/kadian/SKILL.md) · [`llms.txt`](llms.txt)

[Quick Start](#quick-start) · [For AI Agents](#for-ai-agents-install--operating-guide) · [How It Works](#how-it-works) · [Commands](#commands) · [Accuracy](#accuracy)

</div>

---

## Quick Start

> [!TIP]
> **Just tell your AI.** Paste this into Claude Code, Cursor, Codex, Gemini CLI, or any coding agent — it will install both the CLI and the Agent Skill automatically:

```text
Install the kadian beat-sync CLI and Agent Skill from https://github.com/A1mL3ssNoob/kadian and verify it works.
```

<p align="center">
  <img src="docs/beatmap.png" alt="kadian beat map workbench: music lanes, frame-by-frame picture change, planned moments and findings" width="100%">
  <br>
  <sub>Footage in the screenshot: CC0 landscape photos from Wikimedia Commons (Aoraki Sunrise by Aleks Dahlberg, and others), cut to the <code>kadian demo</code> track.</sub>
</p>

---

## Why kadian

Cutting to music (*卡点*) is one of the hardest things for an AI making video: it cannot hear the soundtrack, cannot see which frame changes, and breaks beat grids when hand-writing `ffmpeg acrossfade` or calculating cuts from a nominal BPM.

**kadian closes the full autonomous loop:**

| Stage | Command | What it solves |
|---|---|---|
| **1. Listen & Style** | `kadian brief --arc` / `kadian style` | Real tempo (0.001 BPM), `tempo_shift`, bar lines, `beat_cut`/`phrase_flow` modes, drops, buildups, breaks, endings & reference style extraction |
| **2. Conform & Clean** | `kadian conform --window best` / `kadian trim-silence` | Whole-bar music splicing with grid re-check + dead-air silence removal with speech timestamp remapping |
| **3. Scan Media** | `kadian scan --aspect 9:16 --sheet --match` | Folder-wide energy/color/saliency (`focus_xy`) indexing, `safe_active` wobble trim, cyan crop-box sheet, lookalike avoidance & auto-matched `shots.json` |
| **4. Pre-Check & Captions** | `kadian plan --perceptual --speech` / `kadian captions` | 0.5 s pre-render lint, ITU-R BT.1359 thresholds, pause safety, style transfer & vertical-safe beat-snapped dynamic subtitles (`.ass`/`.srt`) |
| **5. Build** | `kadian assemble` *(Remotion / HyperFrames)* | Frame-accurate montage with FX, camera motion (`zoom_in`, `pan_left`), zero-drift `xfade` transitions, smart `crop`/`focus`, `builtin:*` SFX, LUFS normalization, `--draft` 640p preview & burned captions |
| **6. Self-Audit & Repair** | `kadian check --strict --perceptual --sheets` + `kadian repair --render` | Catches A/V offset, frame drift, early ease-in peaks, flat drops, missed hits, crowded cuts, mid-word cuts & deterministically patches/splits `shots.json` |
| **7. Handoff / MCP** | `kadian export` / `kadian mcp` | Exports beat-marked OTIO, FCPXML, Premiere XML, EDL & JianYing drafts preserving speed, J/L audio, `builtin:*` SFX & subtitles; runs stdio MCP server (17 tools) |

Optional review tools: `kadian preview` generates a 1-second lossless-video click-track MP4 for quick ear-checking; `kadian map` + `kadian serve` opens the interactive beat-map workbench.

---

## For AI Agents: Install & Operating Guide

> [!IMPORTANT]
> If a user asked you to install or use `kadian` (or only gave you `A1mL3ssNoob/kadian`), follow Steps 1–4 below verbatim.

### 1. Install the CLI and verify FFmpeg

```bash
python -m pip install git+https://github.com/A1mL3ssNoob/kadian.git
kadian --version
ffmpeg -version && ffprobe -version
```

- **Requirements**: Python 3.9+, `ffmpeg` and `ffprobe` on `PATH`. Only Python dependency is `numpy`.
- **If FFmpeg is missing**: Windows `winget install Gyan.FFmpeg` · macOS `brew install ffmpeg` · Ubuntu/Debian `sudo apt install -y ffmpeg`.
- **Optional Demucs stems** *(only install if the user asks for drum/bass/vocal splitting)*:
  `python -m pip install "kadian[stems] @ git+https://github.com/A1mL3ssNoob/kadian.git"` *(pulls PyTorch)*.

### 2. Install the Agent Skill (`skills/kadian`)

Install the full `skills/kadian/` directory (**including both `SKILL.md` and `references/`**) into your host's skills location:

| Agent / IDE | Install target |
|---|---|
| **Claude Code (plugin)** | `/plugin marketplace add A1mL3ssNoob/kadian` → `/plugin install kadian@kadian` |
| **Claude Code (manual)** | `~/.claude/skills/kadian` |
| **Codex CLI** | `~/.codex/skills/kadian` *(or project `.agents/skills/kadian`)* |
| **Cursor** | `~/.cursor/skills/kadian` *(or project `.cursor/skills/kadian`)* |
| **Gemini CLI / Antigravity / other Agent Skills hosts** | `~/.gemini/skills/kadian` or `.agents/skills/kadian` |

Copy from GitHub *(replace `<SKILLS_DIR>` with the target above)*:

```bash
# macOS / Linux
git clone --depth 1 https://github.com/A1mL3ssNoob/kadian.git /tmp/kadian-repo \
  && mkdir -p <SKILLS_DIR> \
  && cp -R /tmp/kadian-repo/skills/kadian <SKILLS_DIR>/kadian \
  && rm -rf /tmp/kadian-repo
```

```powershell
# Windows PowerShell
git clone --depth 1 https://github.com/A1mL3ssNoob/kadian.git "$env:TEMP\kadian-repo"
New-Item -ItemType Directory -Force -Path "<SKILLS_DIR>" | Out-Null
Copy-Item -Recurse -Force "$env:TEMP\kadian-repo\skills\kadian" "<SKILLS_DIR>\kadian"
Remove-Item -Recurse -Force "$env:TEMP\kadian-repo"
```

### 3. Smoke-test before replying

```bash
kadian --version
kadian demo /tmp/kadian-smoke && kadian brief /tmp/kadian-smoke/music.wav --fps 30 && rm -rf /tmp/kadian-smoke
```

Report back: installed `kadian` version, FFmpeg status, and the exact path where `skills/kadian` was installed.

### 4. Operating contract when creating a beat-synced video

Read [`skills/kadian/SKILL.md`](skills/kadian/SKILL.md) first (plus [`code-video.md`](skills/kadian/references/code-video.md), [`rules.md`](skills/kadian/references/rules.md), and [`plan-format.md`](skills/kadian/references/plan-format.md)).

```bash
kadian style ref.mp4 --out style.json                                                     # optional: extract pacing/FX template
kadian trim-silence vo_raw.wav --out vo.wav --speech vo.json --speech-out vo_tight.json  # optional: strip dead air & remap words
kadian brief music.wav --fps 30 --arc --style style.json --json brief.json                # 1. listen once (with arc & modes)
kadian conform music.wav --duration 20 --window best --out soundtrack.wav                 # 2. conform length sliding to best drop+ending
kadian scan footage/ --aspect 9:16 --sheet sheet.png --match soundtrack.wav --transitions --out shots.json # 3. smart scan & match
kadian plan soundtrack.wav --check plan.json --fps 30 --perceptual --speech vo_tight.json --strict         # 4. 0.5s pre-check
kadian captions vo_tight.json --music soundtrack.wav --style bold --out caps.ass          # optional: beat-snapped vertical captions
kadian assemble shots.json --music soundtrack.wav --voiceover vo.wav --auto-balance --target-lufs -14 --captions caps.ass --out out.mp4 --plan-out plan.json # 5. assemble (--draft for 640p)
kadian check out.mp4 --plan plan.json --music soundtrack.wav --perceptual --speech vo_tight.json --strict --sheets diag # 6. audit (+ repair)
kadian export --format otio --shots shots.json --music soundtrack.wav --captions caps.ass --out out.otio  # 7. export NLE (or kadian mcp)
```

Three non-negotiable rules:
1. **Never calculate cut times from a nominal BPM** — always use measured timestamps/frames from `brief`, `beats`, or `hits` (and respect `mode="phrase_flow"` on drumless sections).
2. **Never hand-write `ffmpeg acrossfade`** to trim or splice music — use `kadian conform` so bar grids stay sample-exact.
3. **Never deliver while `kadian check --strict` exits non-zero** — use `kadian repair` or fix every sync, frame, pre-cut lead, peak, hierarchy, and speech-cut error first.

---

## How It Works

What `kadian check` reports on a render with planted timing mistakes (`kadian demo demo`):

```text
$ kadian check demo/video.mp4 --plan demo/plan.json --music demo/music.wav
demo/video.mp4: 30 fps, 755 frames (25.17 s), 640x360
music: demo/music.wav; 118.399 BPM, steady, first bar line at 0.229 s, one beat = 506.8 ms = 15.20 frames
  the music inside the video matches the music file (+0 ms).

plan: 12 moments
  picture: 8 of 9 cuts on their exact frame
  picture: 2 of 3 hits peak on the beat
  music: 10 of 12 on a hit (within 35 ms), 0 close (within 85 ms), 2 off
...
5 to fix:
    8.338s  f250   cut "bar 5 (rendered 2 frames late)": the picture jumps at frame 252, 2 frames late.
   10.230s  f307   "bar 6 (timed on a nominal 120 BPM grid)": nearest strong hit is 135 ms after (bar 6 beat 1). Move to 10.365s (f311).
   13.406s  f402   "break: a card slides in": no hit in the music within 0.5 s.
   16.446s  f493   hit "box eases in and stops on the beat": biggest change is at f486, 7 frames (233 ms) early.
   22.527s  f676   big hit (new section, bar 12 beat 1) with nothing happening on screen.
```

Try it locally in 10 seconds:

```bash
kadian demo demo
kadian brief demo/music.wav --fps 30 --arc
kadian check demo/video.mp4 --plan demo/plan.json --music demo/music.wav --perceptual --sheets demo/diag
kadian export --format otio --music demo/music.wav --plan demo/plan.json --out demo/timeline.otio
kadian map demo/video.mp4 --plan demo/plan.json --music demo/music.wav --out demo/map --serve
```

---

## Commands

Every command accepts `--json PATH` (`-` for stdout) and `--lang en|zh` (defaults to `KADIAN_LANG` or system locale).

### Core AI Production Loop

| Command | Purpose |
|---|---|
| `kadian brief MUSIC` | One-stop musical brief: tempo, `tempo_shift` warnings, sections (`beat_cut`/`phrase_flow`, `beat_confidence`), buildups, drops, breaks/cutouts, natural endings, tier-1 anchors, optional cue skeleton (`--pace` / `--clips` / `--arc` / `--style` / `--speech` / `--lead-frames` / `--plan-out`) |
| `kadian style VIDEO` | Extract editorial pacing arc, median shot duration, and flash-cut ratio from any reference video into a reusable `style.json` template |
| `kadian conform MUSIC --out OUT` | Splice/trim music strictly by whole bars (`--bars` or `--duration`; `--window best` slides to strongest drop+ending window) with pre-downbeat crossfades and automatic post-splice grid verification |
| `kadian trim-silence SRC --out OUT` | Strip dead-air pauses from narration audio/video (`--thresh-db`, `--min-silence-ms`, `--keep-pad-ms`) and remap `--speech` transcript timestamps |
| `kadian plan MUSIC` | Draft dynamic-arc cue plans (`--arc` / `--style` / `--speech` / `--lead-frames` / `--clips` / `--out`), or 0.5 s pre-check (`--check PLAN --perceptual --speech --strict`) and auto-snap (`--snap OUT`) before rendering |
| `kadian clip VIDEO` | Scan source footage before cutting: usable active & wobble-safe (`safe_active`) bounds, hidden internal cuts, cut-free segments, color/motion/saliency (`focus`) metadata, and top action/motion peaks |
| `kadian scan PATHS...` | Batch scan folders/files for motion energy, colors & saliency focus, generate a contact sheet (`--sheet PNG`, with cyan `--aspect 9:16` crop box overlays), or match onto MUSIC into `shots.json` (`--match MUSIC --fx --transitions`) |
| `kadian captions SPEECH --out OUT` | Generate vertical-safe (`MarginV >= 20%`), beat-snapped short-chunk subtitles in `.ass` (`bold` active word / `karaoke` / `minimal`) or `.srt` |
| `kadian assemble SHOTS --out OUT` | Frame-accurate montage assembly (clips + stills, `fx`, camera `motion`, zero-drift `xfade` `transition`, smart `crop`/`focus`, `speed`/`speed_ramp`, `builtin:*` SFX, `--target-lufs`/`--auto-balance`, `keep_audio` J/L cuts, `--draft` 640p, `--captions`) + `--plan-out` |
| `kadian check VIDEO --plan P --music M` | Audit A/V sync offset, exact cut frames, early ease-in peaks, hierarchy inversion, crowded cuts, monotonous pulsing & mid-word `--speech` cuts; `--perceptual` enables ITU-R BT.1359 asymmetric thresholds and `--sheets DIR` writes diagnostic PNG strips |
| `kadian repair TARGET --out OUT` | Deterministically patch mistimed `shots.json` or `plan.json/csv` (upgrading flat drops with `fx="flash"` and splitting missed tier-1 hits), optionally re-rendering & re-verifying (`--render MP4 --draft`) |
| `kadian export --format FMT --out OUT` | Export editable NLE projects preserving speed curves, clip audio J/L cuts, materialized `builtin:*` SFX WAVs & `--captions` tracks (`otio`, `fcpxml`, `premiere`, `edl`, `jianying`) |
| `kadian mcp` | Run kadian as a zero-dependency stdio JSON-RPC 2.0 MCP server exposing 17 tools |

### MCP Client Integration

Add kadian to Claude Desktop, Cursor, or any MCP-compatible agent client:

```json
{
  "mcpServers": {
    "kadian": {
      "command": "kadian",
      "args": ["mcp"]
    }
  }
}
```

### Detailed Measurement

| Command | Purpose |
|---|---|
| `kadian beats MUSIC` | Real tempo (0.001 BPM), `tempo_shift` detection, every beat & bar line, frame numbers at `--fps` |
| `kadian hits MUSIC` | Every attack: time, frame, bar.beat, grid position, band (`low`/`mid`/`high`, or exact `role` with `--stems`), strength, tier |
| `kadian sections MUSIC` | Bar-by-bar form: level, bass, highs, density, sections (`beat_cut`/`phrase_flow`), buildups, drops, breaks/cutouts & natural endings |
| `kadian cuts VIDEO` | Frame-by-frame picture cuts & jumps (RGB + histogram-aware); `--table` prints per-frame change |
| `kadian frames VIDEO --frame N` | Contact sheet (PNG) of frames around `N`, labelled with `N` outlined |

### Review & Utilities

| Command | Purpose |
|---|---|
| `kadian preview VIDEO --out OUT` | Fast click-track MP4 (`-c:v copy` + subtle beat/bar/drop clicks) for a 10-second ear-check |
| `kadian map VIDEO ... --out DIR` | Build the interactive beat-map workbench (light/dark themes, bar·beat readout, live metronome, ±1.5s loop, solo stems, issue filter, marks) |
| `kadian serve DIR` | Serve a beat-map folder locally; marks save to `DIR/marks.json` |
| `kadian stems MUSIC OUT` | Split audio into drums, bass, other, vocals with Demucs *(optional `[stems]` extra)* |
| `kadian demo DIR` | Generate a synthetic example project with five planted timing mistakes |

---

## Concepts

### Accent Tiers

| Tier | Musical role | Visual role |
|---|---|---|
| **Tier 1** | Section starts, drops, standout structural peaks | Biggest visual moments (scene change, reveal, drop hit) |
| **Tier 2** | Strong kicks, snares, loud notes | Ordinary cuts & primary hits |
| **Tier 3** | Hi-hats, ghost notes, soft pickups | Fast flurries or small ticks only |

### Plan Format

`plan.json` (or CSV) lists the moments your edit intends to land on the music — ideally emitted from the same constants or via `kadian assemble --plan-out`. Full spec: [`plan-format.md`](skills/kadian/references/plan-format.md).

```json
{
  "fps": 30,
  "lead_ms": 33.33,
  "moments": [
    {"t": 4.284, "name": "cut to the street", "kind": "cut", "weight": 2},
    {"frame": 493, "name": "title lands", "kind": "hit"}
  ]
}
```

- `kind`: `cut` (hard cut, exact frame), `hit` (visible motion peaking on frame), `tick` (small accent, music-only).
- `weight`: `1` normal, `2`–`3` structural moments expected to sit on tier-1 hits.
- `lead_ms`: optional top-level visual lead (ms); `check` and `plan` evaluate music alignment at `t + lead_ms`.

---

## Accuracy

Verified against ground-truth synthetic drums, audio SFX, subtitle transcripts, and video (`pytest`, 67 tests passing):

| Measurement | Verified accuracy |
|---|---|
| Attack onset timing | Within **2 ms** of ground truth; zero false hits on kick/snare/hat grooves |
| Drum band separation | Kicks (`low`), snares (`mid`), lone hats (`high`); exact roles with `--stems` |
| Steady tempo & bar lines (97–140 BPM) | Tempo within **0.005 BPM**, beats within **2 ms**, bar lines exact |
| Drifting tempo (96 → 118 BPM) | Flagged with `tempo_shift`, tracked beat by beat within **5 ms** |
| Whole-bar `conform` & `--window best` | Post-splice beat grid residual **< 1 ms**; auto-selects strongest drop+ending window |
| Cuts, FX, `motion` & `xfade` transitions | Exact **0-frame** drift across `flash`, `punch`, `whip`, `speed_ramp`, still `zoom_in`, and `xfade` |
| SFX, ITU-R BS.1770 LUFS & silence trim | Built-in/external SFX peak **≤ 20 ms**; LUFS normalized within **±0.5 LU**; dead air trimmed with remapped timestamps |
| Vertical captions, style & NLE export | MarginV safe zone **≥ 20%**, beat-snapped ASS burn-in, reference `style` transfer; OTIO/FCPXML/Premiere/EDL/JianYing validated cleanly |
| Audio-in-video sync | Within **1 ms**; shifts ≥ 35 ms fail `check --strict` |

On a real 64-second 60 fps teaser (140 planned moments), a full `kadian check` completes in ~4 seconds.

## Limits

- **Free-time / rubato / ambient sections**: Steady tracks fit one straight grid, drifting tempi trigger `tempo_shift` and beat-by-beat tracking, and drumless / low-confidence sections are tagged `phrase_flow` so edits follow phrasing instead of forcing hard beat cuts.
- **Double / half tempo**: Ambiguous octaves are flagged in output; override with `--bpm`.
- **Overlapping instruments**: Mix-level bands (`low` / `mid` / `high`) are approximate; use `kadian stems` + `--stems DIR` for isolated drum/bass/vocal roles.
- **Creative direction**: kadian enforces timing, sync, hierarchy, speech pause safety, and technical rhythm quality; review taste via `--sheets`, `preview`, `map`, or hand off to an NLE via `kadian export`.

---

## Development

```bash
pip install -e ".[dev]"
pytest
```

## License

[MIT](LICENSE)
