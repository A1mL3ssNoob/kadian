<img src="assets/icon.svg" width="64" height="64" alt="">

# kadian · 卡点

**让 AI 独立做出卡在点上的视频。** kadian 为 AI Agent 提供完整闭环：听懂音乐（拍子、段落、高潮、留白）、按整小节无损剪配乐、扫描素材动作峰与隐藏硬切、渲染前 0.5 秒预检计划、帧精确拼装混剪，以及带视觉诊断拼图的成片自检——让模型自己改到能交片，人只需要看结果。

[English](README.md)

卡点是 AI 做视频时最容易翻车的环节：它听不见配乐、看不见画面在哪一帧跳变，手写 `ffmpeg` 拼接又极易漂移。kadian 把整条链路做成确定性工具与 Skill：先用 `brief` 一键看懂全曲，需要调时长就用 `conform` 按整小节无损裁切，剪素材先用 `clip` 扫有效帧和动作峰，动工前用 `plan --check` 预检并对齐计划，用 `assemble` 拼装素材（或配合 Remotion 写代码），最后用 `check --strict --sheets` 逐项验收到通过（涵盖音画整体偏移、差帧、缓入提前、层次拉平、过密闪切与机械抖动）。需要人工快速复核时，还提供 1 秒生成的节拍提示音预览片（`preview`）和可选的交互式卡点地图网页（`map` / `serve`）。

```
$ kadian check video.mp4 --plan plan.json --music music.wav --lang zh
video.mp4：30 帧/秒，755 帧（25.17 秒），640x360
配乐：music.wav；118.399 BPM，速度稳定，第一条小节线在 0.229 秒，一拍 506.8 毫秒 = 15.20 帧
  视频里的配乐和配乐文件对得上（+0 毫秒）。

计划：12 个卡点
  画面：9 个切点里 8 个正好在计划的那一帧
  画面：3 个动作里 2 个的最大变化落在拍点上
  音乐：12 个里 10 个卡在重音上（35 毫秒内），0 个差一点（85 毫秒内），2 个没卡上
……
要改的 5 处：
    8.338s  f250   切点「bar 5 (rendered 2 frames late)」：画面在第 252 帧才切，晚了 2 帧。……
   10.230s  f307   「bar 6 (timed on a nominal 120 BPM grid)」：最近的重音在画面之后 135 毫秒（低频（底鼓/贝斯），第 6 小节第 1 拍）。改到 10.365 秒（第 311 帧……）。
   13.406s  f402   「break: a card slides in」：前后 0.5 秒音乐里都没有重音，画面在动，音乐却没有点。
   16.446s  f493   动作「box eases in and stops on the beat」：变化最大的是第 486 帧，比拍点早 7 帧（233 毫秒）——动作在落拍之前就快做完了，看起来反而晚、没劲。……
   22.527s  f676   结构重拍（新段落开始，第 12 小节第 1 拍），画面上什么都没发生。……
```

![卡点工作台：音乐各轨、画面逐帧变化、计划卡点与检查结果](docs/beatmap.png)

## 快速上手（直接让你的 AI 装）

把下面这句话直接发给 Claude Code、Cursor、Codex、Gemini CLI 或任意编程 Agent 即可：

```text
帮我从 https://github.com/A1mL3ssNoob/kadian 安装 kadian 卡点工具和 Skill，并验证能正常运行。
```

---

## 给 AI Agent 的安装与执行手册

> **如果你是 AI Agent，用户刚让你安装或使用 `kadian`（或只发了仓库名 `A1mL3ssNoob/kadian`），请直接按下面 4 步执行。**

### 1. 安装 CLI 并检查 FFmpeg

```bash
python -m pip install git+https://github.com/A1mL3ssNoob/kadian.git
kadian --version
ffmpeg -version && ffprobe -version
```

- 环境要求：Python 3.9+、PATH 中有 `ffmpeg` 和 `ffprobe`。Python 仅依赖 `numpy`。
- 如缺少 `ffmpeg`，先帮用户安装（Windows: `winget install Gyan.FFmpeg`；macOS: `brew install ffmpeg`；Ubuntu/Debian: `sudo apt install -y ffmpeg`）。
- 仅当用户明确需要 Demucs 拆轨（鼓/贝斯/人声分离）时再装可选依赖：`python -m pip install "kadian[stems] @ git+https://github.com/A1mL3ssNoob/kadian.git"`（会拉取 PyTorch）。

### 2. 安装 Agent Skill（`skills/kadian`）

把仓库里的整个 `skills/kadian/` 目录（**必须包含 `SKILL.md` 和 `references/`**）安装到你当前所属 Agent 的 skills 目录：

| Agent / IDE | 安装方式或目标目录 |
|---|---|
| **Claude Code（插件）** | `/plugin marketplace add A1mL3ssNoob/kadian` 再 `/plugin install kadian@kadian` |
| **Claude Code（目录）** | `~/.claude/skills/kadian` |
| **Codex CLI** | `~/.codex/skills/kadian`（或项目内 `.agents/skills/kadian`） |
| **Cursor** | `~/.cursor/skills/kadian`（或项目内 `.cursor/skills/kadian`） |
| **Gemini CLI / Antigravity / 其他 Agent Skills 宿主** | `~/.gemini/skills/kadian` 或 `.agents/skills/kadian` |

一键拷贝命令（将 `<SKILLS_DIR>` 替换为上表对应目录）：

```bash
# macOS / Linux
git clone --depth 1 https://github.com/A1mL3ssNoob/kadian.git /tmp/kadian-repo && mkdir -p <SKILLS_DIR> && cp -R /tmp/kadian-repo/skills/kadian <SKILLS_DIR>/kadian && rm -rf /tmp/kadian-repo
```

```powershell
# Windows PowerShell
git clone --depth 1 https://github.com/A1mL3ssNoob/kadian.git "$env:TEMP\kadian-repo"; New-Item -ItemType Directory -Force -Path "<SKILLS_DIR>" | Out-Null; Copy-Item -Recurse -Force "$env:TEMP\kadian-repo\skills\kadian" "<SKILLS_DIR>\kadian"; Remove-Item -Recurse -Force "$env:TEMP\kadian-repo"
```

### 3. 装完做一次冒烟验证再回复用户

```bash
kadian --version
kadian demo /tmp/kadian-smoke && kadian brief /tmp/kadian-smoke/music.wav --fps 30 && rm -rf /tmp/kadian-smoke
```

向用户汇报：已安装的 `kadian` 版本、FFmpeg 状态，以及 `skills/kadian` 的安装路径。

### 4. 做卡点视频时的核心执行协议

动工前先完整阅读 [skills/kadian/SKILL.md](skills/kadian/SKILL.md)（以及 [code-video.md](skills/kadian/references/code-video.md)、[rules.md](skills/kadian/references/rules.md)、[plan-format.md](skills/kadian/references/plan-format.md)）。标准自主闭环：

```bash
kadian brief music.wav --fps 30 --json brief.json                                         # 1. 一键听懂全曲（BPM、段落、高潮、留白、第 1 层锚点）
kadian conform music.wav --duration 20 --out soundtrack.wav                               # 2. 配乐时长不合时：按整小节无损裁切 + 自动复测网格
kadian clip clip1.mp4 --fps 30                                                            # 3. 剪现成/AI 素材前：扫有效区间、隐藏内部硬切、动作峰值帧
kadian plan soundtrack.wav --check plan.json --fps 30 --strict                            # 4. 渲染前 0.5 秒预检计划（也可用 --pace/--clips 起草、--snap 对齐）
kadian assemble shots.json --music soundtrack.wav --out out.mp4 --plan-out plan.json      # 5. 帧精确拼装素材/静图（或用 Remotion 读取 beats.json 写代码）
kadian check out.mp4 --plan plan.json --music soundtrack.wav --strict --sheets diag       # 6. 成片验收 + 视觉查看 diag/*.png；修到退出码为 0 再交片
```

三条硬规矩：
1. **禁止用名义 BPM 心算切点时间**——全部取自 `brief` / `beats` / `hits` 实测数字。
2. **禁止手写 `ffmpeg acrossfade` 裁切配乐**——改用 `kadian conform`，保证拍子网格零漂移。
3. **禁止在 `kadian check --strict` 返回非 0 时交片**——它会拦住音画整体偏移（≥ 35ms）、硬切差帧、缓入峰值提前、层次拉平、过密闪切与机械抖动。

---

## 手动试用

```bash
kadian demo demo                     # 生成一个故意埋了五个卡点错误的小例子
kadian brief demo/music.wav --fps 30
kadian check demo/video.mp4 --plan demo/plan.json --music demo/music.wav --sheets demo/diag
kadian map demo/video.mp4 --plan demo/plan.json --music demo/music.wav --out demo/map --serve
```

## 命令

| 命令 | 做什么 / 告诉你什么 |
|---|---|
| `kadian brief 配乐` | 一站式音乐简报：速度、告警、段落、高潮、间歇/高潮前留白、第 1 层锚点，可选生成候选卡点骨架（`--pace` / `--clips` / `--plan-out`） |
| `kadian conform 配乐 --out 输出` | 按整小节裁切/拼接配乐以适配目标时长（`--bars` 或 `--duration`），拍前等功率交叉淡化，接完自动复测拍子网格 |
| `kadian plan 配乐` | 在真实起音上起草卡点骨架（`--pace` / `--clips` / `--out`），或在**渲染前** 0.5 秒预检（`--check 计划 --strict`）与自动吸附（`--snap 输出`） |
| `kadian clip 视频` | 剪辑前扫描源素材：有效画面区间、隐藏内部硬切、无切分段与主要动作峰值帧 |
| `kadian assemble 分镜表 --out 输出` | 按分镜表 JSON 帧精确拼装视频/图片素材（支持动作峰值对齐拍点、帧率与分辨率统一、混音），并同步输出精确匹配的 `plan.json` |
| `kadian check 视频 --plan 计划 --music 配乐` | 成片验收：音画整体偏移、硬切差帧、缓入峰值提前、层次拉平、过密闪切、机械抖动；`--sheets 目录` 自动导出问题诊断拼图供多模态 AI 视觉自检 |
| `kadian preview 视频 --out 输出` | 画面直拷贝（`-c:v copy`）+ 混入轻微节拍/小节/高潮提示音，快速 10 秒一耳验卡点 |
| `kadian beats 配乐` | 真实速度（精确到 0.001 BPM）、每一拍和每条小节线、按 `--fps` 换算的帧号 |
| `kadian hits 配乐` | 每个起音：时间、帧号、小节.拍、网格位置、频段（`low`/`mid`/`high`，加 `--stems` 可精确标出底鼓/军鼓/镲）、强弱、层级 |
| `kadian sections 配乐` | 按小节看结构：响度、低频、高频、密度、段落、高潮进入点、间歇与高潮前留白 |
| `kadian cuts 视频` | 画面在哪一帧切换或跳变（RGB + 直方图感知）；`--table` 列出每一帧变化量 |
| `kadian frames 视频 --frame N` | 第 N 帧前后几帧的拼图（PNG），每帧标帧号，第 N 帧加框 |
| `kadian map 视频 … --out 目录` | 可选的交互式卡点地图网页（视频、音乐/分轨、计划卡点、问题列表） |
| `kadian serve 目录` | 在本机打开卡点地图；页面上的标记存进 `目录/marks.json` |
| `kadian stems 配乐 输出目录` | 用 Demucs 拆成鼓、贝斯、其他、人声（可选） |
| `kadian demo 目录` | 生成故意埋了五个错误的小示例 |

每个命令都能加 `--json 路径`（`-` 表示输出到屏幕）拿到全部测量数据，`--lang en|zh` 选语言（默认看 `KADIAN_LANG`，再看系统语言）。

### 重音分三层

- **第 1 层**：结构重拍——段落或高潮的第一下，以及明显比周围都重的几下。最大的画面动作放这里。
- **第 2 层**：重音——底鼓、军鼓、重的音符。普通切点放这里。
- **第 3 层**：轻音——镲、装饰音、轻的音符。

### 计划卡点

`check` 和 `map` 拿成片和「计划」比：计划就是这条剪辑想卡在音乐上的那些时刻。JSON 或 CSV，可以手写，最好由剪辑用的同一份数字生成：

```json
{"fps": 30, "moments": [
  {"t": 4.284, "name": "切到街景", "kind": "cut", "weight": 2},
  {"frame": 493, "name": "标题落下", "kind": "hit"}
]}
```

`kind`：`cut` 硬切，必须正好在那一帧；`hit` 画面上发生了什么，变化最大的那一帧应该就是它；`tick` 小动作，只对音乐。完整格式见 [plan-format.md](skills/kadian/references/plan-format.md)。

## 准不准

用每个事件时间都已知的合成鼓声和视频测（`pytest`，45 项测试，30 秒内跑完）：

- 起音时间离真实值 2 毫秒以内，底鼓/军鼓/镲的节奏里没有误报，军鼓与底鼓准确区分（`mid` vs `low`）；
- 97–140 BPM、第一拍从 0.01 到 1.9 秒，速度误差 0.005 BPM 以内，每一拍 2 毫秒以内，小节线落在正确的拍上；
- 速度从 96 漂到 112 BPM，能识别出「速度在变」，逐拍跟踪，误差 5 毫秒以内；
- 按整小节 `conform` 拼接后，拍子网格复测误差小于 1 毫秒；
- 硬切（含同亮度 RGB 闪色切换）找在正确的那一帧；按帧号取图取到的正好是那一帧；
- 配乐文件和视频里的声音之间的偏移，量到 1 毫秒以内，并纳入 `--strict` 强制检查。

在一条真实的 64 秒预热片上（AI 生成的配乐、60 帧、140 个计划卡点），整套检查约 4 秒。

## 局限

- 速度稳定时整首用一条直线网格；速度在变时逐拍跟踪并提示，但自由节奏、rubato 仍为近似值。
- 速度可能测成快一倍或慢一倍（输出里会提醒），用 `--bpm` 指定。
- 从混音里分的频段（`low` / `mid` / `high`）在乐器重叠时是近似的；需要精确区分底鼓/军鼓/镲/贝斯/人声时，先跑 `kadian stems` 再传 `--stems DIR`。
- kadian 负责把时间精度、音画同步、强弱层次和基础节奏质量守住；画面审美与叙事选镜可结合 `--sheets` 视觉自检、`preview` 一耳试听或 `map` 工作台复核。

## 开发

```bash
pip install -e ".[dev]"
pytest
```

## 许可证

MIT
