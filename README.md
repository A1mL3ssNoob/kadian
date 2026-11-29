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
</p>

---

## Why kadian

Cutting to music (*卡点*) is one of the hardest things for an AI making video: it cannot hear the soundtrack, cannot see which frame changes, and breaks beat grids when hand-writing `ffmpeg acrossfade` or calculating cuts from a nominal BPM.

**kadian closes the full autonomous loop:**

| Stage | Command | What it solves |
|---|---|---|
| **1. Listen** | `kadian brief` | Real tempo (0.001 BPM), bar lines, sections, drops, pre-drop breaks, tier-1 anchors |
| **2. Conform** | `kadian conform` | Whole-bar music splicing with pre-downbeat crossfade + automatic grid re-check |
| **3. Scan Clips** | `kadian clip` | Active bounds (skips black/static heads), hidden internal cuts, action peaks |
| **4. Pre-Check** | `kadian plan` | 0.5 s pre-render lint & auto-snap onto real hits before spending minutes rendering |
| **5. Build** | `kadian assemble` *(or Remotion)* | Frame-accurate footage/image montage + exact matching `plan.json` |
| **6. Self-Audit** | `kadian check --strict --sheets` | Catches A/V sync offset, frame drift, early ease-in peaks, flat drops, crowded cuts & filler pulsing + exports PNG diagnostic strips for vision models |

Optional review tools: `kadian preview` generates a 1-second lossless-video click-track MP4 for quick ear-checking; `kadian map` + `kadian serve` opens the interactive Material 3 beat-map workbench.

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
kadian brief music.wav --fps 30 --json brief.json                                    # 1. listen once
kadian conform music.wav --duration 20 --out soundtrack.wav                          # 2. conform length by whole bars
kadian clip clip1.mp4 --fps 30                                                       # 3. scan source clips (if montage)
kadian plan soundtrack.wav --check plan.json --fps 30 --strict                       # 4. 0.5 s pre-render check / --snap
kadian assemble shots.json --music soundtrack.wav --out out.mp4 --plan-out plan.json # 5. assemble (or Remotion code)
kadian check out.mp4 --plan plan.json --music soundtrack.wav --strict --sheets diag  # 6. audit & inspect diag/*.png
```

Three non-negotiable rules:
1. **Never calculate cut times from a nominal BPM** — always use measured timestamps/frames from `brief`, `beats`, or `hits`.
2. **Never hand-write `ffmpeg acrossfade`** to trim or splice music — use `kadian conform` so bar grids stay sample-exact.
3. **Never deliver while `kadian check --strict` exits non-zero** — fix every sync, frame, peak, and hierarchy error first.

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
kadian brief demo/music.wav --fps 30
kadian check demo/video.mp4 --plan demo/plan.json --music demo/music.wav --sheets demo/diag
kadian map demo/video.mp4 --plan demo/plan.json --music demo/music.wav --out demo/map --serve
```

---

## Commands

Every command accepts `--json PATH` (`-` for stdout) and `--lang en|zh` (defaults to `KADIAN_LANG` or system locale).

### Core AI Production Loop

| Command | Purpose |
|---|---|
| `kadian brief MUSIC` | One-stop musical brief: tempo, warnings, sections, drops, breaks/cutouts, tier-1 anchors, optional cue skeleton (`--pace` / `--clips` / `--plan-out`) |
| `kadian conform MUSIC --out OUT` | Splice/trim music strictly by whole bars (`--bars` or `--duration`) with pre-downbeat crossfades and automatic post-splice grid verification |
| `kadian plan MUSIC` | Draft a cue plan on real hits (`--pace` / `--clips` / `--out`), or pre-check (`--check PLAN --strict`) and auto-snap (`--snap OUT`) before rendering |
| `kadian clip VIDEO` | Scan source footage before cutting: usable active bounds, hidden internal cuts, cut-free segments, top action/motion peaks |
| `kadian assemble SHOTS --out OUT` | Frame-accurate montage assembly (video clips + images, action-peak alignment, CFR + resolution fit, audio mux) + exact matching `--plan-out` |
| `kadian check VIDEO --plan P --music M` | Audit A/V sync offset, exact cut frames, early ease-in peaks, hierarchy inversion, crowded cuts, monotonous pulsing; `--sheets DIR` writes diagnostic PNG strips |

### Detailed Measurement

| Command | Purpose |
|---|---|
| `kadian beats MUSIC` | Real tempo (0.001 BPM), every beat & bar line, frame numbers at `--fps` |
| `kadian hits MUSIC` | Every attack: time, frame, bar.beat, grid position, band (`low`/`mid`/`high`, or exact `role` with `--stems`), strength, tier |
| `kadian sections MUSIC` | Bar-by-bar form: level, bass, highs, density, sections, drops, breaks/cutouts |
| `kadian cuts VIDEO` | Frame-by-frame picture cuts & jumps (RGB + histogram-aware); `--table` prints per-frame change |
| `kadian frames VIDEO --frame N` | Contact sheet (PNG) of frames around `N`, labelled with `N` outlined |

### Review & Utilities

| Command | Purpose |
|---|---|
| `kadian preview VIDEO --out OUT` | Fast click-track MP4 (`-c:v copy` + subtle beat/bar/drop clicks) for a 10-second ear-check |
| `kadian map VIDEO ... --out DIR` | Build interactive Material 3 beat-map workbench (dark/light themes, live metronome, ±1.5s loop, solo stems, issue filter, marks) |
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
  "moments": [
    {"t": 4.284, "name": "cut to the street", "kind": "cut", "weight": 2},
    {"frame": 493, "name": "title lands", "kind": "hit"}
  ]
}
```

- `kind`: `cut` (hard cut, exact frame), `hit` (visible motion peaking on frame), `tick` (small accent, music-only).
- `weight`: `1` normal, `2`–`3` structural moments expected to sit on tier-1 hits.

---

## Accuracy

Verified against ground-truth synthetic drums and video (`pytest`, 45 tests, < 30 s):

| Measurement | Verified accuracy |
|---|---|
| Attack onset timing | Within **2 ms** of ground truth; zero false hits on kick/snare/hat grooves |
| Drum band separation | Kicks (`low`), snares (`mid`), lone hats (`high`); exact roles with `--stems` |
| Steady tempo & bar lines (97–140 BPM) | Tempo within **0.005 BPM**, beats within **2 ms**, bar lines exact |
| Drifting tempo (96 → 112 BPM) | Flagged as moving, tracked beat by beat within **5 ms** |
| Whole-bar `conform` splicing | Post-splice beat grid residual **< 1 ms** |
| Hard cuts & isoluminant RGB cuts | Exact frame (**0 frames** error); exact frame grabs |
| Audio-in-video sync offset | Within **1 ms**; shifts ≥ 35 ms fail `check --strict` |

On a real 64-second 60 fps teaser (140 planned moments), a full `kadian check` completes in ~4 seconds.

## Limits

- **Free-time / rubato**: Steady tracks fit one straight grid and drifting tempi are tracked beat by beat, but unmeasured rubato remains approximate.
- **Double / half tempo**: Ambiguous octaves are flagged in output; override with `--bpm`.
- **Overlapping instruments**: Mix-level bands (`low` / `mid` / `high`) are approximate; use `kadian stems` + `--stems DIR` for isolated drum/bass/vocal roles.
- **Creative direction**: kadian enforces timing, sync, hierarchy, and technical rhythm quality; visual taste still benefits from `--sheets`, `preview`, or `map`.

---

## Development

```bash
pip install -e ".[dev]"
pytest
```

## License

[MIT](LICENSE)
