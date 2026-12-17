# Versions and limits

## Versions

- **`main`**: the slimmed implementation. It produced the ProgramBench results in the post, except the 16-agent FFmpeg and ctags runs, which used the implementation from before slimming (the pandoc 16-agent result in the post is the mean of three runs on `main`; an earlier pre-slimming run scored 55.3%). The two make the same coordination decisions: replayed against the full log of the earlier 16-agent FFmpeg run, `main` reached the same verdict on every delivery (613 of 613), every dispatch (107 of 107) and every planner-seat round (37 of 37). The prompts were rewritten.
- **tag `arc-algotune-results`**: the earlier version behind the ARC-AGI-3 and AlgoTune results. Broadly the same mechanisms, but without the push inbox, and with a few mechanisms later removed (queued hand-offs, splits, reviewer roles, a tool library). It is archived exactly as it ran, uncleaned: the package is `net11/` (its modules, `net11/bin/net11`, `net11/prompts/` with the role prompt `net12.md` and the two heartbeat texts, `net11/tests/`), with `openidx.py`, `opensbx.py` and `archs-net12.py` (the run configuration's entry) at the root. Comments still carry internal version names and paths, and some tests need launcher files that are not included. Both results used this same code.
- Since the runs, two things in `main` were made task-neutral: the default of `--tool-deny-regex` (now empty; the pattern above was the default during the runs) and one sentence the planner seat reads, which said `(a fresh clone, ./compile.sh)` and now says `(a fresh clone, built as the task's tips say)`. Comments were cleaned of internal names, and a few unused lines were removed.

## What we tried, and limits

We have run the network only with DeepSeek V4.1 Flash, on three kinds of task (ARC-AGI-3, AlgoTune, ProgramBench), with at most 32 agents and for at most six hours. Every agent ran the same model.

The clearest weakness is a regression nobody notices: each agent tests its own piece, and a delivery is checked only by whatever the task interface checks. See the post for the evidence on each mechanism; for most of them it is thin.

If you run it at a larger scale, on other tasks or with other models, please open an issue, whatever the result.


[← Back to README](../README.md)
