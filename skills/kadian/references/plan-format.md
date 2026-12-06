# Plan format

The plan lists the moments the edit means to put on the music. `kadian check` and `kadian map` compare it with the rendered picture and the music. Any tool can write it.

## JSON

```json
{
  "fps": 30,
  "lead_ms": 33.33,
  "moments": [
    {"t": 4.284, "name": "cut to the street", "kind": "cut", "weight": 2},
    {"frame": 493, "name": "title lands", "kind": "hit"},
    {"t": 9.1, "name": "letter 3 types", "kind": "tick"}
  ]
}
```

A bare list also works: `[4.284, 6.311, {"t": 8.338, "kind": "hit"}]`.

| field | meaning |
|---|---|
| `t` | seconds on the video's clock (0 = first frame) |
| `frame` | instead of `t`: frame number from 0; needs `fps` in the file, `--plan-fps`, or the video's own rate |
| `name` | what happens, in your words; shown in every finding |
| `kind` | `cut`: a hard cut (or `xfade` transition when `transition` is set), must land on that frame. `hit`: something visible happens (flash, element appears, flip, whip); its biggest change should be on that frame. `tick`: a small thing (a letter typing, a blink), checked against the music only. Default `cut`. |
| `weight` | 1 normal, 2 strong, 3 the biggest moments. Strong moments should sit on structural hits. Default 1, ticks 0.5. |
| `lead_ms` | *(top-level optional)* perceptual pre-cut visual lead in ms (e.g. `33.33` = 1 frame at 30 fps); `plan` and `check` compare music hits at `t + lead_ms / 1000`. |
| `style_applied` | *(top-level optional boolean)* emitted by `kadian plan --style STYLE.json` when pacing gaps were transferred from a reference edit. |

## CSV

```csv
t,name,kind,weight
4.284,cut to the street,cut,2
16.446,title lands,hit,
```

`frame` can replace `t` as the first column.

## Keeping the plan honest & pre-checking

Write the plan from the same numbers the edit uses. In code, generate it from the same list that drives the timeline (see [code-rendered video](code-video.md)), so a change in one cannot silently leave the other behind. Validate before rendering with `kadian plan music.wav --check plan.json --perceptual --speech subs.srt --strict` (use `--snap out.json` or `kadian repair` to snap slipped hits, boost flat drops, split missed structural hits, or move mid-word cuts automatically).
