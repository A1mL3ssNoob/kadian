"""kadian command line. Every command prints a short readable report; --json writes everything
it measured, for programs and agents."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, i18n
from .i18n import tr


def _out(obj, path):
    text = json.dumps(obj, ensure_ascii=False, indent=1)
    if path == "-":
        print(text)
    else:
        Path(path).write_text(text, encoding="utf-8")
        print(tr(f"wrote {path}", f"已写入 {path}"))


def _fmt_t(t: float) -> str:
    return f"{t:.3f}"


def _bar(v: float, scale: float = 30) -> str:
    return "#" * max(0, min(40, int(round(v * scale))))


# ---------------------------------------------------------------- beats

def cmd_beats(a):
    from . import music

    m = music.analyze_file(a.audio, bpm=a.bpm, meter=a.meter, bar_line=a.bar_line, offset=a.offset)
    g = m.grid
    print(tr(f"{a.audio}: {m.duration:.2f} s", f"{a.audio}：{m.duration:.2f} 秒"))
    if g is None:
        print(tr("No beat found: too few clear attacks.", "没有找到拍子：清楚的起音太少。"))
        return 1
    if g.steady:
        print(tr(f"tempo: {g.bpm:.3f} BPM, steady - attacks sit within {g.resid_ms:.2f} ms of one straight grid ({g.on_grid * 100:.0f}% of the strong ones are on it)",
                 f"速度：{g.bpm:.3f} BPM，稳定——起音离一条直线网格平均 {g.resid_ms:.2f} 毫秒（强起音里 {g.on_grid * 100:.0f}% 在网格上）"))
    else:
        print(tr(f"tempo: about {g.bpm:.2f} BPM and it MOVES; beats were tracked one by one (no single grid fits)",
                 f"速度：约 {g.bpm:.2f} BPM，而且在变；拍子是一拍一拍跟出来的（没有一条网格能对上）"))
    print(tr(f"one beat = {g.beat * 1000:.3f} ms; one bar ({g.meter} beats) = {g.beat * g.meter * 1000:.2f} ms",
             f"一拍 = {g.beat * 1000:.3f} 毫秒；一小节（{g.meter} 拍）= {g.beat * g.meter * 1000:.2f} 毫秒"))
    bl = g.bar_lines
    print(tr(f"first beat at {g.first_beat:.3f} s; first bar line at {bl[0]:.3f} s (bar 1); bar-line confidence {g.downbeat_confidence:.2f}"
             + (" - low: check by ear, or pass --bar-line" if g.downbeat_confidence < 0.2 else ""),
             f"第一拍在 {g.first_beat:.3f} 秒；第一条小节线在 {bl[0]:.3f} 秒（第 1 小节）；小节线把握 {g.downbeat_confidence:.2f}"
             + ("——偏低：请人耳确认，或用 --bar-line 指定" if g.downbeat_confidence < 0.2 else "")))
    if g.half_hint:
        print(tr(f"note: every other beat holds only light hits; the beat may really be {g.half_hint:.3f} BPM. If so: --bpm {g.half_hint:.1f}",
                 f"注意：每隔一拍只有很轻的音，真正的拍子可能是 {g.half_hint:.3f} BPM。如果是：--bpm {g.half_hint:.1f}"))
    if g.candidates:
        print(tr("other tempi that also fit: ", "其他也说得通的速度：") + ", ".join(f"{b:.1f}" for b, _ in g.candidates[:4]))
    if a.bpm and abs(g.bpm - a.bpm) > 0.005:
        print(tr(f"asked {a.bpm:g} BPM, measured {g.bpm:.3f}: after one minute the asked grid is {abs(g.bpm - a.bpm) / a.bpm * 60 * 1000:.0f} ms off.",
                 f"给的是 {a.bpm:g} BPM，实测 {g.bpm:.3f}：按给的速度算，一分钟后会差 {abs(g.bpm - a.bpm) / a.bpm * 60 * 1000:.0f} 毫秒。"))
    vals = [d for d in g.drift_ms if d is not None]
    if vals:
        print(tr("grid offset per 8 s window (ms): ", "每 8 秒窗口的网格偏移（毫秒）：") + " ".join("--" if d is None else f"{d:+.1f}" for d in g.drift_ms))
    if a.fps:
        print(tr(f"at {a.fps:g} fps: one beat = {g.beat * a.fps:.3f} frames, one bar = {g.beat * g.meter * a.fps:.2f} frames. Frame = round(seconds x {a.fps:g}).",
                 f"按 {a.fps:g} 帧/秒：一拍 = {g.beat * a.fps:.3f} 帧，一小节 = {g.beat * g.meter * a.fps:.2f} 帧。帧号 = round(秒 × {a.fps:g})。"))
    n = len(bl) if a.bars == "all" else int(a.bars)
    print()
    head = tr("bar   bar line", "小节  小节线")
    beats_h = "  ".join(tr(f"beat {k}", f"第{k}拍") for k in range(2, g.meter + 1))
    print(f"{head:<20} {beats_h}")
    for i, t in enumerate(bl[:n]):
        row = [g.time_of(i + 1, k) for k in range(2, g.meter + 1)]
        fr = f" f{round(t * a.fps)}" if a.fps else ""
        rest = "  ".join(f"{v:7.3f}" + (f" f{round(v * a.fps)}" if a.fps else "") for v in row)
        print(f"{i + 1:>3}  {t:8.3f}{fr:<7}  {rest}")
    if n < len(bl):
        print(tr(f"... {len(bl) - n} more bars (--bars all, or --json for every beat)", f"……还有 {len(bl) - n} 小节（--bars all 全部列出，或 --json 拿到每一拍）"))
    if a.json:
        d = g.to_dict(fps=a.fps)
        d["file"] = a.audio
        d["duration"] = round(m.duration, 4)
        _out(d, a.json)
    return 0


# ---------------------------------------------------------------- hits

def cmd_hits(a):
    from . import music

    m = music.analyze_file(a.audio, bpm=a.bpm, meter=a.meter, bar_line=a.bar_line, offset=a.offset, stems=a.stems)
    t1 = a.to if a.to is not None else m.duration
    rows = [x for x in m.accents if a.start <= x["t"] <= t1 and x["tier"] <= a.tier]
    if m.grid:
        print(tr(f"{a.audio}: {m.grid.bpm:.3f} BPM; attacks from {a.start:g} to {t1:.2f} s, tier {a.tier} and up",
                 f"{a.audio}：{m.grid.bpm:.3f} BPM；{a.start:g} 到 {t1:.2f} 秒之间、第 {a.tier} 层及以上的起音"))
    print(tr("tier 1 = structural (section start, drop, the strongest hits) / 2 = strong / 3 = light. band: low = kick/bass, mid = snare/chords, high = hats/cymbals/bright snares.",
             "第 1 层 = 结构重拍（段落开始、高潮、最重的几下）/ 2 = 重音 / 3 = 轻音。频段：low = 底鼓/贝斯，mid = 军鼓/和弦，high = 镲/明亮的军鼓。"))
    fps = a.fps
    has_role = any("role" in x for x in rows)
    hdr = tr("    time   ", "    时间   ") + ("frame  " if fps else "") + tr("bar.beat  grid  band  ", "小节.拍   网格  频段  ") + (tr("role   ", "乐器   ") if has_role else "") + tr("tier  strength   dB", "层   强度       dB")
    print(hdr)
    for x in rows:
        pos = f'{x.get("bar", "")}.{x.get("beat", 1):.2f}'.rstrip("0").rstrip(".") if "bar" in x else ""
        fr = f"f{round(x['t'] * fps):<5d} " if fps else ""
        rl = f"{x.get('role', ''):<6} " if has_role else ""
        print(f"  {x['t']:8.3f}  {fr}{pos:<9} {x.get('grid', ''):<5} {x['band']:<5} {rl}{x['tier']:<5} {x['strength']:4.2f} {_bar(x['strength'], 12):<12} {x['db']:6.1f}"
              + (f"  {x['why']}" if x.get("why") else ""))
    print(tr(f"{len(rows)} attacks", f"{len(rows)} 个起音"))
    if a.json:
        _out({"file": a.audio, "from": a.start, "to": t1, "fps": fps, "attacks": [dict(x, frame=round(x["t"] * fps)) if fps else x for x in rows]}, a.json)
    return 0


# ---------------------------------------------------------------- brief / plan / conform

def cmd_brief(a):
    from . import music

    m = music.analyze_file(a.audio, bpm=a.bpm, meter=a.meter, bar_line=a.bar_line, offset=a.offset, stems=a.stems)
    b = music.build_brief(m, fps=a.fps, pace=a.pace, clips=a.clips)
    print(music.format_brief(b))
    if a.plan_out:
        from . import plan as plan_mod

        skel = b.get("suggested_plan") or plan_mod.suggest_plan(m, fps=a.fps, pace=a.pace or "medium", clips=a.clips)
        _out(skel, a.plan_out)
    if a.json:
        _out(b, a.json)
    return 0


def cmd_plan(a):
    from . import music, plan as plan_mod

    m = music.analyze_file(a.audio, bpm=a.bpm, meter=a.meter, bar_line=a.bar_line, offset=a.offset, stems=a.stems)
    if a.check:
        moments = plan_mod.load(a.check, fps=a.fps)
        report = plan_mod.check_plan(moments, m, fps=a.fps)
        print(plan_mod.format_plan_check(report))
        if a.snap:
            snapped, changes = plan_mod.snap_plan(moments, m, fps=a.fps)
            _out(snapped, a.snap)
            print(tr(f"snapped {len(changes)} moments to measured hits.", f"已将 {len(changes)} 个卡点对齐到真实起音。"))
            if a.json:
                report["snapped_changes"] = changes
        if a.json:
            _out(report, a.json)
        if a.strict and report["summary"]["problems"]:
            return 1
        return 0

    skel = plan_mod.suggest_plan(m, fps=a.fps, pace=a.pace, clips=a.clips, t0=a.start, t1=a.to)
    ms = skel["moments"]
    print(tr(f"{a.audio}: drafted {len(ms)} moments on real hits", f"{a.audio}：已在真实起音上生成 {len(ms)} 个候选卡点"))
    for x in ms:
        fr = f" f{x['frame']:<5d}" if "frame" in x else ""
        print(f"  {x['t']:7.3f}s{fr}  w={x['weight']}  t{x['tier']}  {x['name']}")
    out_path = a.out or a.json
    if out_path:
        _out(skel, out_path)
    return 0


def cmd_conform(a):
    from . import audioedit

    res = audioedit.conform(
        a.audio, a.out, bars=a.bars, duration=a.duration, fade_ms=a.fade_ms,
        tail_s=a.tail, fade_out_ms=a.fade_out_ms, allow_loop=a.allow_loop,
        bpm=a.bpm, meter=a.meter, bar_line=a.bar_line,
    )
    print(audioedit.format_conform(res))
    if a.json:
        _out(res, a.json)
    return 0


# ---------------------------------------------------------------- sections

def cmd_sections(a):
    from . import music

    m = music.analyze_file(a.audio, bpm=a.bpm, meter=a.meter, bar_line=a.bar_line, offset=a.offset)
    if m.grid is None or not m.bars:
        print(tr("No beat grid, so no bars to describe.", "没有拍子网格，也就分不出小节。"))
        return 1
    g = m.grid
    print(tr(f"{a.audio}: {m.duration:.1f} s, {g.bpm:.3f} BPM, {len(m.bars)} bars of {g.beat * g.meter:.3f} s from {m.bars[0]['t']:.3f} s",
             f"{a.audio}：{m.duration:.1f} 秒，{g.bpm:.3f} BPM，{len(m.bars)} 小节，每小节 {g.beat * g.meter:.3f} 秒，从 {m.bars[0]['t']:.3f} 秒开始"))
    lev = [b["level"] for b in m.bars]
    top = max(lev)
    ruler = "".join(str((i + 1) // 4 % 10) if (i + 1) % 4 == 0 else "'" for i in range(len(m.bars)))
    print(tr("  one character per bar; a digit every 4 bars", "  每个字符一小节；每 4 小节一个数字"))
    print(f"  {tr('bar', '小节'):<7}{ruler}")
    print(f"  {tr('level', '响度'):<7}{music.spark(lev, top - 30, top)}")
    print(f"  {tr('bass', '低频'):<7}{music.spark([b['bass'] for b in m.bars], top - 36, top)}")
    print(f"  {tr('highs', '高频'):<7}{music.spark([b['highs'] for b in m.bars], top - 42, top - 6)}")
    print(f"  {tr('hits', '起音'):<7}{music.spark([b['hits'] for b in m.bars], 0, max(1, max(b['hits'] for b in m.bars)))}")
    print()
    print(tr("sections (same letter = sounds alike):", "段落（字母相同 = 听起来像）："))
    en = {"peak": tr("peak", "最强"), "high": tr("high", "强"), "mid": tr("mid", "中"), "low": tr("low", "弱"), "silent": tr("silent", "静音")}
    for s in m.sections:
        print(tr(f"  {s['label']}  bars {s['from_bar']:>3}-{s['from_bar'] + s['bars'] - 1:<3} {s['t']:8.3f}-{s['end']:.3f} s  {en[s['energy']]:<6} level {s['level']:6.1f} dB  bass {s['bass']:6.1f}  highs {s['highs']:6.1f}  {s['hits_per_bar']:.0f} hits/bar",
                 f"  {s['label']}  第 {s['from_bar']:>3}-{s['from_bar'] + s['bars'] - 1:<3} 小节 {s['t']:8.3f}-{s['end']:.3f} 秒  {en[s['energy']]:<4} 响度 {s['level']:6.1f} dB  低频 {s['bass']:6.1f}  高频 {s['highs']:6.1f}  每小节 {s['hits_per_bar']:.0f} 个起音"))
    if m.drops:
        print(tr("drops (level and bass jump up on a bar line and stay): ", "高潮进入点（小节线上响度和低频跳起来并保持）：")
              + ", ".join(tr(f"bar {d['bar']} at {d['t']:.3f} s (+{d['rise_db']:.0f} dB)", f"第 {d['bar']} 小节 {d['t']:.3f} 秒（+{d['rise_db']:.0f} dB）") for d in m.drops))
    if m.breaks:
        print(tr("breaks / cutouts: ", "间歇 / 高潮前留白：")
              + ", ".join(tr(f"bar {x['from_bar']} {x['t']:.3f}-{x['end']:.3f} s (-{x['drop_db']:.0f} dB" + (", before drop" if x.get("before_drop") else "") + ")",
                             f"第 {x['from_bar']} 小节 {x['t']:.3f}-{x['end']:.3f} 秒（-{x['drop_db']:.0f} dB" + ("，高潮前" if x.get("before_drop") else "") + "）") for x in m.breaks))
    t1 = [x for x in m.accents if x["tier"] == 1]
    if t1:
        print(tr("structural hits (tier 1): ", "结构重拍（第 1 层）：") + ", ".join(f"{x['t']:.3f}" for x in t1))
    if a.json:
        _out({"file": a.audio, "bpm": g.bpm, "bars": m.bars, "sections": m.sections, "drops": m.drops, "breaks": m.breaks, "tier1": t1}, a.json)
    return 0


# ---------------------------------------------------------------- cuts

def cmd_cuts(a):
    from . import visual

    pic = visual.analyze(a.video, fps=a.fps)
    t1 = a.to if a.to is not None else pic.duration
    print(tr(f"{a.video}: {pic.fps:g} fps, {pic.n} frames ({pic.duration:.2f} s). Frame i is on screen at i / {pic.fps:g} s.",
             f"{a.video}：{pic.fps:g} 帧/秒，{pic.n} 帧（{pic.duration:.2f} 秒）。第 i 帧在 i / {pic.fps:g} 秒出现。"))
    if a.table:
        print(tr("  frame     time  change", "  帧        时间  变化"))
        for r in visual.table(pic, a.start, t1):
            print(f"  {r['frame']:>5}  {r['t']:7.3f}  {r['change']:6.1f}  {_bar(r['change'], 0.5)}")
        if a.json:
            _out({"file": a.video, "fps": pic.fps, "frames": visual.table(pic, a.start, t1)}, a.json)
        return 0
    ev = [e for e in pic.events if a.start <= e["t"] <= t1 and e["strength"] >= a.min_strength]
    print(tr(f"picture events (strength >= {a.min_strength:g}; 1.0 is about a full cut): cut = the whole picture jumps in one frame, change = something else stands out",
             f"画面事件（强度 >= {a.min_strength:g}；1.0 大约是整屏硬切）：cut = 整个画面一帧之内跳变，change = 其他突出的变化"))
    for e in ev:
        print(f"  f{e['frame']:<6d} {e['t']:8.3f}s  {e['kind']:<6} {e['strength']:4.2f} {_bar(e['strength'], 20)}")
    print(tr(f"{len(ev)} events, {sum(1 for e in ev if e['kind'] == 'cut')} of them cuts", f"{len(ev)} 个事件，其中 {sum(1 for e in ev if e['kind'] == 'cut')} 个硬切"))
    if a.json:
        _out({"file": a.video, "fps": pic.fps, "frames": pic.n, "events": ev}, a.json)
    return 0


# ---------------------------------------------------------------- frames

def cmd_frames(a):
    from . import media, sheet

    info = media.probe(a.video)
    fps = a.fps or (info["video"] or {}).get("fps")
    if not fps:
        print(tr("Could not read the frame rate; pass --fps.", "读不出帧率，请用 --fps 指定。"))
        return 1
    centre = a.frame if a.frame is not None else int(round(a.at * fps))
    half = a.count // 2
    frames = [f for f in range(centre - half, centre - half + a.count) if f >= 0]
    imgs = media.grab_frames(a.video, frames, fps, width=a.width)
    img = sheet.make_sheet(imgs, [f"f{f}" for f in frames], marked=frames.index(centre) if centre in frames else None, cols=a.cols)
    out = a.out or f"frames_{centre}.png"
    sheet.write_png(out, img)
    print(tr(f"wrote {out}: frames {frames[0]}-{frames[-1]} ({frames[0] / fps:.3f}-{frames[-1] / fps:.3f} s), frame {centre} outlined",
             f"已写入 {out}：第 {frames[0]}-{frames[-1]} 帧（{frames[0] / fps:.3f}-{frames[-1] / fps:.3f} 秒），第 {centre} 帧加了框"))
    return 0


# ---------------------------------------------------------------- clip / assemble / preview

def cmd_clip(a):
    from . import visual

    info = visual.inspect_clip(a.video, fps=a.fps, top_peaks=a.peaks)
    act = info["active"]
    print(tr(
        f"{a.video}: {info['fps']:g} fps, {info['frames']} frames ({info['duration']:.2f}s), {info['width']}x{info['height']}"
        + (" [VFR]" if info["variable_rate"] else ""),
        f"{a.video}：{info['fps']:g} 帧/秒，{info['frames']} 帧（{info['duration']:.2f} 秒），{info['width']}x{info['height']}"
        + (" [可变帧率]" if info["variable_rate"] else ""),
    ))
    print(tr(
        f"  active range: {act['start_t']:.3f}-{act['end_t']:.3f}s (f{act['start_frame']}-f{act['end_frame']})",
        f"  有效画面区间：{act['start_t']:.3f}-{act['end_t']:.3f} 秒（f{act['start_frame']}-f{act['end_frame']}）",
    ))
    if info["internal_cuts"]:
        print(tr("  internal hard cuts (avoid crossing unless intended): ", "  素材内部自带硬切（避免无意跨过）：")
              + ", ".join(f"f{c['frame']} ({c['t']:.3f}s)" for c in info["internal_cuts"]))
    else:
        print(tr("  internal hard cuts: none (single continuous shot)", "  素材内部硬切：无（单镜头连续画面）"))
    if info["action_peaks"]:
        print(tr("  top action/motion peaks (candidates for align_source_t):", "  主要动作峰值（可用作 align_source_t 对齐拍点）："))
        for p in info["action_peaks"]:
            print(f"    f{p['frame']:<5d} {p['t']:7.3f}s  strength {p['strength']:.2f} {_bar(p['strength'], 16)}")
    if a.json:
        _out(info, a.json)
    return 0


def cmd_assemble(a):
    from . import assemble

    res = assemble.assemble(
        a.shots, a.out, music=a.music, music_offset=a.music_offset, fps=a.fps,
        width=a.width, height=a.height, fit=a.fit, plan_out=a.plan_out,
    )
    print(assemble.format_assemble(res))
    if a.json:
        _out(res, a.json)
    return 0


def cmd_preview(a):
    from . import audioedit

    res = audioedit.make_preview(
        a.video, a.out, music=a.music, music_offset=a.music_offset,
        click_gain=a.click_gain, bpm=a.bpm, meter=a.meter, bar_line=a.bar_line,
    )
    bpm_s = f"{res['bpm']:.3f} BPM, " if res["bpm"] else ""
    print(tr(
        f"wrote click-track preview {res['out']} ({bpm_s}{res['clicks']} beat clicks, {res['drops']} drop accents).",
        f"已写入带节拍提示音的预览片 {res['out']}（{bpm_s}{res['clicks']} 下拍点提示，{res['drops']} 个高潮重音提示）。",
    ))
    if a.json:
        _out(res, a.json)
    return 0


# ---------------------------------------------------------------- check / map / serve

def cmd_check(a):
    from . import check

    r, _, _ = check.run(a.video, a.plan, music=a.music, music_offset=a.music_offset, fps=a.fps, bpm=a.bpm,
                        meter=a.meter, bar_line=a.bar_line, plan_fps=a.plan_fps, stems=a.stems)
    print(check.format_report(r))
    probs = check.problems(r)
    sheets = []
    if a.sheets and probs:
        from . import sheet

        sheets = sheet.make_diagnostic_sheets(a.video, r, probs, a.sheets)
        if sheets:
            print()
            print(tr(f"diagnostic frame strips written to {a.sheets} ({len(sheets)} images; gold = beat frame, red = actual peak):",
                     f"问题诊断拼图已写到 {a.sheets}（{len(sheets)} 张；金框 = 目标拍帧，红框 = 实际变化峰值帧）："))
            for s in sheets:
                print(f"  {s['path']}  ({s['what']}, f{s['frame']})")
    if a.json:
        fps = r["video"]["fps"]
        r["problems"] = [
            {"t": p["t"], "frame": p["frame"], "what": p["what"], "text": check.describe(p, fps), "fix": check.fix_hint(p, fps)}
            for p in probs
        ]
        if sheets:
            r["sheets"] = sheets
        print()
        _out(r, a.json)
    if a.strict and r["summary"]["problems"]:
        return 1
    return 0


def cmd_map(a):
    from . import mapdata

    res = mapdata.build(a.video, a.out, music=a.music, plan=a.plan, music_offset=a.music_offset, stems=a.stems, separate=a.separate,
                        title=a.title or Path(a.video).stem, fps=a.fps, bpm=a.bpm, meter=a.meter, bar_line=a.bar_line)
    print(tr(f"beat map written to {res['dir']} ({res['problems']} things to fix). Open it with: kadian serve {res['dir']}",
             f"卡点地图已写到 {res['dir']}（要改的 {res['problems']} 处）。打开：kadian serve {res['dir']}"))
    if a.serve:
        from .serve import serve

        serve(a.out, a.port, open_browser=True)
    return 0


def cmd_serve(a):
    from .serve import serve

    serve(a.folder, a.port, open_browser=a.open)
    return 0


def cmd_stems(a):
    from . import stems

    for p in stems.separate(a.audio, a.out):
        print(p)
    return 0


def cmd_demo(a):
    from . import synth

    synth.make_demo(a.folder, fps=a.fps)
    d = a.folder
    print(tr(f"""demo written to {d}: music.wav (118.4 BPM, first beat at 0.23 s), video.mp4 ({a.fps} fps, the music muxed in), plan.json.
The edit has five planted mistakes. Find them:
  kadian beats {d}/music.wav --fps {a.fps}
  kadian check {d}/video.mp4 --plan {d}/plan.json --music {d}/music.wav
  kadian map {d}/video.mp4 --plan {d}/plan.json --music {d}/music.wav --out {d}/map --serve""",
             f"""示例已写到 {d}：music.wav（118.4 BPM，第一拍在 0.23 秒）、video.mp4（{a.fps} 帧/秒，已混入配乐）、plan.json。
这条剪辑里故意埋了五个错误，试试找出来：
  kadian beats {d}/music.wav --fps {a.fps}
  kadian check {d}/video.mp4 --plan {d}/plan.json --music {d}/music.wav
  kadian map {d}/video.mp4 --plan {d}/plan.json --music {d}/music.wav --out {d}/map --serve"""))
    return 0


# ---------------------------------------------------------------- parser

def _music_args(p):
    p.add_argument("--bpm", type=float, help=tr("tempo hint: search near this BPM (use it when the beat comes out twice or half as fast)", "速度提示：在这个 BPM 附近找（测出来快一倍或慢一倍时用）"))
    p.add_argument("--meter", type=int, default=4, help=tr("beats per bar (default 4)", "每小节几拍（默认 4）"))
    p.add_argument("--bar-line", type=float, help=tr("time of any bar line, in seconds, if the guess is wrong", "任意一条小节线的时间（秒），自动判断错了时用"))


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="kadian", description=tr(
        "Measure the beats in music and the frame-by-frame change in video, so edits land on the beat.",
        "量出配乐的拍子和视频每一帧的变化，让剪辑卡在点上。"))
    ap.add_argument("--version", action="version", version=f"kadian {__version__}")
    ap.add_argument("--lang", choices=("en", "zh"), help=tr("output language (default: KADIAN_LANG or the system locale)", "输出语言（默认看 KADIAN_LANG 或系统语言）"))
    sub = ap.add_subparsers(dest="cmd", metavar="COMMAND")

    p = sub.add_parser("beats", help=tr("tempo, beat grid and bar lines of a track", "配乐的速度、拍子网格和小节线"))
    p.add_argument("audio", help=tr("music file (or a video: its sound is used)", "配乐文件（也可以是视频，用它的声音）"))
    _music_args(p)
    p.add_argument("--fps", type=float, help=tr("also give frame numbers at this frame rate", "同时给出按这个帧率的帧号"))
    p.add_argument("--bars", default="16", help=tr("how many bars to list (a number or 'all')", "列出多少小节（数字或 all）"))
    p.add_argument("--offset", type=float, default=0.0, help=tr("the music starts this many seconds into the video", "配乐从视频的第几秒开始"))
    p.add_argument("--json", metavar="PATH", help=tr("write every beat to a JSON file ('-' for stdout)", "把每一拍写进 JSON（'-' 表示输出到屏幕）"))
    p.set_defaults(fn=cmd_beats)

    p = sub.add_parser("brief", help=tr("compact musical brief (tempo, form, drops, breaks, anchors + optional cue skeleton)", "一站式音乐简报（速度、段落、高潮、留白、结构重拍 + 可选卡点骨架）"))
    p.add_argument("audio")
    p.add_argument("--fps", type=float)
    p.add_argument("--pace", choices=("slow", "medium", "fast"), help=tr("also propose a cue skeleton at this pace", "同时按这个节奏档位生成候选卡点骨架"))
    p.add_argument("--clips", type=int, help=tr("propose a cue skeleton for this many shots", "按指定镜头数量生成候选卡点骨架"))
    p.add_argument("--plan-out", metavar="PATH", help=tr("write the suggested plan skeleton to PATH (JSON)", "把候选卡点骨架写成 plan JSON"))
    p.add_argument("--offset", type=float, default=0.0)
    p.add_argument("--stems", help=tr("folder with drums.wav, bass.wav, etc. for exact kick/snare/hat roles", "拆轨目录（含 drums.wav 等），用于精确标出底鼓/军鼓/镲"))
    _music_args(p)
    p.add_argument("--json", metavar="PATH")
    p.set_defaults(fn=cmd_brief)

    p = sub.add_parser("plan", help=tr("draft a cue plan from real hits, or check/snap a plan BEFORE rendering", "在真实起音上起草卡点计划，或在渲染前快速预检/自动吸附计划"))
    p.add_argument("audio")
    p.add_argument("--check", metavar="PLAN", help=tr("pre-render check an existing plan (JSON/CSV) against the music", "渲染前预检已有计划文件（JSON/CSV）"))
    p.add_argument("--snap", metavar="OUT", help=tr("with --check: write a repaired plan snapped onto real hits", "配合 --check：把偏离的卡点自动吸附到真实起音并写出"))
    p.add_argument("--strict", action="store_true", help=tr("with --check: exit 1 if problems are found", "配合 --check：发现问题时以状态 1 退出"))
    p.add_argument("--pace", choices=("slow", "medium", "fast"), default="medium")
    p.add_argument("--clips", type=int, help=tr("target number of cuts/moments when drafting", "起草计划时的目标镜头/卡点数"))
    p.add_argument("--from", dest="start", type=float, default=0.0)
    p.add_argument("--to", type=float)
    p.add_argument("--fps", type=float)
    p.add_argument("--offset", type=float, default=0.0)
    p.add_argument("--stems", help=tr("stem folder for exact instrument roles", "拆轨目录"))
    p.add_argument("--out", metavar="PATH", help=tr("write drafted plan JSON to PATH", "写出生成的计划 JSON"))
    _music_args(p)
    p.add_argument("--json", metavar="PATH")
    p.set_defaults(fn=cmd_plan)

    p = sub.add_parser("conform", help=tr("cut/splice music by whole bars to fit a target length, keeping the beat grid intact", "按整小节无损裁切/拼接配乐以匹配视频时长，拼接后自动复测拍子网格"))
    p.add_argument("audio")
    p.add_argument("--out", required=True, help=tr("output audio file (.wav recommended)", "输出音频文件（推荐 .wav）"))
    p.add_argument("--bars", help=tr("bar ranges to keep, e.g. '1-4,8-12'", "要保留的小节范围，如 '1-4,8-12'"))
    p.add_argument("--duration", type=float, help=tr("target duration in seconds (auto-picks whole bars keeping intro & drop)", "目标时长（秒），自动挑选整小节保留前奏与高潮"))
    p.add_argument("--allow-loop", action="store_true", help=tr("allow repeating the groove section when target duration is longer than the track", "目标时长超过原曲时允许按整小节循环高能段"))
    p.add_argument("--fade-ms", type=float, default=15.0, help=tr("pre-downbeat equal-power crossfade length in ms (default 15)", "拍前等功率交叉淡化毫秒数（默认 15）"))
    p.add_argument("--tail", type=float, default=1.0, help=tr("seconds of decay tail to keep past the last bar line (default 1.0)", "最后一小节线后保留的自然尾音秒数（默认 1.0）"))
    p.add_argument("--fade-out-ms", type=float, default=300.0, help=tr("fade-out at the end of the tail in ms (default 300)", "结尾淡出毫秒数（默认 300）"))
    _music_args(p)
    p.add_argument("--json", metavar="PATH")
    p.set_defaults(fn=cmd_conform)

    p = sub.add_parser("hits", help=tr("every attack with its strength, band and place in the bar", "每个起音的强弱、频段和在小节里的位置"))
    p.add_argument("audio")
    p.add_argument("--from", dest="start", type=float, default=0.0)
    p.add_argument("--to", type=float)
    p.add_argument("--tier", type=int, default=3, choices=(1, 2, 3), help=tr("only tiers up to this (1 = structural only)", "只列到这一层（1 = 只看结构重拍）"))
    p.add_argument("--fps", type=float)
    p.add_argument("--offset", type=float, default=0.0)
    p.add_argument("--stems", help=tr("folder with drums.wav, bass.wav, etc. for exact kick/snare/hat roles", "拆轨目录（含 drums.wav 等）"))
    _music_args(p)
    p.add_argument("--json", metavar="PATH")
    p.set_defaults(fn=cmd_hits)

    p = sub.add_parser("sections", help=tr("the form of a track bar by bar: sections, drops, breaks", "按小节看配乐的结构：段落、高潮、间歇"))
    p.add_argument("audio")
    p.add_argument("--offset", type=float, default=0.0)
    _music_args(p)
    p.add_argument("--json", metavar="PATH")
    p.set_defaults(fn=cmd_sections)

    p = sub.add_parser("cuts", help=tr("where the picture cuts or jumps, frame by frame", "画面在哪一帧切换或跳变"))
    p.add_argument("video")
    p.add_argument("--from", dest="start", type=float, default=0.0)
    p.add_argument("--to", type=float)
    p.add_argument("--fps", type=float, help=tr("read the video at this frame rate", "按这个帧率读视频"))
    p.add_argument("--min-strength", type=float, default=0.15)
    p.add_argument("--table", action="store_true", help=tr("print the change of every frame in the range", "列出范围内每一帧的变化量"))
    p.add_argument("--json", metavar="PATH")
    p.set_defaults(fn=cmd_cuts)

    p = sub.add_parser("frames", help=tr("a contact sheet of the frames around a moment (PNG)", "某个时刻前后几帧的拼图（PNG）"))
    p.add_argument("video")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--at", type=float, help=tr("centre time, seconds", "中心时间（秒）"))
    g.add_argument("--frame", type=int, help=tr("centre frame", "中心帧号"))
    p.add_argument("--count", type=int, default=12)
    p.add_argument("--cols", type=int, default=6)
    p.add_argument("--width", type=int, default=240, help=tr("width of each frame in pixels", "每一帧的宽度（像素）"))
    p.add_argument("--fps", type=float)
    p.add_argument("--out", help="PNG path")
    p.set_defaults(fn=cmd_frames)

    p = sub.add_parser("clip", help=tr("inspect a source video clip before cutting: active bounds, internal cuts, action peaks", "剪辑前扫描单条素材：有效画面区间、隐藏内部硬切、动作峰值帧"))
    p.add_argument("video")
    p.add_argument("--fps", type=float)
    p.add_argument("--peaks", type=int, default=8, help=tr("max action peaks to list (default 8)", "最多列出几个动作峰值（默认 8）"))
    p.add_argument("--json", metavar="PATH")
    p.set_defaults(fn=cmd_clip)

    p = sub.add_parser("assemble", help=tr("frame-accurate montage assembly from a shotlist JSON (video clips + images) with music", "按分镜表 JSON 帧精确拼装视频/图片素材并混入配乐，同步输出 plan.json"))
    p.add_argument("shots", help=tr("shotlist JSON path", "分镜表 JSON 路径"))
    p.add_argument("--out", required=True, help=tr("output MP4 path", "输出 MP4 路径"))
    p.add_argument("--music", help=tr("music file to mux (overrides 'music' in shotlist)", "混入的配乐文件（覆盖分镜表里的 music）"))
    p.add_argument("--music-offset", type=float, help=tr("music start offset in seconds", "配乐起始偏移（秒）"))
    p.add_argument("--fps", type=float)
    p.add_argument("--width", type=int)
    p.add_argument("--height", type=int)
    p.add_argument("--fit", choices=("cover", "contain"), help=tr("how to fit mismatched aspect ratios (default cover)", "宽高比不一致时的适配方式（默认 cover 裁满）"))
    p.add_argument("--plan-out", metavar="PATH", help=tr("also write the exact matching plan.json to PATH", "同步把精确对应的 plan.json 写到该路径"))
    p.add_argument("--json", metavar="PATH")
    p.set_defaults(fn=cmd_assemble)

    p = sub.add_parser("preview", help=tr("fast click-track MP4 (-c:v copy) to ear-check beat sync in seconds", "快速生成带节拍提示音的预览 MP4（画面无损直拷贝），10 秒一耳验卡点"))
    p.add_argument("video")
    p.add_argument("--out", required=True, help=tr("output preview MP4 path", "输出预览 MP4 路径"))
    p.add_argument("--music", help=tr("external music file (default: video's own sound)", "外部配乐文件（默认用视频自带声音）"))
    p.add_argument("--music-offset", type=float, default=0.0)
    p.add_argument("--click-gain", type=float, default=0.35, help=tr("metronome click loudness 0..1 (default 0.35)", "节拍提示音量 0..1（默认 0.35）"))
    _music_args(p)
    p.add_argument("--json", metavar="PATH")
    p.set_defaults(fn=cmd_preview)

    for name, fn, hlp in (("check", cmd_check, tr("does a rendered video land on its music? plan vs picture vs music", "成片卡没卡上点：计划、画面、音乐三方对照")),
                          ("map", cmd_map, tr("build the beat map: a page to watch, listen and mark problems", "生成卡点地图：能看、能听、能打标记的网页"))):
        p = sub.add_parser(name, help=hlp)
        p.add_argument("video")
        p.add_argument("--plan", help=tr("planned moments, JSON or CSV: t (or frame), name, kind = cut|hit|tick, weight 1-3", "计划卡点，JSON 或 CSV：t（或 frame）、name、kind = cut|hit|tick、weight 1-3"))
        p.add_argument("--music", help=tr("the music file, if the video's own sound should not be used (also measures any offset between them)", "配乐文件；不给就用视频自带的声音（给了还会量两者之间的偏移）"))
        p.add_argument("--music-offset", type=float, default=0.0, help=tr("the music file starts this many seconds into the video", "配乐文件从视频的第几秒开始"))
        p.add_argument("--fps", type=float)
        p.add_argument("--plan-fps", type=float, help=tr("frame rate for plan moments given as frames, if not the video's", "计划里按帧号写的卡点用的帧率（不是视频帧率时）"))
        _music_args(p)
        if name == "check":
            p.add_argument("--stems", help=tr("folder with drums.wav, bass.wav, etc.", "拆轨目录"))
            p.add_argument("--sheets", metavar="DIR", help=tr("write diagnostic PNG contact strips around flagged problems into DIR (for AI visual self-check)", "把问题点前后帧诊断拼图输出到 DIR（供多模态 AI 视觉自检）"))
            p.add_argument("--json", metavar="PATH")
            p.add_argument("--strict", action="store_true", help=tr("exit with status 1 when anything needs fixing", "有要改的地方就以状态 1 退出"))
        else:
            p.add_argument("--out", required=True, help=tr("folder to write", "输出目录"))
            p.add_argument("--title", default="")
            p.add_argument("--stems", help=tr("folder with drums.wav, bass.wav, other.wav (from `kadian stems` or any splitter)", "放着 drums.wav、bass.wav、other.wav 的目录"))
            p.add_argument("--separate", action="store_true", help=tr("split the music into stems with Demucs first (needs kadian[stems])", "先用 Demucs 拆轨（需要 kadian[stems]）"))
            p.add_argument("--serve", action="store_true", help=tr("open it in the browser when done", "做完直接在浏览器打开"))
            p.add_argument("--port", type=int, default=8765)
        p.set_defaults(fn=fn)

    p = sub.add_parser("serve", help=tr("open a beat map folder in the browser (marks are saved to marks.json)", "在浏览器打开卡点地图（标记存进 marks.json）"))
    p.add_argument("folder")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--open", action="store_true", help=tr("open the browser", "自动打开浏览器"))
    p.set_defaults(fn=cmd_serve)

    p = sub.add_parser("stems", help=tr("split music into drums, bass, other, vocals (needs kadian[stems])", "把配乐拆成鼓、贝斯、其他、人声（需要 kadian[stems]）"))
    p.add_argument("audio")
    p.add_argument("out")
    p.set_defaults(fn=cmd_stems)

    p = sub.add_parser("demo", help=tr("write a small example project with planted mistakes", "生成一个故意埋了错误的小示例"))
    p.add_argument("folder")
    p.add_argument("--fps", type=int, default=30)
    p.set_defaults(fn=cmd_demo)
    return ap


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    argv = sys.argv[1:] if argv is None else argv
    # --lang may come anywhere; set it before the parser builds its (translated) help
    for i, v in enumerate(argv):
        if v == "--lang" and i + 1 < len(argv):
            i18n.set_lang(argv[i + 1])
        elif v.startswith("--lang="):
            i18n.set_lang(v.split("=", 1)[1])
    ap = build_parser()
    a = ap.parse_args(argv)
    if a.lang:
        i18n.set_lang(a.lang)
    if not getattr(a, "cmd", None):
        ap.print_help()
        return 0
    from .assemble import AssembleError
    from .audioedit import EditError
    from .media import MediaError
    from .plan import PlanError

    try:
        return a.fn(a) or 0
    except (MediaError, PlanError, EditError, AssembleError) as e:
        print(tr(f"error: {e}", f"出错：{e}"), file=sys.stderr)
        return 2
