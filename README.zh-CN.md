<div align="center">

<img src="assets/icon.svg" width="84" height="84" alt="kadian icon">

# kadian · 卡点

**让 AI 独立做出卡在点上的视频。**

面向 AI Agent 的端到端卡点 CLI 与 [Agent Skill](https://agentskills.io)：毫秒级测拍与高潮留白、按整小节无损剪配乐、素材动作峰扫描、帧精确拼装混剪，以及带诊断拼图的成片自检闭环。

[![Tests](https://github.com/A1mL3ssNoob/kadian/actions/workflows/test.yml/badge.svg)](https://github.com/A1mL3ssNoob/kadian/actions/workflows/test.yml)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white)
![License: MIT](https://img.shields.io/badge/license-MIT-34A853)
![Deps: NumPy + FFmpeg](https://img.shields.io/badge/deps-NumPy%20%2B%20FFmpeg-1A73E8)

[English](README.md) · **简体中文** · [`SKILL.md`](skills/kadian/SKILL.md) · [`llms.txt`](llms.txt)

[快速上手](#快速上手) · [给 AI 的手册](#给-ai-agent-的安装与执行手册) · [工作流](#工作流示例) · [命令一览](#命令一览) · [精度实测](#精度实测)

</div>

---

## 快速上手

> [!TIP]
> **直接让你的 AI 装就行。** 把下面这句话发给 Claude Code、Cursor、Codex、Gemini CLI 或任意编程 Agent，它会自动装好 CLI 和 Skill 并完成验证：

```text
帮我从 https://github.com/A1mL3ssNoob/kadian 安装 kadian 卡点工具和 Skill，并验证能正常运行。
```

<p align="center">
  <img src="docs/beatmap.png" alt="kadian 卡点工作台：音乐各轨、画面逐帧变化、计划卡点与检查结果" width="100%">
  <br>
  <sub>截图中的画面：Wikimedia Commons 上的 CC0 风景照（Aleks Dahlberg 拍摄的 Aoraki Sunrise 等），按 <code>kadian demo</code> 的配乐剪辑。</sub>
</p>

---

## 为什么需要 kadian

卡点是 AI 做视频最容易翻车的环节：模型听不见配乐、看不见画面在哪一帧跳变，用名义 BPM 心算一定会漂移，手写 `ffmpeg acrossfade` 拼配乐也会把整首歌的拍子拖歪。

**kadian 把整条链路做成 AI 可自主闭环的确定性工具：**

| 环节 | 命令 | 解决什么问题 |
|---|---|---|
| **1. 听全曲与抽模板** | `kadian brief --arc` / `kadian style` | 精确速度（0.001 BPM）、`tempo_shift`、小节线、`beat_cut`/`phrase_flow`、高潮留白与参考片节奏迁移 |
| **2. 剪配乐与去气口** | `kadian conform --window best` / `kadian trim-silence` | 按整小节滑窗裁切配乐并复测网格 + 智能清理口播静音并重算字幕时间戳 |
| **3. 扫素材与构图** | `kadian scan --aspect 9:16 --sheet --match` | 批量扫能量/主色/显著性焦点、去 AI 首尾抖动、高光拼图画竖屏裁切框、自动避开相似镜头连切 |
| **4. 预检与吸拍字幕** | `kadian plan --perceptual` / `kadian captions` | 渲染前 0.5 秒预检脱拍、非对称容差、避劈句与 `--lead-frames`；生成竖屏安全、吸拍的 `.ass`/`.srt` 动态字幕 |
| **5. 拼装渲染** | `kadian assemble` *(Remotion / HyperFrames)* | 帧精确混剪（`fx`、图片/片段 `motion` 运镜、零漂移 `xfade`、智能 `crop`/`focus`、内置 `builtin:*` SFX、LUFS 标准化、`--draft` 640p 与烧录字幕） |
| **6. 自检与自动修复** | `kadian check --strict --perceptual --sheets` + `kadian repair --render` | 拦住同步、差帧、缓入提前、层次拉平、漏重拍、劈句；`repair` 自动补 `flash`/拆切长镜头并重渲 |
| **7. 交付 / MCP** | `kadian export` / `kadian mcp` | 导出完整保留变速/原声 J-L Cut/`builtin:*` 音效与字幕的 OTIO/FCPXML/Premiere/EDL/剪映工程；暴露 17 个工具的零依赖 MCP Server |

人工快速验收同样省事：`kadian preview` 1 秒生成带节拍提示音的预览片（画面直拷贝）；`kadian map` + `kadian serve` 可打开交互式卡点工作台。

---

## 给 AI Agent 的安装与执行手册

> [!IMPORTANT]
> 如果你是 AI Agent，用户让你安装或使用 `kadian`（或只发了仓库名 `A1mL3ssNoob/kadian`），请严格按下面 4 步执行。

### 1. 安装 CLI 并确认 FFmpeg

```bash
python -m pip install git+https://github.com/A1mL3ssNoob/kadian.git
kadian --version
ffmpeg -version && ffprobe -version
```

- **环境要求**：Python 3.9+，`PATH` 中有 `ffmpeg` 和 `ffprobe`。Python 仅依赖 `numpy`。
- **如缺少 FFmpeg**：Windows `winget install Gyan.FFmpeg` · macOS `brew install ffmpeg` · Ubuntu/Debian `sudo apt install -y ffmpeg`。
- **可选 Demucs 拆轨** *(仅当用户明确要求分离鼓/贝斯/人声时再装)*：
  `python -m pip install "kadian[stems] @ git+https://github.com/A1mL3ssNoob/kadian.git"` *(会安装 PyTorch)*。

### 2. 安装 Agent Skill（`skills/kadian`）

把完整的 `skills/kadian/` 目录（**必须同时包含 `SKILL.md` 和 `references/`**）装到当前 Agent 对应的 skills 目录：

| Agent / IDE | 安装方式或目标路径 |
|---|---|
| **Claude Code（插件）** | `/plugin marketplace add A1mL3ssNoob/kadian` → `/plugin install kadian@kadian` |
| **Claude Code（手动）** | `~/.claude/skills/kadian` |
| **Codex CLI** | `~/.codex/skills/kadian` *(或项目内 `.agents/skills/kadian`)* |
| **Cursor** | `~/.cursor/skills/kadian` *(或项目内 `.cursor/skills/kadian`)* |
| **Gemini CLI / Antigravity / 其他 Agent Skills 宿主** | `~/.gemini/skills/kadian` 或 `.agents/skills/kadian` |

从 GitHub 一键拷贝 *(把 `<SKILLS_DIR>` 替换为上表对应路径)*：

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

### 3. 装完做冒烟验证再回复用户

```bash
kadian --version
kadian demo /tmp/kadian-smoke && kadian brief /tmp/kadian-smoke/music.wav --fps 30 && rm -rf /tmp/kadian-smoke
```

向用户汇报：已安装的 `kadian` 版本、FFmpeg 状态，以及 `skills/kadian` 的具体安装路径。

### 4. 做卡点视频时的核心执行协议

动工前先完整阅读 [`skills/kadian/SKILL.md`](skills/kadian/SKILL.md)（及 [`code-video.md`](skills/kadian/references/code-video.md)、[`rules.md`](skills/kadian/references/rules.md)、[`plan-format.md`](skills/kadian/references/plan-format.md)）。

```bash
kadian style ref.mp4 --out style.json                                                     # 可选：从爆款参考片提取节奏与闪切模板
kadian trim-silence vo_raw.wav --out vo.wav --speech vo.json --speech-out vo_tight.json  # 可选：剪除气口静音并重算字幕时间戳
kadian brief music.wav --fps 30 --arc --style style.json --json brief.json                # 1. 一键听懂全曲
kadian conform music.wav --duration 20 --window best --out soundtrack.wav                 # 2. 滑窗按整小节截取高潮段并复测网格
kadian scan footage/ --aspect 9:16 --sheet sheet.png --match soundtrack.wav --transitions --out shots.json # 3. 扫素材（蓝框构图+防连切）并匹配分镜
kadian plan soundtrack.wav --check plan.json --fps 30 --perceptual --speech vo_tight.json --strict         # 4. 渲染前预检
kadian captions vo_tight.json --music soundtrack.wav --style bold --out caps.ass          # 可选：生成竖屏安全、吸拍短句字幕
kadian assemble shots.json --music soundtrack.wav --voiceover vo.wav --auto-balance --target-lufs -14 --captions caps.ass --out out.mp4 --plan-out plan.json # 5. 拼装（支持 --draft 640p 预览）
kadian check out.mp4 --plan plan.json --music soundtrack.wav --perceptual --speech vo_tight.json --strict --sheets diag # 6. 验收（可用 repair 自动修补重渲）
kadian export --format otio --shots shots.json --music soundtrack.wav --captions caps.ass --out out.otio  # 7. 导出 NLE 工程继续精修
```

三条硬规矩：
1. **禁止用名义 BPM 心算切点时间**——全部取自 `brief` / `beats` / `hits` 实测数据（自由段落看 `mode=phrase_flow` 切分，不强切）。
2. **禁止手写 `ffmpeg acrossfade` 裁切配乐**——改用 `kadian conform`，保证拍子网格零漂移。
3. **禁止在 `kadian check --strict` 返回非 0 时交片**——优先用 `kadian repair` 修补或修复差帧、提前切帧、峰值与劈句后交片。

---

## 工作流示例

对一条故意埋了 5 个典型错误的示例片（`kadian demo demo`）执行验收：

```text
$ kadian check demo/video.mp4 --plan demo/plan.json --music demo/music.wav --lang zh
demo/video.mp4：30 帧/秒，755 帧（25.17 秒），640x360
配乐：demo/music.wav；118.399 BPM，速度稳定，第一条小节线在 0.229 秒，一拍 506.8 毫秒 = 15.20 帧
  视频里的配乐和配乐文件对得上（+0 毫秒）。

计划：12 个卡点
  画面：9 个切点里 8 个正好在计划的那一帧
  画面：3 个动作里 2 个的最大变化落在拍点上
  音乐：12 个里 10 个卡在重音上（35 毫秒内），0 个差一点（85 毫秒内），2 个没卡上
……
要改的 5 处：
    8.338s  f250   切点「bar 5 (rendered 2 frames late)」：画面在第 252 帧才切，晚了 2 帧。
   10.230s  f307   「bar 6 (timed on a nominal 120 BPM grid)」：最近重音晚 135 毫秒（第 6 小节第 1 拍），改到 10.365s（f311）。
   13.406s  f402   「break: a card slides in」：前后 0.5 秒音乐里都没有重音。
   16.446s  f493   动作「box eases in and stops on the beat」：最大变化在 f486，比拍点早 7 帧（233 毫秒）。
   22.527s  f676   结构重拍（新段落开始，第 12 小节第 1 拍），画面上什么都没发生。
```

本地 10 秒体验：

```bash
kadian demo demo
kadian brief demo/music.wav --fps 30 --arc
kadian check demo/video.mp4 --plan demo/plan.json --music demo/music.wav --perceptual --sheets demo/diag
kadian export --format otio --music demo/music.wav --plan demo/plan.json --out demo/timeline.otio
kadian map demo/video.mp4 --plan demo/plan.json --music demo/music.wav --out demo/map --serve
```

---

## 命令一览

所有命令均支持 `--json PATH`（`-` 输出到终端）与 `--lang en|zh`（默认跟随 `KADIAN_LANG` 或系统语言）。

### 核心 AI 出片闭环

| 命令 | 说明 |
|---|---|
| `kadian brief 配乐` | 一站式音乐简报：速度、`tempo_shift` 告警、段落（`beat_cut`/`phrase_flow` 与拍感置信度）、爬坡段、高潮、留白、收尾拍与候选骨架（`--arc` / `--style` / `--speech` / `--lead-frames` / `--plan-out`） |
| `kadian style 视频` | 从参考爆款视频提取四阶段切点密度、中位镜头时长与闪切比例，保存为可复用 `style.json` 模板 |
| `kadian conform 配乐 --out 输出` | 按整小节无损裁切/拼接配乐（`--bars` 或 `--duration`，`--window best` 自动滑窗取最强高潮与收尾），拍前交叉淡化并自动复测网格 |
| `kadian trim-silence 输入 --out 输出` | 智能剪除口播/旁白气口与长静音（`--thresh-db`、`--min-silence-ms`、`--keep-pad-ms`），同步重映射 `--speech` 字幕时间戳 |
| `kadian plan 配乐` | 起草节奏弧线/模板迁移骨架（`--arc` / `--style` / `--speech` / `--lead-frames` / `--clips`），或渲染前预检（`--check --perceptual --speech --strict`）与自动吸附（`--snap`） |
| `kadian clip 视频` | 剪辑前扫描单条素材：有效画面与防 AI 首尾抖动区间（`safe_active`）、内部硬切、色温/运动与主体显著性焦点（`focus`）、动作峰值帧 |
| `kadian scan 素材目录` | 批量扫描素材并输出高光拼图（`--sheet` 支持 `--aspect 9:16` 蓝框裁切预览），或按配乐与参考风格匹配生成分镜 `shots.json`（`--match MUSIC --fx --transitions`，自动避开相似镜头连切） |
| `kadian captions 字幕 --out 输出` | 从 Whisper/SRT 时间戳生成竖屏安全区（底部 `MarginV ≥ 20%`）、自动吸拍的短句动态字幕（`.ass` 支持 `bold` 高亮弹词 / `karaoke` / `minimal`，或 `.srt`） |
| `kadian assemble 分镜表 --out 输出` | 帧精确拼装视频/图片（支持 `fx`、图片/片段 `motion` 运镜、零漂移 `xfade` 转场、`crop`/`focus` 主体构图、`speed`/`speed_ramp`、零配置内置 `builtin:*` SFX、`--target-lufs`/`--auto-balance`、`keep_audio` 与 J/L-Cut、`--draft` 640p、烧录 `--captions`）并同步写出 `plan.json` |
| `kadian check 视频 --plan 计划 --music 配乐` | 验收音画偏移、硬切帧精度、缓入提前、层次拉平、过密闪切、机械抖动与劈句（`--speech`）；支持非对称人耳容差 `--perceptual` 与 `--sheets DIR` 诊断拼图 |
| `kadian repair 目标 --out 输出` | 根据 `check --json` 报告或音乐实测自动修补 `shots.json`/`plan.json`（弱高潮自动补 `fx="flash"`、长镜头漏重拍自动拆切），加 `--render MP4 --draft` 可一键快速重渲复检 |
| `kadian export --format 格式 --out 输出` | 导出保留变速曲线、片段原声 J/L Cut、实体化 `builtin:*` SFX 与 `--captions` 字幕轨的工程（`otio`、`fcpxml`、`premiere`、`edl`、`jianying`） |
| `kadian mcp` | 以零依赖 stdio JSON-RPC 2.0 MCP Server 模式运行，直接向 Claude Desktop / Cursor 等客户端暴露 17 个工具 |

### MCP 客户端接入

在 Claude Desktop、Cursor 或任意支持 MCP 的智能体中配置：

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

### 细粒度测量

| 命令 | 说明 |
|---|---|
| `kadian beats 配乐` | 真实速度（0.001 BPM）、每一拍与小节线、变速检测、按 `--fps` 换算帧号 |
| `kadian hits 配乐` | 每个起音：时间、帧号、小节.拍、网格位置、频段（`low`/`mid`/`high`，加 `--stems` 精确标出乐器角色）、强度与层级 |
| `kadian sections 配乐` | 按小节展示响度、低频、高频、密度、段落模式（`beat_cut`/`phrase_flow`）、爬坡、高潮、留白与收尾拍 |
| `kadian cuts 视频` | 逐帧画面硬切与跳变（RGB + 直方图感知）；`--table` 输出逐帧变化表 |
| `kadian frames 视频 --frame N` | 导出第 `N` 帧前后拼图（PNG），标帧号并框出第 `N` 帧 |

### 预览与辅助工具

| 命令 | 说明 |
|---|---|
| `kadian preview 视频 --out 输出` | 画面直拷贝（`-c:v copy`）+ 混入轻微节拍/小节/高潮提示音，快速 10 秒一耳验卡点 |
| `kadian map 视频 … --out 目录` | 生成交互式卡点工作台（深浅主题、小节·拍读数、实时节拍器、±1.5s 循环、单轨独奏、问题筛选与打标） |
| `kadian serve 目录` | 本地打开卡点工作台，页面标记实时存入 `目录/marks.json` |
| `kadian stems 配乐 输出目录` | 用 Demucs 拆出鼓、贝斯、其他、人声 *(可选 `[stems]` 扩展)* |
| `kadian demo 目录` | 生成故意埋了五个错误的小示例工程 |

---

## 核心概念

### 重音三层级

| 层级 | 音乐角色 | 推荐画面动作 |
|---|---|---|
| **第 1 层** | 新段落起点、高潮 Drop、全曲最重结构拍 | 最大画面事件（切大景、标题落地、高潮揭示） |
| **第 2 层** | 强底鼓、军鼓、重音符 | 常规硬切与主要动作 |
| **第 3 层** | 踩镲、装饰音、轻拍 | 仅用于快速闪切或微小点缀（`tick`） |

### 计划文件格式

`plan.json`（或 CSV）记录剪辑打算卡在音乐上的时刻，建议由代码常量或 `kadian assemble --plan-out` 自动生成。完整说明见 [`plan-format.md`](skills/kadian/references/plan-format.md)。

```json
{
  "fps": 30,
  "lead_ms": 33.33,
  "moments": [
    {"t": 4.284, "name": "切到街景", "kind": "cut", "weight": 2},
    {"frame": 493, "name": "标题落下", "kind": "hit"}
  ]
}
```

- `kind`：`cut`（硬切，必须正好落在该帧）、`hit`（可见动作，变化峰值落在该帧）、`tick`（微小点缀，仅对音乐）。
- `weight`：`1` 普通，`2`–`3` 重头戏（应落在第 1 层结构重拍上）。
- `lead_ms`：可选顶层提前切帧量（毫秒），`check` / `plan` 会按心理声学优先原则在 `t + lead_ms` 处对照真实起音。

---

## 精度实测

基于已知事件时间的合成鼓声、音频特效、字幕流与合成视频（`pytest`，67 项测试全部通过）：

| 测量项 | 实测精度 |
|---|---|
| 起音定位 | 误差 **≤ 2 ms**，底鼓/军鼓/镲节奏零误报 |
| 鼓组频段区分 | 底鼓（`low`）、军鼓（`mid`）、单独踩镲（`high`）；加 `--stems` 精确区分乐器 |
| 恒定速度与小节线（97–140 BPM） | 速度误差 **≤ 0.005 BPM**，每拍 **≤ 2 ms**，小节线精准 |
| 变速追踪（96 → 118 BPM） | 自动标出变速（`tempo_shift`），逐拍追踪误差 **≤ 5 ms** |
| 整小节 `conform` 拼接与滑窗高潮选取 | 拼接后拍子网格复测误差 **< 1 ms**；`--window best` 自动锁定高潮+收尾段 |
| 硬切、FX、图片运镜与 `xfade` 转场 | 精确到 **0 帧** 误差；`flash`/`punch`/`whip`、图片 `zoom_in` 与跨镜头 `xfade` 全程不漂移 |
| Built-in SFX、BS.1770 响度与气口裁剪 | 内置/外置 SFX 峰值落点 **≤ 20 ms**；LUFS 标准化误差 **≤ ±0.5 LU**；静音裁剪自动重映射词级时间戳 |
| 竖屏字幕、节奏迁移与 NLE 工程导出 | 底部安全边距 **≥ 20%** 且吸拍对齐；支持爆款模板迁移；OTIO/FCPXML/Premiere/EDL/剪映完整保留变速/音效/字幕 |
| 视频内音画偏移 | 测量误差 **≤ 1 ms**；偏移 ≥ 35 ms 触发 `check --strict` 报错 |

在一条真实的 64 秒 60 fps 预热片（140 个计划卡点）上，整套检查约 4 秒。

## 局限

- **自由节奏 / Rubato / 纯氛围段落**：恒速曲用直线网格，变速曲自动检测 `tempo_shift` 并逐拍追踪；无鼓点或低节拍置信度段落会自动标为 `phrase_flow`，建议按乐句长镜头剪辑而非硬卡拍。
- **倍速 / 半速歧义**：可能测成快一倍或慢一倍（输出里会提示），用 `--bpm` 指定即可。
- **多乐器重叠**：混音级频段（`low` / `mid` / `high`）为近似值；需精确区分鼓/贝斯/人声请先 `kadian stems` 再传 `--stems DIR`。
- **审美判断**：kadian 守住时间精度、音画同步、强弱层次、防劈句与基础节奏质量；具体选镜审美可结合 `--sheets`、`preview` 或 `map` 复核，或用 `kadian export` 导入达芬奇/Premiere/剪映精修。

---

## 开发

```bash
pip install -e ".[dev]"
pytest
```

## 许可证

[MIT](LICENSE)
