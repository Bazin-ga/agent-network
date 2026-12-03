<p align="center">
  <img src="docs/assets/banner.png" alt="Thirty-two agents linked in a network around the question: what happens when AI agents work with no manager?" width="100%">
</p>

<h1 align="center">A network without a manager</h1>

<p align="center">
  A coordination layer that lets a few to a few dozen Claude Code agents split one task,<br>
  claim the pieces and keep each other informed, with nobody in charge.
</p>

<p align="center">
  <b>English</b> · <a href="README.zh.md">简体中文</a> · <a href="README.ja.md">日本語</a>
</p>

<p align="center">
  <a href="https://zefancai.com/en/blog/agent-network/"><img src="https://img.shields.io/badge/blog-read_the_post-2a78d6" alt="Blog post"></a>
  <a href="https://x.com/LinDingshe59145"><img src="https://img.shields.io/badge/X-@LinDingshe59145-1d1d1b" alt="X"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache_2.0-8b8a85" alt="License: Apache 2.0"></a>
</p>

---

## Results at a glance

- **Sixteen agents, no manager, pandoc rewritten from scratch in six hours:** 55% of its hidden tests passed, 18 points above the best single agent we ran. Thirty-two agents reached 69% and were still climbing.
- **Ahead at every hour, not only at the end:** on four of the five hardest ProgramBench tasks, 16 agents lead the best single agent from the first hour on.
- **Doubling the team keeps paying off:** in nine of ten doublings (4 → 8 → 16 → 32), the larger network matched the smaller one's six-hour score 1.7 to 4 times sooner, on at most a quarter more tokens.
- **ARC-AGI-3:** 32 agents score 51.8 at two hours; one agent in the same harness scores 9.8.

Every agent runs one model, **DeepSeek V4.1 Flash**.

<p align="center"><img src="docs/assets/pandoc-scaling.png" alt="pandoc hidden-test pass rate over six hours: 4, 8, 16 and 32 agents end at 40.7%, 47.9%, 55.3% and 68.9%; five single-agent runs end between 26% and 37%" width="88%"></p>

<p align="center"><img src="docs/assets/hour6-four-tasks.png" alt="After six hours, 16 agents vs the best single agent: pandoc 55.3 vs 36.9, gromacs 33.3 vs 16.4, php-src 43.7 vs 32.1, FFmpeg 21.3 vs 12.5" width="80%"></p>

<sub>One run per team size. The fifth ProgramBench task, ctags, is the exception, and the post explains why. The ARC-AGI-3 result comes from an earlier version of the network, kept under the tag <code>arc-algotune-results</code>. See <a href="docs/VERSIONS.md">docs/VERSIONS.md</a> for which runs used which version.</sub>

## How it works

<p align="center"><img src="docs/assets/how-board.png" alt="Left: a manager splits, assigns and merges. Right: agents pick and claim items from one shared board; a finding is pushed to another agent; a rotating planner seat opens new items." width="88%"></p>

Every agent is a separate Claude Code session in its own git worktree. Agents call `net` at three moments: **after delivering something, after learning something, and when choosing what to do next**. Each call shows the agent only the part of the shared state that concerns it. The agent decides; the network never decides for it.

<p align="center"><img src="docs/assets/how-item.png" alt="The life of an item: it comes from the task, the opening plan, the planner seat or a request; goes on the board; is dealt, claimed and delivered; lapses back to the board after 20 quiet minutes; a can't-be-done claim stays as a hypothesis. Findings are pushed to agents working nearby." width="88%"></p>

The ideas that carry most of the weight:

- 📋 **One shared board, one holder per item.** Claim first. A claim lapses 20 minutes after the holder goes quiet, and the handoff notes stay with the item.
- ✅ **Deliveries are gated by the task.** For a program, a delivery counts only if it merges into main and the program still builds and runs.
- 📨 **Findings are pushed, not pulled.** Anything learned becomes one line, appended to the next tool result of the agents whose work is closest. A correction reaches everyone who used the finding.
- ❓ **"Can't be done" is a hypothesis.** It never closes an item until another agent's evidence confirms it.
- 🔄 **A rotating planner seat when the score is hidden.** One agent at a time steps back, compares the reference program with the current build, and opens items for the gaps.
- 👀 **Everything is open.** Any agent can read any other's code, notes and full transcript.
- 🧩 **No task names in the network code.** A task describes itself through a small HTTP interface: what there is to do, when a delivery counts, and whether agents can see the score.

All fifteen mechanisms, the code map and the ablation switches: **[docs/MECHANISMS.md](docs/MECHANISMS.md)**.

## Quick start

You need Python 3 with numpy, [CORAL](https://github.com/Human-Agent-Society/CORAL), [Claude Code](https://docs.claude.com/en/docs/claude-code) and a model endpoint Claude Code can use.

```bash
python3 -I netr/netd.py --home RUN --name NAME --count 16 --port PORT --embed none
python3 -I netr/tests/test_netr.py        # 8 unit tests against a mock task
```

This repository contains the network only. To run it on your own task you write a task interface and a launcher. Step-by-step instructions: **[docs/USAGE.md](docs/USAGE.md)**.

## What's inside

| Path | What |
|---|---|
| [`netr/`](netr) | the coordination service `netd`, the agents' `net` tool, and the prompts (about 2,500 lines of Python) |
| [`openidx.py`](openidx.py), [`opensbx.py`](opensbx.py) | who read or used which shared file; sandboxing for the opening plan |
| [`docs/`](docs) | [usage](docs/USAGE.md) · [mechanisms](docs/MECHANISMS.md) · [versions and limits](docs/VERSIONS.md) |

## This is early work

So far we have tried the network with one model, DeepSeek V4.1 Flash, on three kinds of task (ARC-AGI-3, AlgoTune and ProgramBench), with at most 32 agents and for at most six hours, one run per team size. Its clearest weakness is a regression that nobody notices.

**If you run it at a larger scale, on other tasks or with other models, please open an issue, whatever the result.**

## Citation

```bibtex
@misc{lin2026network,
  title        = {A network without a manager},
  author       = {Lin, Dingsheng and Cai, Zefan},
  year         = {2026},
  howpublished = {https://zefancai.com/en/blog/agent-network/}
}
```

## License

Apache License 2.0. See [LICENSE](LICENSE).
