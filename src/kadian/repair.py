"""Deterministic auto-repair for mistimed shotlists and cue plans using check.py diagnostics."""
from __future__ import annotations

import copy
import json
from pathlib import Path

from . import assemble as assemble_mod, check as check_mod, media, music as music_mod, plan as plan_mod
from .i18n import tr


class RepairError(ValueError):
    pass


def _resolve_optional_path(raw: str | None, base_dir: Path | None) -> Path | None:
    if not raw:
        return None
    p = Path(raw)
    if p.is_file():
        return p
    if base_dir is not None:
        cand = base_dir / raw
        if cand.is_file():
            return cand
    return None


def _compute_shot_frames(shots: list[dict], fps: float) -> list[tuple[int, int]]:
    bounds: list[tuple[int, int]] = []
    cursor = 0
    for s in shots:
        start_f = cursor
        start_t = start_f / fps
        if s.get("until_frame") is not None:
            end_f = int(s["until_frame"])
        elif s.get("until") is not None:
            end_f = int(round(float(s["until"]) * fps))
        elif s.get("frames") is not None:
            end_f = start_f + int(s["frames"])
        elif s.get("duration") is not None:
            end_f = int(round((start_t + float(s["duration"])) * fps))
        else:
            raise RepairError(tr("Shot missing duration/until.", "镜头缺少 duration/until。"))
        bounds.append((start_f, max(start_f + 1, end_f)))
        cursor = max(start_f + 1, end_f)
    return bounds


def _apply_shot_bounds(shots: list[dict], ends: list[int], fps: float, base_dir: Path | None) -> None:
    prev = 0
    for i, s in enumerate(shots):
        end_f = max(prev + 1, ends[i])
        if "until_frame" in s:
            s["until_frame"] = int(end_f)
        else:
            s["until"] = round(end_f / fps, 4)
        s.pop("duration", None)
        s.pop("frames", None)

        # Ensure extended shot won't exceed non-looping clip duration
        src_p = _resolve_optional_path(s.get("src"), base_dir)
        if src_p is not None and src_p.suffix.lower() not in assemble_mod.IMAGE_EXTS and not s.get("loop"):
            info = media.probe(src_p)
            dur = info.get("duration") or 0.0
            in_t = float(s.get("in", s.get("start", 0.0)))
            spd = float(s["speed"]) if isinstance(s.get("speed"), (int, float)) else 1.0
            need = in_t + ((end_f - prev) / fps) * spd
            if dur > 0 and need > dur + 0.1:
                s["loop"] = True
        prev = end_f


def repair_shots(shots_path, out_path, check_report=None, video=None, music=None, plan=None,
                 render_out=None, plan_out=None, max_rounds: int = 1, perceptual: bool = False,
                 speech=None, draft: bool = False) -> dict:
    """Apply check-report fix hints to a shots.json (or standalone plan.json) and optionally re-render."""
    src_p = Path(shots_path)
    if not src_p.is_file():
        raise RepairError(tr(f"Input file not found: {shots_path}", f"找不到输入文件：{shots_path}"))

    # Detect standalone plan file vs shots.json
    is_plan_only = False
    raw_obj = None
    if src_p.suffix.lower() == ".csv":
        is_plan_only = True
    else:
        try:
            raw_obj = json.loads(src_p.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as e:
            raise RepairError(tr(f"{shots_path} is not valid JSON: {e}", f"{shots_path} 不是有效的 JSON：{e}")) from e
        if isinstance(raw_obj, list) or (isinstance(raw_obj, dict) and "shots" not in raw_obj):
            is_plan_only = True

    if is_plan_only:
        if not music:
            raise RepairError(tr("Repairing a standalone plan file requires --music.", "修复单独的 plan 文件需要提供 --music。"))
        moments, meta = plan_mod.load_meta(src_p)
        fps = raw_obj.get("fps") if isinstance(raw_obj, dict) else meta.get("fps")
        mus = music_mod.analyze_file(music)
        before_rep = plan_mod.check_plan(moments, mus, fps=fps, perceptual=perceptual, speech=speech, lead_ms=meta.get("lead_ms", 0.0))
        snapped, changes = plan_mod.snap_plan(moments, mus, fps=fps, lead_ms=meta.get("lead_ms", 0.0), speech=speech)
        after_rep = plan_mod.check_plan(plan_mod.normalize(snapped["moments"], fps=fps), mus, fps=fps, perceptual=perceptual, speech=speech, lead_ms=meta.get("lead_ms", 0.0))
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(snapped, ensure_ascii=False, indent=1), encoding="utf-8")
        return {
            "mode": "plan",
            "out": str(out),
            "changes": changes,
            "before_problems": before_rep["summary"]["problems"],
            "after_problems": after_rep["summary"]["problems"],
            "rendered": None,
            "clean": after_rep["summary"]["problems"] == 0,
        }

    data, base_dir = assemble_mod.load_spec(src_p)
    patched = copy.deepcopy(data)
    fps = float(patched.get("fps") or 30.0)
    music_path = music or _resolve_optional_path(patched.get("music"), base_dir)
    speech_arg = speech or _resolve_optional_path(patched.get("speech"), base_dir)

    rep = None
    if check_report is not None:
        if isinstance(check_report, (str, bytes)) or hasattr(check_report, "__fspath__"):
            rep = json.loads(Path(check_report).read_text(encoding="utf-8-sig"))
        else:
            rep = dict(check_report)
    elif video is not None:
        rep, _, _ = check_mod.run(video, plan, music=music_path, fps=fps, perceptual=perceptual, speech=speech_arg)
    else:
        raise RepairError(tr("Provide --check CHECK.json or --video VIDEO (or pass a plan.json with --music).",
                             "请提供 --check CHECK.json 或 --video VIDEO（若修复 plan.json 则配合 --music）。"))

    changes: list[dict] = []
    rounds_run = 0
    before_problems = int(rep["summary"]["problems"])
    after_problems = before_problems
    rendered_path = None
    eff_plan_out = plan_out

    for r_idx in range(max(1, int(max_rounds))):
        rounds_run += 1
        probs = rep.get("problems")
        if probs is None or not all("fix" in p for p in probs):
            raw_probs = check_mod.problems(rep)
            probs = [
                {"t": p["t"], "frame": p["frame"], "what": p["what"], "fix": check_mod.fix_hint(p, fps), "moment": p.get("moment")}
                for p in raw_probs
            ]
        else:
            moments_list = rep.get("moments") or []
            enriched = []
            for p in probs:
                if "moment" not in p:
                    p = dict(p)
                    p["moment"] = next((m for m in moments_list if m.get("frame") == p.get("frame")), None)
                enriched.append(p)
            probs = enriched

        if not probs:
            after_problems = 0
            break

        shots = patched["shots"]
        bounds = _compute_shot_frames(shots, fps)
        ends = [b[1] for b in bounds]
        drop_indices: set[int] = set()
        split_targets: list[tuple[int, int]] = []

        def _match_shot_idx(frame: int, name: str | None = None, allow_first: bool = False) -> int | None:
            best = None
            for i, (sf, _) in enumerate(bounds):
                if i == 0 and not allow_first:
                    continue
                if sf == frame:
                    return i
                if abs(sf - frame) <= 2:
                    best = i
            if best is not None:
                return best
            if name:
                for i, s in enumerate(shots):
                    if (i > 0 or allow_first) and (s.get("name") == name or Path(s["src"]).stem == name):
                        return i
            if allow_first:
                for i, (sf, ef) in enumerate(bounds):
                    if sf <= frame <= ef:
                        return i
            return None

        for p in probs:
            fix = p.get("fix") or {}
            act = fix.get("action")
            what = p.get("what")

            if act == "shift_audio":
                delta_s = -float(fix["offset_ms"]) / 1000.0
                old_off = float(patched.get("music_offset", 0.0))
                new_off = round(old_off + delta_s, 4)
                patched["music_offset"] = new_off
                changes.append({"action": "shift_audio", "from": old_off, "to": new_off})

            elif act in ("move_moment", "move_or_jl_cut"):
                mom = p.get("moment") or {}
                m_kind = mom.get("kind", "cut")
                m_name = mom.get("name", "")
                tgt_f = int(fix["target_frame"])
                tgt_t = float(fix["target_t"])
                if m_kind == "hit" or m_name.endswith(" (peak)"):
                    base_name = m_name[:-7] if m_name.endswith(" (peak)") else m_name
                    for i, s in enumerate(shots):
                        if s.get("align_video_t") is not None and (s.get("name") == base_name or bounds[i][0] <= p["frame"] <= bounds[i][1]):
                            old_av = float(s["align_video_t"])
                            s["align_video_t"] = round(tgt_t, 4)
                            changes.append({"action": "move_peak", "shot": i, "from": old_av, "to": s["align_video_t"]})
                            break
                else:
                    si = _match_shot_idx(int(p["frame"]), m_name)
                    if si is not None and si > 0:
                        lo = (ends[si - 2] + 1) if si >= 2 else 1
                        hi = ends[si] - 1
                        new_end = max(lo, min(hi, tgt_f))
                        if new_end != ends[si - 1]:
                            changes.append({"action": "move_cut", "shot_boundary": si, "from_frame": ends[si - 1], "to_frame": new_end})
                            ends[si - 1] = new_end

            elif act == "shift_visual":
                mom = p.get("moment") or {}
                m_kind = mom.get("kind", "cut")
                m_name = mom.get("name", "")
                delta_f = int(fix.get("delta_frames", 0))
                if m_kind == "hit" or m_name.endswith(" (peak)"):
                    base_name = m_name[:-7] if m_name.endswith(" (peak)") else m_name
                    for i, s in enumerate(shots):
                        if s.get("align_video_t") is not None and (s.get("name") == base_name or bounds[i][0] <= p["frame"] <= bounds[i][1]):
                            old_av = float(s["align_video_t"])
                            new_av = round(max(0.0, old_av + delta_f / fps), 4)
                            s["align_video_t"] = new_av
                            changes.append({"action": "shift_peak", "shot": i, "from": old_av, "to": new_av})
                            break
                elif delta_f != 0:
                    si = _match_shot_idx(int(p["frame"]), m_name)
                    if si is not None and si > 0:
                        lo = (ends[si - 2] + 1) if si >= 2 else 1
                        hi = ends[si] - 1
                        new_end = max(lo, min(hi, ends[si - 1] + delta_f))
                        if new_end != ends[si - 1]:
                            changes.append({"action": "shift_cut", "shot_boundary": si, "from_frame": ends[si - 1], "to_frame": new_end})
                            ends[si - 1] = new_end

            elif act == "strengthen_visual" or what == "flat_hierarchy":
                mom = p.get("moment") or {}
                si = _match_shot_idx(int(p["frame"]), mom.get("name"), allow_first=True)
                if si is not None:
                    cur_fx = str(shots[si].get("fx") or "none").lower()
                    new_fx = "punch" if cur_fx == "flash" else "flash"
                    shots[si]["fx"] = new_fx
                    shots[si]["weight"] = max(2, int(shots[si].get("weight", 2)))
                    changes.append({"action": "boost_visual", "shot": si, "fx": new_fx})

            elif act == "add_moment" or what == "missed":
                tgt_f = int(fix.get("target_frame") or p.get("frame") or 0)
                min_half = max(5, int(round(0.25 * fps)))
                for i, (sf, ef) in enumerate(bounds):
                    if sf + min_half <= tgt_f <= ef - min_half:
                        split_targets.append((i, tgt_f))
                        break

            elif act == "widen_or_mark_tick" or what == "crowded":
                si = _match_shot_idx(int(p["frame"]))
                if si is not None and si > 0 and len(shots) - len(drop_indices) > 1:
                    drop_indices.add(si - 1)
                    changes.append({"action": "drop_crowded", "shot": si - 1})

        if drop_indices:
            new_shots = []
            new_ends = []
            for i, (s, ef) in enumerate(zip(shots, ends)):
                if i in drop_indices:
                    continue
                new_shots.append(s)
                new_ends.append(ef)
            patched["shots"] = new_shots
            ends = new_ends
        elif split_targets:
            # Split long shots across missed tier-1 structural hits (in reverse order so indices hold)
            seen_split_frames: set[int] = set()
            all_srcs = [s["src"] for s in shots if s.get("src")]
            for i, tgt_f in sorted(split_targets, key=lambda x: -x[1]):
                if tgt_f in seen_split_frames or i >= len(shots):
                    continue
                prev_sf = ends[i - 1] if i > 0 else 0
                cur_ef = ends[i]
                min_half = max(5, int(round(0.25 * fps)))
                if not (prev_sf + min_half <= tgt_f <= cur_ef - min_half):
                    continue
                seen_split_frames.add(tgt_f)
                orig = shots[i]
                s_b = copy.deepcopy(orig)
                s_b.pop("align_source_t", None)
                s_b.pop("align_video_t", None)
                alt_src = next((cand for cand in all_srcs if cand != orig.get("src")), None)
                if alt_src is not None:
                    s_b["src"] = alt_src
                    s_b["in"] = 0.0
                else:
                    s_b["in"] = round(float(orig.get("in", orig.get("start", 0.0))) + max(0.5, (tgt_f - prev_sf) / fps), 4)
                    s_b["loop"] = True
                s_b["fx"] = "flash"
                s_b["weight"] = 2
                s_b["name"] = f"{orig.get('name') or 'drop'} (hit)"
                shots.insert(i + 1, s_b)
                ends.insert(i, tgt_f)
                changes.append({"action": "split_missed", "shot": i, "at_frame": tgt_f})

        _apply_shot_bounds(patched["shots"], ends, fps, base_dir)

        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(patched, ensure_ascii=False, indent=2), encoding="utf-8")

        if render_out is None:
            break

        rendered_path = str(render_out)
        if eff_plan_out is None:
            eff_plan_out = str(Path(render_out).with_suffix(".repaired.plan.json"))
        assemble_mod.assemble(
            patched, render_out,
            music=music_path,
            plan_out=eff_plan_out,
            base_dir=base_dir,
            speech=speech_arg,
            draft=draft,
        )
        rep, _, _ = check_mod.run(
            render_out, eff_plan_out,
            music=music_path,
            music_offset=float(patched.get("music_offset", 0.0)),
            fps=fps,
            perceptual=perceptual,
            speech=speech_arg,
        )
        after_problems = int(rep["summary"]["problems"])
        if after_problems == 0 or r_idx + 1 >= max_rounds:
            break

    if render_out is None:
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(patched, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "mode": "shots",
        "out": str(out_path),
        "changes": changes,
        "rounds": rounds_run,
        "before_problems": before_problems,
        "after_problems": after_problems,
        "rendered": rendered_path,
        "plan_out": eff_plan_out if rendered_path else None,
        "clean": after_problems == 0 if rendered_path else None,
    }


def format_repair(res: dict) -> str:
    n = len(res["changes"])
    if res["mode"] == "plan":
        return tr(
            f"repaired plan -> {res['out']} ({n} changes; problems {res['before_problems']} -> {res['after_problems']})",
            f"已修复计划 -> {res['out']}（修改 {n} 处；问题数 {res['before_problems']} -> {res['after_problems']}）",
        )
    if res["rendered"]:
        return tr(
            f"repaired shots -> {res['out']} and re-rendered {res['rendered']} ({n} changes, {res['rounds']} round(s); problems {res['before_problems']} -> {res['after_problems']})",
            f"已修复分镜 -> {res['out']} 并重渲染 {res['rendered']}（修改 {n} 处，{res['rounds']} 轮；问题数 {res['before_problems']} -> {res['after_problems']}）",
        )
    return tr(
        f"repaired shots -> {res['out']} ({n} changes from {res['before_problems']} reported problems)",
        f"已修复分镜 -> {res['out']}（依据 {res['before_problems']} 个问题修改了 {n} 处）",
    )
