# research/ — feedback loop for bass-boost tuning

Isolated experiment harness. Nothing here touches the main pipeline; main
renders keep using `../config.yaml`. Once an experiment wins, copy the
winning boost params into `config.yaml` by hand.

## Files

- `experimental_pipeline.yaml` — current experimental boost params + a
  **notes log** where every iteration is dated.
- `auto_learn.py` — downloads 3 songs × (1 original + 3 bass-boosted
  YouTube uploads), aligns, computes per-band dB deltas, and prints tuning
  suggestions. Writes `analysis/auto_learn_<ts>.json` + `.md`.
- `render_experimental.py` — renders a short preview using params from
  `experimental_pipeline.yaml`. Writes `previews/exp_<ts>.mp4` + `.mp3`.
- `previews/` — short experimental mp4s + boosted-only mp3s. Safe to
  delete at any time.
- `samples/auto_learn/` — downloaded mp3s from the auto-learn fetch.
  Copyrighted; do NOT move into `library/`. Safe to delete after analysis.
- `analysis/auto_learn_*.json` + `.md` — per-run reports.

## Loop

```
1.  python -m research.auto_learn
    -> reads analysis/auto_learn_<ts>.md for tuning suggestions

2.  edit research/experimental_pipeline.yaml
    -> change boost.* or sub_synth_* values
    -> append a notes entry (params_changed, rationale, date)

3.  python -m research.render_experimental
    -> renders a 30s preview to research/previews/exp_<ts>.mp4

4.  listen. decide:
      - better than main pipeline? -> copy winning values into ../config.yaml
      - same or worse?               -> revert changes in experimental yaml
      - ambiguous?                   -> run a different seed song and loop

5.  goto 2 (or 1 if you want fresh data)
```

## What auto_learn cannot tell you

- Whether the result sounds *good*. Deltas point at WHAT reference uploads
  do; taste decides whether you want to do the same.
- Whether a bass-boosted upload is a high-quality reference or a garbage
  re-upload. Hence N=3 per song + median.
- Absolute numbers — YouTube re-encoding loses precision. Treat deltas as
  directional (positive/negative, big/small), not exact.

## Promotion criteria

Only promote experimental params to `../config.yaml` when:
- The render sounds distinctly better on at least 2 different tracks.
- You wrote a notes entry in `experimental_pipeline.yaml` explaining why.
- The new values don't obviously violate the skill at
  `~/.claude/skills/bass-boost-video-production/references/`.
