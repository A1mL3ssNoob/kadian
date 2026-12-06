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

def _resolve_lead_ms(a) -> float | None:
    lm = getattr(a, "lead_ms", None)
    if lm is not None:
        return float(lm)
    lf = getattr(a, "lead_frames", None)
    if lf is not None:
        fps = getattr(a, "fps", None) or 30.0
        return float(lf) / float(fps) * 1000.0
    return None


def cmd_brief(a):
    from . import music

    m = music.analyze_file(a.audio, bpm=a.bpm, meter=a.meter, bar_line=a.bar_line, offset=a.offset, stems=a.stems)
    lm = _resolve_lead_ms(a) or 0.0
    b = music.build_brief(m, fps=a.fps, pace=a.pace, clips=a.clips, arc=a.arc, speech=a.speech, lead_ms=lm, style=a.style)
    print(music.format_brief(b))
    if a.plan_out:
        from . import plan as plan_mod

        skel = b.get("suggested_plan") or plan_mod.suggest_plan(
            m, fps=a.fps, pace=a.pace or "medium", clips=a.clips,
            arc=a.arc, speech=a.speech, lead_ms=lm, style=a.style,
        )
        _out(skel, a.plan_out)
    if a.json:
        _out(b, a.json)
    return 0


def cmd_plan(a):
    from . import music, plan as plan_mod

    m = music.analyze_file(a.audio, bpm=a.bpm, meter=a.meter, bar_line=a.bar_line, offset=a.offset, stems=a.stems)
    lm_opt = _resolve_lead_ms(a)
    if a.check:
        moments, meta = plan_mod.load_meta(a.check, fps=a.fps)
        eff_lead = float(meta.get("lead_ms", 0.0)) if lm_opt is None else lm_opt
        report = plan_mod.check_plan(
            moments, m, fps=a.fps, perceptual=a.perceptual, speech=a.speech, lead_ms=eff_lead,
        )
        print(plan_mod.format_plan_check(report))
        if a.snap:
            snapped, changes = plan_mod.snap_plan(moments, m, fps=a.fps, lead_ms=eff_lead, speech=a.speech)
            _out(snapped, a.snap)
            print(tr(f"snapped {len(changes)} moments to measured hits.", f"已将 {len(changes)} 个卡点对齐到真实起音。"))
            if a.json:
                report["snapped_changes"] = changes
        if a.json:
            _out(report, a.json)
        if a.strict and report["summary"]["problems"]:
            return 1
        return 0

    eff_lead = lm_opt or 0.0
    skel = plan_mod.suggest_plan(
        m, fps=a.fps, pace=a.pace, clips=a.clips, t0=a.start, t1=a.to,
        arc=a.arc, speech=a.speech, lead_ms=eff_lead, style=a.style,
    )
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
        bpm=a.bpm, meter=a.meter, bar_line=a.bar_line, window=a.window,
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
        mode_tag = " [phrase_flow]" if s.get("mode") == "phrase_flow" else ""
        print(tr(f"  {s['label']}  bars {s['from_bar']:>3}-{s['from_bar'] + s['bars'] - 1:<3} {s['t']:8.3f}-{s['end']:.3f} s  {en[s['energy']]:<6} level {s['level']:6.1f} dB  bass {s['bass']:6.1f}  highs {s['highs']:6.1f}  {s['hits_per_bar']:.0f} hits/bar{mode_tag}",
                 f"  {s['label']}  第 {s['from_bar']:>3}-{s['from_bar'] + s['bars'] - 1:<3} 小节 {s['t']:8.3f}-{s['end']:.3f} 秒  {en[s['energy']]:<4} 响度 {s['level']:6.1f} dB  低频 {s['bass']:6.1f}  高频 {s['highs']:6.1f}  每小节 {s['hits_per_bar']:.0f} 个起音{mode_tag}"))
    if m.drops:
        print(tr("drops (level and bass jump up on a bar line and stay): ", "高潮进入点（小节线上响度和低频跳起来并保持）：")
              + ", ".join(tr(f"bar {d['bar']} at {d['t']:.3f} s (+{d['rise_db']:.0f} dB)", f"第 {d['bar']} 小节 {d['t']:.3f} 秒（+{d['rise_db']:.0f} dB）") for d in m.drops))
    if m.breaks:
        print(tr("breaks / cutouts: ", "间歇 / 高潮前留白：")
              + ", ".join(tr(f"bar {x['from_bar']} {x['t']:.3f}-{x['end']:.3f} s (-{x['drop_db']:.0f} dB" + (", before drop" if x.get("before_drop") else "") + ")",
                             f"第 {x['from_bar']} 小节 {x['t']:.3f}-{x['end']:.3f} 秒（-{x['drop_db']:.0f} dB" + ("，高潮前" if x.get("before_drop") else "") + "）") for x in m.breaks))
    if getattr(m, "buildups", None):
        print(tr("build-ups: ", "情绪爬坡段：") + ", ".join(
            f"bars {x['from_bar']}-{x['to_bar']} {x['t']:.3f}-{x['end']:.3f} s" for x in m.buildups
        ))
    if getattr(m, "endings", None):
        print(tr("natural endings: ", "自然收尾点：") + ", ".join(
            f"bar {x['bar']} {x['t']:.3f} s ({x['kind']})" for x in m.endings
        ))
    t1 = [x for x in m.accents if x["tier"] == 1]
    if t1:
        print(tr("structural hits (tier 1): ", "结构重拍（第 1 层）：") + ", ".join(f"{x['t']:.3f}" for x in t1))
    if a.json:
        _out({"file": a.audio, "bpm": g.bpm, "bars": m.bars, "sections": m.sections, "drops": m.drops, "breaks": m.breaks,
              "buildups": getattr(m, "buildups", []), "endings": getattr(m, "endings", []), "tier1": t1}, a.json)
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
    safe = info.get("safe_active") or act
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
    if safe["start_frame"] != act["start_frame"] or safe["end_frame"] != act["end_frame"]:
        print(tr(
            f"  safe range (trimmed wobble): {safe['start_t']:.3f}-{safe['end_t']:.3f}s (f{safe['start_frame']}-f{safe['end_frame']})",
            f"  稳妥区间（跳过首尾抖动）：{safe['start_t']:.3f}-{safe['end_t']:.3f} 秒（f{safe['start_frame']}-f{safe['end_frame']}）",
        ))
    if info["internal_cuts"]:
        print(tr("  internal hard cuts (avoid crossing unless intended): ", "  素材内部自带硬切（避免无意跨过）：")
              + ", ".join(f"f{c['frame']} ({c['t']:.3f}s)" for c in info["internal_cuts"]))
    else:
        print(tr("  internal hard cuts: none (single continuous shot)", "  素材内部硬切：无（单镜头连续画面）"))
    for idx, seg in enumerate(info.get("segments") or []):
        print(tr(
            f"  segment #{idx + 1}: {seg['start_t']:.2f}-{seg['end_t']:.2f}s ({seg['duration']:.2f}s)  energy={seg['motion_energy']}  color={seg['color_hex']}  best_frame=f{seg['best_frame']}  ({seg['recommended_for']})",
            f"  片段 #{idx + 1}：{seg['start_t']:.2f}-{seg['end_t']:.2f} 秒（{seg['duration']:.2f} 秒）  动感={seg['motion_energy']}  主色={seg['color_hex']}  代表帧=f{seg['best_frame']}  适用={seg['recommended_for']}",
        ))
    if info["action_peaks"]:
        print(tr("  top action/motion peaks (candidates for align_source_t):", "  主要动作峰值（可用作 align_source_t 对齐拍点）："))
        for p in info["action_peaks"]:
            print(f"    f{p['frame']:<5d} {p['t']:7.3f}s  strength {p['strength']:.2f} {_bar(p['strength'], 16)}")
    if a.json:
        _out(info, a.json)
    return 0


def cmd_scan(a):
    from . import music, visual

    res = visual.scan_clips(a.paths, fps=a.fps, top_peaks=a.peaks)
    s = res["summary"]
    print(tr(
        f"scanned {s['files']} files ({s['videos']} videos, {s['images']} images) -> {s['segments']} usable segments:",
        f"共扫描 {s['files']} 个素材（{s['videos']} 个视频，{s['images']} 张图片）-> {s['segments']} 个可用无硬切片段：",
    ))
    for seg in res["segments"]:
        dur_s = "still" if seg["is_image"] else f"{seg['duration']:.2f}s"
        print(f"  {seg['id']}  {Path(seg['src']).name:<22}  {dur_s:<7}  {seg['motion_energy']:<4}  {seg['color_hex']}  f{seg['best_frame']:<4d}  ({seg['recommended_for']})")

    if a.sheet:
        sheet_p = visual.make_scan_sheet(res, a.sheet, aspect=a.aspect)
        res["sheet"] = sheet_p
        print(tr(f"wrote contact sheet -> {sheet_p}", f"已生成素材高光拼图 -> {sheet_p}"))

    if a.match:
        mus = music.analyze_file(a.match)
        fps = float(a.fps or 30.0)
        lm = _resolve_lead_ms(a) or 0.0
        shots_spec = visual.match_shots(
            res, mus, fps=fps, pace=a.pace, arc=a.arc,
            width=a.width, height=a.height, music_path=a.match,
            speech=a.speech, lead_ms=lm, add_fx=a.fx,
            style=a.style, aspect=a.aspect, transitions=a.transitions,
        )
        out_p = a.out or "shots.json"
        _out(shots_spec, out_p)
        res["shots_out"] = out_p
        res["matched_shots"] = shots_spec
        print(tr(
            f"matched {len(shots_spec['shots'])} shots onto {a.match} -> {out_p}",
            f"已将素材匹配到 {a.match}（{len(shots_spec['shots'])} 个镜头）-> {out_p}",
        ))

    if a.json:
        _out(res, a.json)
    return 0


def cmd_assemble(a):
    from . import assemble

    res = assemble.assemble(
        a.shots, a.out, music=a.music, music_offset=a.music_offset, fps=a.fps,
        width=a.width, height=a.height, fit=a.fit, plan_out=a.plan_out,
        voiceover=a.voiceover, speech=a.speech, duck_db=a.duck_db,
        lead_ms=a.lead_ms, lead_frames=a.lead_frames,
        draft=a.draft, target_lufs=a.target_lufs, auto_balance=a.auto_balance,
        captions=a.captions,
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


# ---------------------------------------------------------------- check / repair / export / captions / style / trim-silence

def cmd_check(a):
    from . import check

    r, _, _ = check.run(
        a.video, a.plan, music=a.music, music_offset=a.music_offset, fps=a.fps, bpm=a.bpm,
        meter=a.meter, bar_line=a.bar_line, plan_fps=a.plan_fps, stems=a.stems,
        perceptual=a.perceptual, speech=a.speech, lead_ms=a.lead_ms,
    )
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


def cmd_repair(a):
    from . import repair

    res = repair.repair_shots(
        a.target, a.out, check_report=a.check, video=a.video, music=a.music,
        plan=a.plan, render_out=a.render, plan_out=a.plan_out,
        max_rounds=a.rounds, perceptual=a.perceptual, speech=a.speech,
        draft=a.draft,
    )
    print(repair.format_repair(res))
    if a.json:
        _out(res, a.json)
    return 0


def cmd_export(a):
    from . import export

    res = export.export_timeline(
        a.format, a.out, shots=a.shots, music=a.music, plan=a.plan,
        fps=a.fps, width=a.width, height=a.height, title=a.title,
        bpm=a.bpm, meter=a.meter, bar_line=a.bar_line, stems=a.stems,
        marker_tier=a.tier, captions=a.captions,
    )
    print(export.format_export(res))
    if a.json:
        _out(res, a.json)
    return 0


def cmd_captions(a):
    from . import captions, music

    mus = music.analyze_file(a.music, bpm=a.bpm, meter=a.meter, bar_line=a.bar_line, offset=a.offset) if a.music else None
    res = captions.build_captions(
        a.speech, music=mus, max_words=a.max_words, max_chars=a.max_chars,
        snap_ms=a.snap_ms, style=a.style, width=a.width, height=a.height,
        safe_bottom_pct=a.safe_bottom_pct, safe_top_pct=a.safe_top_pct,
        highlight_color=a.highlight_color, fps=a.fps,
    )
    out_p = Path(a.out)
    if out_p.suffix.lower() == ".srt":
        captions.write_srt(res, out_p)
    else:
        captions.write_ass(res, out_p)
    res["out"] = str(out_p)
    print(captions.format_captions(res))
    if a.json:
        _out(res, a.json)
    return 0


def cmd_style(a):
    from . import style

    st = style.extract_style(a.video, music=a.music, fps=a.fps)
    print(style.format_style(st))
    out_p = a.out or a.json
    if out_p:
        _out(st, out_p)
    return 0


def cmd_trim_silence(a):
    from . import audioedit

    res = audioedit.trim_silence(
        a.src, a.out, thresh_db=a.thresh_db, min_silence_ms=a.min_silence_ms,
        keep_pad_ms=a.keep_pad_ms, fade_ms=a.fade_ms,
        speech=a.speech, speech_out=a.speech_out,
    )
    print(audioedit.format_trim_silence(res))
    if a.json:
        _out(res, a.json)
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


def cmd_mcp(a):
    from . import mcp_server

    return mcp_server.serve_stdio()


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
    p.add_argument("--arc", action="store_true", help=tr("shape cue spacing into an editorial arc (calm intro -> dense drop -> resolve)", "按起承转合节奏弧线动态排布卡点密度"))
    p.add_argument("--speech", metavar="PATH", help=tr("optional SRT/VTT/Whisper/ElevenLabs JSON to avoid splitting spoken words", "可选语音/字幕时间戳文件（避开口播劈句）"))
    p.add_argument("--lead-ms", type=float, help=tr("place visual cuts this many ms earlier than the audio transient", "画面切点比音乐起音提前多少毫秒"))
    p.add_argument("--lead-frames", type=int, help=tr("place visual cuts this many frames earlier than the audio transient", "画面切点比音乐起音提前多少帧"))
    p.add_argument("--plan-out", metavar="PATH", help=tr("write the suggested plan skeleton to PATH (JSON)", "把候选卡点骨架写成 plan JSON"))
    p.add_argument("--style", metavar="PATH", help=tr("optional reference style JSON from `kadian style`", "可选参考节奏模板 JSON（由 kadian style 提取）"))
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
    p.add_argument("--arc", action="store_true", help=tr("shape cue spacing into an editorial arc across sections", "按音乐段落能量弧线排布切点密度"))
    p.add_argument("--speech", metavar="PATH", help=tr("SRT/VTT/Whisper/ElevenLabs JSON to avoid/flag mid-word cuts", "语音/字幕文件，生成时避开、检查时拦住劈句"))
    p.add_argument("--style", metavar="PATH", help=tr("optional reference style JSON from `kadian style`", "可选参考节奏模板 JSON"))
    p.add_argument("--lead-ms", type=float, help=tr("perceptual pre-cut lead in ms", "心理声学提前切帧毫秒数"))
    p.add_argument("--lead-frames", type=int, help=tr("perceptual pre-cut lead in frames", "心理声学提前切帧帧数"))
    p.add_argument("--perceptual", action="store_true", help=tr("use asymmetric ITU-R BT.1359 thresholds (-25/+50 ms ok)", "使用非对称人耳容差（声音晚一点宽容，早一点严判）"))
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
    p.add_argument("--window", choices=("start", "best"), default="start", help=tr("'start' keeps intro; 'best' slides to the strongest drop+ending window", "'start' 保留前奏；'best' 自动滑窗截取最炸的高潮与自然收尾段"))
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

    p = sub.add_parser("scan", help=tr("batch scan media folder/files for motion energy, colors, contact sheet, and auto-matched shots.json", "批量扫描素材库能量与主色、生成高光拼图，并可按音乐弧线自动匹配分镜 shots.json"))
    p.add_argument("paths", nargs="+", help=tr("folders, video files, or image files to scan", "要扫描的文件夹或视频/图片文件"))
    p.add_argument("--fps", type=float)
    p.add_argument("--peaks", type=int, default=5)
    p.add_argument("--sheet", metavar="PNG", help=tr("write one labeled highlight contact sheet PNG of all scanned segments", "把所有片段的代表帧输出成一张带编号高光拼图 PNG"))
    p.add_argument("--aspect", help=tr("draw target crop box on --sheet and use smart subject focus in --match (e.g. 9:16)", "在 --sheet 画出目标裁切框并在 --match 启用主体智能追踪构图（如 9:16）"))
    p.add_argument("--match", metavar="MUSIC", help=tr("auto-match scanned segments onto MUSIC into a ready shots.json", "根据这首配乐的能量曲线自动匹配素材生成分镜表"))
    p.add_argument("--out", metavar="PATH", help=tr("with --match: write matched shots.json to PATH (default shots.json)", "配合 --match：写出分镜表 JSON 路径（默认 shots.json）"))
    p.add_argument("--pace", choices=("slow", "medium", "fast"), default="medium")
    p.add_argument("--no-arc", dest="arc", action="store_false", help=tr("disable dynamic pacing arc when matching", "禁用动态节奏弧线，改用均匀间隔"))
    p.add_argument("--speech", metavar="PATH", help=tr("optional speech/subtitle file for pause-aware matching", "可选语音/字幕文件，避开劈句"))
    p.add_argument("--style", metavar="PATH", help=tr("optional reference style JSON for pacing and FX matching", "可选参考节奏模板 JSON"))
    p.add_argument("--fx", action="store_true", help=tr("add subtle flash FX on drop shots", "在高潮重拍自动加闪白 FX"))
    p.add_argument("--transitions", action="store_true", help=tr("populate transition/motion defaults when matching", "自动为匹配分镜分配柔和转场与图片运镜"))
    p.add_argument("--width", type=int)
    p.add_argument("--height", type=int)
    p.add_argument("--lead-ms", type=float)
    p.add_argument("--lead-frames", type=int)
    p.add_argument("--json", metavar="PATH")
    p.set_defaults(fn=cmd_scan, arc=True)

    p = sub.add_parser("assemble", help=tr("frame-accurate montage assembly from a shotlist JSON (video clips + images) with music", "按分镜表 JSON 帧精确拼装视频/图片素材并混入配乐，同步输出 plan.json"))
    p.add_argument("shots", help=tr("shotlist JSON path", "分镜表 JSON 路径"))
    p.add_argument("--out", required=True, help=tr("output MP4 path", "输出 MP4 路径"))
    p.add_argument("--music", help=tr("music file to mux (overrides 'music' in shotlist)", "混入的配乐文件（覆盖分镜表里的 music）"))
    p.add_argument("--music-offset", type=float, help=tr("music start offset in seconds", "配乐起始偏移（秒）"))
    p.add_argument("--fps", type=float)
    p.add_argument("--width", type=int)
    p.add_argument("--height", type=int)
    p.add_argument("--fit", choices=("cover", "contain"), help=tr("how to fit mismatched aspect ratios (default cover)", "宽高比不一致时的适配方式（默认 cover 裁满）"))
    p.add_argument("--draft", action="store_true", help=tr("fast proxy draft preview (<=640px, ultrafast)", "快速低分辨率草稿预览（<=640px，ultrafast）"))
    p.add_argument("--target-lufs", type=float, help=tr("normalize final mix to ITU-R BS.1770 LUFS (e.g. -14)", "将成片混音标准化到广播级 LUFS 响度（如 -14）"))
    p.add_argument("--auto-balance", action="store_true", help=tr("auto-balance dialogue (-16 LUFS) vs music bed (-26 LUFS)", "自动平衡人声（-16 LUFS）与底噪配乐（-26 LUFS）"))
    p.add_argument("--captions", metavar="PATH", help=tr("burn in .ass subtitles or build captions directly from Whisper/SRT JSON", "直接烧录 .ass 字幕，或从 Whisper/SRT 自动生成吸拍字幕并烧录"))
    p.add_argument("--voiceover", metavar="AUDIO", help=tr("optional voiceover track (auto-ducks music)", "可选口播配音文件（自动触发 BGM 闪避）"))
    p.add_argument("--speech", metavar="PATH", help=tr("optional SRT/VTT/JSON transcript for ducking windows", "可选字幕/语音时间戳文件，用于精准压低配乐"))
    p.add_argument("--duck-db", type=float, help=tr("BGM ducking attenuation in dB (e.g. -9; 0 disables)", "人声时配乐压低分贝数（如 -9；0 表示关闭）"))
    p.add_argument("--lead-ms", type=float, help=tr("store perceptual pre-cut lead (ms) in plan.json", "在 plan.json 记录心理声学提前切帧毫秒数"))
    p.add_argument("--lead-frames", type=int, help=tr("store perceptual pre-cut lead (frames) in plan.json", "在 plan.json 记录心理声学提前切帧帧数"))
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
            p.add_argument("--perceptual", action="store_true", help=tr("use asymmetric ITU-R BT.1359 thresholds (-25/+50 ms ok)", "使用非对称人耳容差（声音晚 50ms 内算准，早于画面超 25ms 即判偏）"))
            p.add_argument("--speech", metavar="PATH", help=tr("optional SRT/VTT/JSON transcript to flag mid-word speech cuts", "可选语音/字幕文件，检测是否切在词中间"))
            p.add_argument("--lead-ms", type=float, help=tr("override perceptual pre-cut lead in ms", "指定心理声学提前切帧毫秒数"))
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

    p = sub.add_parser("repair", help=tr("deterministically patch mistimed shots.json or plan.json from check diagnostics and optionally re-render", "根据 check 诊断自动修补错拍的 shots.json 或 plan.json，可选直接重渲染并复检"))
    p.add_argument("target", help=tr("path to shots.json or plan.json/csv", "shots.json 或 plan.json/csv 路径"))
    p.add_argument("--out", required=True, help=tr("repaired output JSON path", "修复后写出的 JSON 路径"))
    p.add_argument("--check", metavar="JSON", help=tr("existing check --json report", "已有的 check --json 报告路径"))
    p.add_argument("--video", help=tr("rendered video to audit when --check is not provided", "未传 --check 时用于直接诊断的渲染成片"))
    p.add_argument("--music", help=tr("music file", "配乐文件"))
    p.add_argument("--plan", help=tr("plan file matching --video", "与 --video 对应的 plan.json"))
    p.add_argument("--render", metavar="MP4", help=tr("re-assemble repaired shots.json to MP4 and verify", "修完直接重渲染出 MP4 并复测"))
    p.add_argument("--plan-out", metavar="PATH", help=tr("with --render: output matching plan.json path", "配合 --render：写出对应的 plan.json 路径"))
    p.add_argument("--rounds", type=int, default=2, help=tr("max repair/verify rounds when --render is set (default 2)", "开启 --render 时最多自动迭代轮数（默认 2）"))
    p.add_argument("--draft", action="store_true", help=tr("with --render: fast proxy 640p render", "配合 --render：使用快速草稿渲染"))
    p.add_argument("--perceptual", action="store_true")
    p.add_argument("--speech", metavar="PATH")
    p.add_argument("--json", metavar="PATH")
    p.set_defaults(fn=cmd_repair)

    p = sub.add_parser("export", help=tr("export beat-marked NLE project (otio, fcpxml, premiere, edl, jianying)", "导出可继续微调的剪辑软件工程（OTIO/达芬奇、FCPXML、Premiere XML、EDL、剪映草稿）"))
    p.add_argument("--format", required=True, choices=("otio", "fcpxml", "premiere", "edl", "jianying"), help=tr("target NLE format", "目标工程格式"))
    p.add_argument("--out", required=True, help=tr("output file (or directory for jianying)", "输出文件路径（jianying 格式为草稿目录）"))
    p.add_argument("--shots", help=tr("optional shots.json shotlist", "可选分镜表 shots.json"))
    p.add_argument("--music", help=tr("music file (adds audio track + tiered beat markers)", "配乐文件（生成音轨与分级节拍标记）"))
    p.add_argument("--plan", help=tr("optional plan.json / CSV", "可选 plan.json / CSV"))
    p.add_argument("--captions", metavar="PATH", help=tr("optional SRT/Whisper/VTT captions to emit as NLE subtitle/text track", "可选语音/字幕文件，同步导出字幕轨"))
    p.add_argument("--fps", type=float, default=30.0)
    p.add_argument("--width", type=int, default=1920)
    p.add_argument("--height", type=int, default=1080)
    p.add_argument("--title")
    p.add_argument("--tier", type=int, default=2, choices=(1, 2, 3), help=tr("max accent tier to emit as markers (default 2)", "导出为标记的最高起音层级（默认 2）"))
    p.add_argument("--stems", help=tr("stem folder for exact instrument labels", "拆轨目录"))
    _music_args(p)
    p.add_argument("--json", metavar="PATH")
    p.set_defaults(fn=cmd_export)

    p = sub.add_parser("captions", help=tr("generate vertical-safe, beat-snapped short captions (.ass / .srt) from speech timestamps", "从语音时间戳生成竖屏安全、吸拍短句动态字幕（.ass / .srt）"))
    p.add_argument("speech", help=tr("Whisper/ElevenLabs JSON, SRT, or VTT path", "Whisper/ElevenLabs JSON、SRT 或 VTT 路径"))
    p.add_argument("--out", required=True, help=tr("output .ass or .srt path", "输出 .ass 或 .srt 路径"))
    p.add_argument("--music", help=tr("optional music file to snap cue starts/ends onto nearby beats", "可选配乐文件，将字幕起止对齐附近拍点"))
    p.add_argument("--offset", type=float, default=0.0)
    p.add_argument("--fps", type=float)
    p.add_argument("--style", choices=("bold", "karaoke", "minimal"), default="bold", help=tr("caption styling (default bold)", "字幕样式（默认 bold 高亮弹词）"))
    p.add_argument("--max-words", type=int, default=4, help=tr("max English words per cue chunk (default 4)", "每条最多英文词数（默认 4）"))
    p.add_argument("--max-chars", type=int, default=26, help=tr("max characters per cue chunk (default 26)", "每条最多字符数（默认 26）"))
    p.add_argument("--snap-ms", type=float, default=60.0, help=tr("beat snap window in ms (default 60)", "拍点吸附窗口毫秒数（默认 60）"))
    p.add_argument("--width", type=int, default=1080)
    p.add_argument("--height", type=int, default=1920)
    p.add_argument("--safe-bottom-pct", type=float, default=0.20)
    p.add_argument("--safe-top-pct", type=float, default=0.10)
    p.add_argument("--highlight-color", default="#FFD54F")
    _music_args(p)
    p.add_argument("--json", metavar="PATH")
    p.set_defaults(fn=cmd_captions)

    p = sub.add_parser("style", help=tr("extract editorial pacing template from a reference cut video", "从参考成片提取剪辑节奏模板（四阶段切点密度、镜头时长、闪切比例）"))
    p.add_argument("video", help=tr("reference edited video file", "参考爆款视频文件"))
    p.add_argument("--music", help=tr("optional separate audio track for reference BPM", "可选单独配乐文件"))
    p.add_argument("--fps", type=float)
    p.add_argument("--out", metavar="PATH", help=tr("write style template JSON to PATH", "写出节奏模板 JSON 路径"))
    p.add_argument("--json", metavar="PATH")
    p.set_defaults(fn=cmd_style)

    p = sub.add_parser("trim-silence", help=tr("strip dead-air silences from talking-head audio/video and remap transcript timestamps", "智能剪除口播/旁白气口与空白停顿，并同步重算字幕/词级时间戳"))
    p.add_argument("src", help=tr("input audio or talking-head video", "输入音频或口播视频"))
    p.add_argument("--out", required=True, help=tr("output trimmed audio (.wav/.m4a/.mp3) path", "输出裁剪后音频（.wav/.m4a/.mp3）路径"))
    p.add_argument("--thresh-db", type=float, default=-38.0, help=tr("silence threshold dB (default -38)", "静音判定阈值 dB（默认 -38）"))
    p.add_argument("--min-silence-ms", type=float, default=350.0, help=tr("min silent run to trim in ms (default 350)", "触发裁剪的最短静音时长 ms（默认 350）"))
    p.add_argument("--keep-pad-ms", type=float, default=80.0, help=tr("natural breath pad kept at cut boundaries ms (default 80)", "保留的自然呼吸气口余量 ms（默认 80）"))
    p.add_argument("--fade-ms", type=float, default=10.0, help=tr("splice crossfade in ms (default 10)", "拼接平滑淡入淡出 ms（默认 10）"))
    p.add_argument("--speech", metavar="PATH", help=tr("optional SRT/Whisper JSON to remap after silence cuts", "可选字幕/语音 JSON，剪后自动重映射时间戳"))
    p.add_argument("--speech-out", metavar="PATH", help=tr("output path for remapped transcript JSON/SRT", "重映射后字幕/JSON 输出路径"))
    p.add_argument("--json", metavar="PATH")
    p.set_defaults(fn=cmd_trim_silence)

    p = sub.add_parser("serve", help=tr("open a beat map folder in the browser (marks are saved to marks.json)", "在浏览器打开卡点地图（标记存进 marks.json）"))
    p.add_argument("folder")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--open", action="store_true", help=tr("open the browser", "自动打开浏览器"))
    p.set_defaults(fn=cmd_serve)

    p = sub.add_parser("mcp", help=tr("run kadian as a zero-dependency stdio MCP server", "以零依赖 stdio MCP Server 模式运行 kadian"))
    p.set_defaults(fn=cmd_mcp)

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
    from .captions import CaptionError
    from .export import ExportError
    from .media import MediaError
    from .plan import PlanError
    from .repair import RepairError
    from .speech import SpeechError
    from .style import StyleError

    try:
        return a.fn(a) or 0
    except (MediaError, PlanError, EditError, AssembleError, ExportError, RepairError, SpeechError, CaptionError, StyleError) as e:
        print(tr(f"error: {e}", f"出错：{e}"), file=sys.stderr)
        return 2
