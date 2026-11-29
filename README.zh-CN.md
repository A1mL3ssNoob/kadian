<img src="assets/icon.svg" width="64" height="64" alt="">

# kadian · 卡点

**让剪辑卡在点上。** kadian 量出配乐里每一个重音的真实位置（精确到毫秒）、小节线和段落在哪，以及成片在哪一帧真的发生了变化，然后逐个告诉你：哪里没卡上、差多少、该挪到第几帧。

[English](README.md)

卡点是大模型做视频时最难的事之一：它听不见配乐，也看不见画面在第几帧变化，只能按一个 BPM 数字算时间，然后碰运气。kadian 把「听」和「看」都变成数字给它，再配一份 Skill 告诉它怎么用。人也用得上同一套工具：卡点地图网页可以播放、逐帧看、单独听鼓，觉得不对就打标记。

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

![卡点地图：音乐各轨、画面每一帧的变化、计划卡点和要改的地方](docs/beatmap.png)

## 安装

```bash
pip install git+https://github.com/A1mL3ssNoob/kadian.git   # 或者在仓库目录里：pip install .
```

需要 Python 3.9 以上和 [FFmpeg](https://ffmpeg.org/download.html)（`ffmpeg`、`ffprobe` 在 PATH 里）。Python 依赖只有 NumPy。卡点地图的拆轨是可选的：`pip install "kadian[stems] @ git+https://github.com/A1mL3ssNoob/kadian.git"`（会装 PyTorch 和 Demucs）。包还没发到 PyPI。

## 先试一下

```bash
kadian demo demo                     # 生成一个故意埋了五个卡点错误的小例子
kadian beats demo/music.wav --fps 30
kadian check demo/video.mp4 --plan demo/plan.json --music demo/music.wav
kadian map demo/video.mp4 --plan demo/plan.json --music demo/music.wav --out demo/map --serve
```

## 命令

| 命令 | 告诉你什么 |
|---|---|
| `kadian beats 配乐` | 真实速度（精确到 0.001 BPM）、每一拍和每条小节线、按 `--fps` 换算的帧号；速度在变、或者可能快一倍/慢一倍时会提醒 |
| `kadian hits 配乐` | 每个起音：时间、帧号、第几小节第几拍、在网格上的位置（小节线/拍/八分/十六分/不在网格上）、频段（low = 底鼓/贝斯，mid，high = 镲）、强弱、层级 |
| `kadian sections 配乐` | 按小节看结构：响度、低频、高频、密度；段落（字母相同 = 听起来像）；高潮进入点 |
| `kadian cuts 视频` | 画面在哪一帧切换或跳变；`--table` 列出一段时间里每一帧的变化量 |
| `kadian frames 视频 --frame N` | 第 N 帧前后几帧的拼图（PNG），每帧标帧号，第 N 帧加框 |
| `kadian check 视频 --plan 计划 --music 配乐` | 计划、画面、音乐三方对照：哪里没卡上、差多少、挪到哪 |
| `kadian map 视频 … --out 目录` | 卡点地图：网页上有视频、音乐各轨、计划卡点和要改的地方 |
| `kadian serve 目录` | 在本机打开卡点地图；页面上的标记存进 `目录/marks.json` |
| `kadian stems 配乐 输出目录` | 用 Demucs 拆成鼓、贝斯、其他、人声（可选） |
| `kadian demo 目录` | 上面那个例子 |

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

## 当作 Agent Skill 用

这个仓库同时是一个 [Agent Skill](https://agentskills.io) 和一个 Claude Code 插件。Skill（[skills/kadian/SKILL.md](skills/kadian/SKILL.md)）告诉模型按什么顺序做（先量音乐、在真实重音上做计划、按数字搭画面、渲染、检查、看帧、交给人看），以及哪些规矩能让剪辑「看起来」卡在点上。

- **Claude Code 插件**：`/plugin marketplace add A1mL3ssNoob/kadian`，再 `/plugin install kadian@kadian`（本地克隆的话：`/plugin marketplace add ./kadian`）。
- **其他支持 Agent Skills 的 agent**：把 `skills/kadian` 拷进它的 skills 目录（Claude Code 是 `~/.claude/skills/kadian`），再 `pip install git+https://github.com/A1mL3ssNoob/kadian.git`。

## 准不准

用每个事件时间都已知的合成鼓声和视频测（`pytest`，30 秒内跑完）：

- 起音时间离真实值 2 毫秒以内，底鼓/军鼓/镲的节奏里没有误报；
- 97–140 BPM、第一拍从 0.01 到 1.9 秒，速度误差 0.005 BPM 以内，每一拍 2 毫秒以内，小节线落在正确的拍上；
- 速度从 96 漂到 112 BPM，能识别出「速度在变」，逐拍跟踪，误差 5 毫秒以内；
- 硬切找在正确的那一帧；按帧号取图取到的正好是那一帧；
- 配乐文件和视频里的声音之间的偏移，量到 1 毫秒以内。

在一条真实的 64 秒预热片上（AI 生成的配乐、60 帧、140 个计划卡点），整套检查约 4 秒。

## 局限

- 速度稳定时整首用一条直线网格；速度在变时逐拍跟踪并提示，但自由节奏、rubato 还得靠人耳。
- 速度可能测成快一倍或慢一倍（输出里会提醒），用 `--bpm` 指定。
- 从混音里分的频段（low / mid / high）是近似的；要分清底鼓、军鼓、镲，请拆轨。
- kadian 只量时间。一个切点好不好，还是人说了算——这正是卡点地图的用处。

## 开发

```bash
pip install -e ".[dev]"
pytest
```

## 许可证

MIT
