# A network without a manager

A coordination layer that lets a few to a few dozen Claude Code agents split one task, claim pieces of it and keep each other informed, with nobody in charge.

Blog post: [A network without a manager](BLOG_URL) · [中文说明](README.zh.md)

## What it is

The network is a small coordination service, `netd`, and a command-line tool, `net`. Every agent is a separate Claude Code session in its own git worktree; the runtime comes from [CORAL](https://github.com/Human-Agent-Society/CORAL) ([arXiv 2604.01658](https://arxiv.org/abs/2604.01658)). This repository adds the layer on top: the service, the tool and the prompts.

There is no manager and there are no fixed roles. Agents call `net` at three moments: after delivering something, after learning something, and when choosing what to do next. Each call shows the agent the part of the shared state that concerns it: the item it holds, the free items closest to its work, news meant for it. The agent then decides. The network never decides for it.

The network code names no task. A task describes itself through a small HTTP interface (what there is to do, when a delivery counts, whether agents can see the score), and the network adapts its behaviour to that description.

## Mechanisms

Fifteen mechanisms, one line each. The prompt describes exactly these.

1. **Open workspace.** Every agent can read every other agent's worktree, notes and full transcript; it writes only its own worktree, its notes and a shared public area.
2. **Task interface.** A task tells the network what there is to do, when a delivery counts, and whether agents can see the score. Nothing else about the task reaches the network code.
3. **Findings.** One post type: one sentence of at most 120 characters, key point first, with evidence. A tool others can reuse is a finding with its file attached.
4. **Push to the next tool result.** What concerns an agent (a correction, an answer, a finding close to its work, a request naming it) is appended to its next tool result through a Claude Code hook.
5. **Corrections.** A finding that refutes another reaches its author, everyone who cited it, and everyone who read, ran or copied its linked public files.
6. **"Impossible" is a hypothesis.** A statement that something cannot be done stays unverified until another agent's evidence confirms it. Until then it closes nothing and is not offered as a lead.
7. **Shared board.** Everything to do is an item: a sub-goal the task gives, a part of the opening plan, an item the planner seat opened, or someone's request. Each item has a file that passes to its next holder.
8. **Opening plan.** When a task arrives as one big goal, three agents plan independently and cannot see each other's plans while the rest wait. On a hidden score each planner first lists the 20 things users most often do with the program. The last planner merges the plans; the parts become items, tiered by their share of the task.
9. **One owner per item.** An agent claims an item before working on it. An item has one holder and an agent holds one item. The claim lapses 20 minutes after the holder's last real tool call. A delivery from anyone without the claim is refused.
10. **Dealing.** An agent that holds nothing is dealt the first free item. On a hidden score that means the highest tier first. On a visible score it means the items dealt to the fewest others, weighted by their remaining value.
11. **Move on when stuck** (visible score only). Once an agent's effort on an item without progress exceeds the run's own typical time to progress (its 75th percentile, clamped to 8–30 minutes), the network offers an untried item. Staying takes a reason (`net keep`).
12. **Planner seat** (hidden score only). One agent at a time steps back. It runs the program's common uses on the reference and on the current build, opens, splits, tiers and folds items, and assigns someone to test open hypotheses. Then it returns to ordinary work and the seat rotates.
13. **Dormancy and stop.** The network compares agents online with useful slots. Idle agents beyond that are invited to sleep and are woken when work appears. When every agent has been asleep with nothing to do for 20 minutes, the run stops.
14. **Fresh session with handoff.** When an agent starts on an item it never held and its session is past 200,000 tokens, it continues in a fresh session from a handoff note.
15. **Semantic neighbourhood.** Each agent has a position computed from its current work. Its view and its searches list the nearest agents and findings first.

## Repository layout

```
netr/                    Python package: the coordination service
  netd.py                entry point: arguments, startup, background loop
  core.py                constants (core.C), state, event log, HTTP server, command dispatch, ablation switches
  gateway.py             the task interface client and the pass-through proxy for the agents' task requests (2)
  embed.py               client for the embedding service
  info.py                findings, search, attachments, corrections, hypotheses (3, 5, 6)
  inbox.py               the push inbox and "related" news (4)
  semantic.py            positions and neighbourhoods (15)
  board.py               items, claims, item files, sub-goal leases, delivery gating (7, 9)
  live.py                liveness from real tool calls in the transcripts (part of 9)
  deal.py                dealing, the gate, dormancy and stop (10, 13)
  effort.py              move on when stuck (11)
  plan.py                the opening plan (8)
  seat.py                the planner seat (12)
  ctx.py                 marks for fresh sessions, and the launcher's /ctx reports (14)
  view.py                `net view` and `net help`
  prompt.py              renders the agents' texts for an ablation
  bin/net                the agents' command-line tool (standard library only)
  prompt.md              the agent's role and protocol, added to its CORAL instructions
  reflect.md             checkpoint text after each eval
  pivot.md               text when recent evals did not raise the team's score
  {prompt,reflect,pivot}-{nosem,noseat,L4,L3}.md   generated texts for the ablations below
  tests/                 unit tests with a mock task interface (harness.py, test_netr.py)
openidx.py               who read, ran, copied or wrote which public-area file, from the agents' transcripts (imported by info.py)
opensbx.py               sandbox helper: hides the planners' material from each other during the opening plan (called by plan.py and the launcher)
```

`openidx.py` and `opensbx.py` sit next to `netr/`, as they did in our runs. `opensbx.py` works on bwrap sandboxes; without it the opening plan still runs, but planners are only told not to read each other's material (each failed attempt is logged as `blind_mask ok=false`).

About 2,500 lines of Python in `netr/` (plus about 430 in the two helpers); the main prompt is 7.0 KB.

## Using it

This repository contains the network only. It does **not** include the task interfaces for ARC-AGI-3, AlgoTune or ProgramBench, the launch scripts, or any run data. To use the network on your own task, write a task interface as described below and a launcher that starts the agents.

### Requirements

- Python 3 with numpy (we ran Python 3.12).
- [CORAL](https://github.com/Human-Agent-Society/CORAL) and [Claude Code](https://docs.claude.com/en/docs/claude-code). Each agent is one Claude Code session in its own worktree.
- A model endpoint that Claude Code can use. We used DeepSeek V4.1 Flash; Claude Code needs an Anthropic-compatible API, so an OpenAI-compatible endpoint needs a translating proxy.
- An embedding service (see below), or `--embed none`.

### Start netd

The run has a home directory `RUN`. Before starting, create `RUN/kb/net/secret`, the key for agent tokens. If the task has an interface, also create `RUN/gw/port` and `RUN/gw/secret`; without them netd runs with no sub-goals.

```
python3 -I netr/netd.py --home RUN --name NAME --count 16 --port PORT \
    --embed http://127.0.0.1:EMBED_PORT --gw-proxy-port PROXY_PORT [--direction max|min] [--set key=value ...]
```

| Argument | Meaning |
|---|---|
| `--home` | the run's home directory (layout below) |
| `--name` | the run's name, used to find CORAL's results directory |
| `--count` | the number of agent slots |
| `--port` | netd listens on `127.0.0.1:PORT` |
| `--embed` | base URL of the embedding service, or `none` |
| `--gw-proxy-port` | port of the pass-through for the agents' task requests (0: off) |
| `--direction` | whether a higher (`max`) or lower (`min`) metric is better; no decision depends on it at present |
| `--tool-deny-regex` | attachments matching this regex are refused as solutions, not tools. Empty by default; in our runs it was `class\s+KernelBuilder\|^def\s+play\s*\(` (a full ARC-AGI-3 game solver, or a kernel for an earlier optimisation task) |
| `--set key=value` | override one constant of `core.C` (JSON value), including the ablation switches |

netd keeps its state in `RUN/kb/net/state.pkl` and resumes from it after a restart. Every decision goes to `RUN/kb/net/events.jsonl`.

### What netd reads and writes under RUN

| Path | Who writes it | What |
|---|---|---|
| `kb/net/secret` | you | key for the agents' `net` tokens |
| `kb/net/events.jsonl`, `state.pkl`, `files/` | netd | event log, state, attachments |
| `kb/net/STOP` | netd | written when the network decides to stop (mechanism 13) |
| `kb/ctxrot/<agent>/mark` | netd | a fresh-session mark for the launcher (mechanism 14) |
| `gw/port`, `gw/secret` | task interface | where it listens, and its admin and token key |
| `gw/pushes.jsonl` | task interface (optional) | one JSON line `{"agent", "t"}` per push it accepted; counts as activity |
| `open/shared/` | agents | the public area, mounted in each sandbox at `/run/coral/open/shared/` |
| `results/…/agents/<agent>/` | CORAL | worktrees with `.coral_agent_id` and transcripts in `.claude-home/projects/`, read for liveness and corrections |

TODO: confirm the exact `results/` layout netd expects (`live.py` globs `results/*/*/*/agents/*/.coral_agent_id`; `board.run_dir` uses `results/<name>/kb-<name>/latest`) and describe it in CORAL's terms.

### How agents use net

Each agent session needs three environment variables:

- `NET_URL`: `http://127.0.0.1:PORT/`
- `NET_AGENT`: the agent's id
- `NET_TOKEN`: hex HMAC-SHA256 of the agent id under `kb/net/secret`

```
python3 -c 'import hmac,hashlib,sys; print(hmac.new(open(sys.argv[1]).read().strip().encode(), sys.argv[2].encode(), hashlib.sha256).hexdigest())' RUN/kb/net/secret AGENT_ID
```

`net help` prints the commands. The main ones:

| Command | What it does |
|---|---|
| `net view` | the agent's digest: what it does and holds, items for it, sub-goals, network size, neighbours |
| `net doing "<line>"` | what it is doing now (sets its position in the neighbourhood) |
| `net claim "<text>"` | claim in one step: an open item with that text or `#id`, or a new item |
| `net take <id>` / `net drop <id>` | take a free item or sub-goal / give it back |
| `net release <sub> "<note>"` | give back a sub-goal with a handoff note |
| `net file <sub> [--set "<text>"]` | read or rewrite an item's file |
| `net post finding "<summary>"` | post a finding; options `--detail`, `--attach FILE`, `--files`, `--uses`, `--resolves`, `--refutes <id> --attempt <hash>`, `--sub` |
| `net search "<words>" [--all]`, `net show <id> [--full]`, `net get <id>` | find and read posts and items, fetch attachments |
| `net ask "<task>" --done "<check>"`, `net asks`, `net close <id> "<why>"` | ask for work, list live items, withdraw an ask |
| `net keep <item> "<reason>"` | stay on an item when the network says LEASE DUE |
| `net plan [--file plan.json]` | the opening plan; planners send theirs |
| `net inbox` | unread news |
| `net sleep ["<note>"]` | go dormant, then end the turn |
| `net ledger`, `net mark …`, `net report …`, `net object …` | the planner seat, and reports or objections to it |

### What the launcher does

The launcher is not part of this repository. Ours did the following, and yours will need to do the same:

1. **Gate.** Before starting an agent's session, `POST /gate` to netd with the agent's `X-Net-Agent` and `X-Net-Token` headers, and start the session only when the reply has `"ok": true`. A dormant agent is woken the same way.
2. **Prompts.** Add `prompt.md` to the agent's CORAL instructions, with `{AGENT}` and `{N}` replaced by the agent's id and the number of slots. Use `reflect.md` as the checkpoint after each eval and `pivot.md` when recent evals did not raise the team's score. TODO: name the CORAL heartbeat settings these map to.
3. **Inbox hook.** Register `net inbox --hook` as a Claude Code `PostToolUse` hook. It prints the unread inbox as `additionalContext`, stays silent in sub-agents and when there is no news, and gives up after 3 seconds.
4. **Pass-through.** Point the agents' task tool at netd's `--gw-proxy-port` and not at the task interface directly. That is where deliveries without a claim are refused.
5. **Fresh sessions.** Watch `RUN/kb/ctxrot/<agent>/mark` (`{seq, t, item, via, tokens, gap_s, rotate}`). When `rotate` is true and the session is past `tokens`, close it and continue in a fresh session from a handoff note. Report to `POST /ctx` with `{"op": "measure", "seq", "decision": "rotate|below|gap|fresh|released", "ctx"}` and `{"op": "fresh", "seq", "item"}`.
6. **Sandbox.** Mount the open workspace at `/run/coral/open/` (`agents/<name>/`, `notes/<name>/`, `logs/`, `shared/`) as `prompt.md` describes: readable by all, `shared/` writable by all.
7. **Stop.** End the run when `RUN/kb/net/STOP` appears.

### The task interface

A task tells the network three things. The interface is an HTTP service on `127.0.0.1` at the port in `RUN/gw/port`.

| What the task tells the network | Where it lives |
|---|---|
| **What there is to do** | the item list in `GET /state`. One item = one big goal (the network runs the opening plan and makes parts); several items = ready-made sub-goals, dealt directly |
| **When a delivery counts** | the reply to a `submit`: `correct` means accepted. Who may deliver: by default the item's exclusive holder; `"exclusive": false` lets netd keep the lease table; `"delivery": "merge"` means the interface gates every delivery itself (for example, applies cleanly to main and still builds), and only an agent holding a board item on that goal may deliver |
| **Whether agents can see the score** | `"judge": "hidden"` on an item or for the whole interface. Hidden: opening uses, tiers, planner seat, no move-on-when-stuck. Visible: move-on-when-stuck and value-weighted dealing |

**`GET /state`** (header `X-Admin: <RUN/gw/secret>`) returns:

```json
{
  "interface": {
    "items": "games", "item": "game", "progress": "levels", "progress_max": "win_levels",
    "holder": "pilot", "metric": "speedup", "unit": "x",
    "done": ["WIN", "CLOSED"], "sep": "-",
    "judge": "hidden", "delivery": "merge"
  },
  "games": [
    {"game": "g1", "state": "OPEN", "value": 1.0, "pilot": null, "levels": 0, "win_levels": 5,
     "tags": ["..."], "handoff_note": ""}
  ]
}
```

- `interface` maps the network's neutral names (`items`, `item`, `progress`, `progress_max`, `holder`, `metric`) to the interface's own words; translation happens only in `gateway.py`. It also gives `unit`, `done` (terminal states, default `["DONE"]`), `sep` (separator for sub-item ids such as `g1-3`), and interface-wide defaults for `judge` and `delivery`.
- Each item: id, `state`, `value` (remaining value in 0..1, default 1; 0 counts as done), holder, progress, progress_max, `tags`, `handoff_note`; optionally `judge`, `delivery`, `exclusive`, and `lease_until` if the interface keeps leases itself.

**`POST /api`** (headers `X-Agent`, `X-Token` = hex HMAC-SHA256 of the agent id under `RUN/gw/secret`), body `{"cmd": ..., "<item>": ...}`. The network sends or watches `claim`, `release` (with `note`), `submit`, `act` and `reset`. A `submit` reply carries `correct`, `valid`, `why` or `error`, the new progress, and `infra: true` for an evaluation failure that is not the agent's fault.

**`POST /lease`** (admin; only for interfaces whose items carry `lease_until`): `{"item", "op": "grant|renew|end", "agent", "note"}`.

`tests/harness.py` contains a mock interface with three shapes: exclusive holders (ARC-AGI-3-like), leases kept by the interface (AlgoTune-like), and merge-gated deliveries with a hidden judge (ProgramBench-like).

### The embedding service

`--embed URL` points at a service with one endpoint: `POST URL/embed` with `{"texts": ["...", ...]}`, returning `{"vecs": [[...], ...]}`, one vector per text, in order. Any sentence-embedding model works. netd sends every uncached text in one request, so the service must return all the vectors. With `--embed none` every similarity is 0, search falls back to word overlap, and related pushes and the neighbourhood do nothing.

We used [BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3) through sentence-transformers on CPU, with `max_seq_length` 512.

### Tests

With numpy installed, from the repository root (8 tests):

```
python3 -I netr/tests/test_netr.py
```

## Ablation switches

Six constants in `core.C` switch a mechanism off: `--set <switch>=0`.

| Switch | Turns off |
|---|---|
| `semantic` | the semantic neighbourhood (15): no positions, local boards, neighbours or near findings. Search and related pushes keep their vectors |
| `board` | items, claims, item files, dealing and liveness (7, 9, 10). Deliveries go straight to the interface. Also turns off `plan`, `seat` and `effort` |
| `plan` | the opening plan (8) |
| `seat` | the planner seat (12), and the planners' list of uses that feeds it |
| `effort` | move on when stuck (11) |
| `dormancy` | dormancy (13): the gate releases everyone at once |

`net help`, view headings and the network's replies follow the switches at run time. The prompt files do not: generate them and give the agents those files.

```
python3 -I netr/prompt.py <suffix> <switch>=0 [<switch>=0 ...]    # writes netr/{prompt,reflect,pivot}-<suffix>.md
```

The shipped variants:

| Suffix | Switches |
|---|---|
| `nosem` | `semantic=0` |
| `noseat` | `seat=0` |
| `L4` | `plan=0 seat=0 effort=0 dormancy=0` |
| `L3` | `board=0 plan=0 seat=0 effort=0 dormancy=0` |

The other constants in `core.C` (lease lengths, thresholds, number of planners, the fresh-session token limit) can be set the same way.

## Versions

- **`main`**: the slimmed implementation. It produced the ProgramBench results in the post, except the 16-agent FFmpeg, pandoc and ctags runs, which used the implementation from before slimming. The two make the same coordination decisions: replayed against the full log of the earlier 16-agent FFmpeg run, `main` reached the same verdict on every delivery (613 of 613), every dispatch (107 of 107) and every planner-seat round (37 of 37). The prompts were rewritten.
- **tag `arc-algotune-results`**: the earlier version behind the ARC-AGI-3 and AlgoTune results. Broadly the same mechanisms, but without the push inbox, and with a few mechanisms later removed (queued hand-offs, splits, reviewer roles, a tool library). It is archived exactly as it ran, uncleaned: the package is `net11/` (its modules, `net11/bin/net11`, `net11/prompts/` with the role prompt `net12.md` and the two heartbeat texts, `net11/tests/`), with `openidx.py`, `opensbx.py` and `archs-net12.py` (the run configuration's entry) at the root. Comments still carry internal version names and paths, and some tests need launcher files that are not included. Both results used this same code.
- Since the runs, two things in `main` were made task-neutral: the default of `--tool-deny-regex` (now empty; the pattern above was the default during the runs) and one sentence the planner seat reads, which said `(a fresh clone, ./compile.sh)` and now says `(a fresh clone, built as the task's tips say)`. Comments were cleaned of internal names, and a few unused lines were removed.

TODO: say whether the pre-slimming implementation will be published.

## What we tried, and limits

We have run the network only with DeepSeek V4.1 Flash, on three kinds of task (ARC-AGI-3, AlgoTune, ProgramBench), with at most 32 agents and for at most six hours. Every agent ran the same model.

The clearest weakness is a regression nobody notices: each agent tests its own piece, and a delivery is checked only by whatever the task interface checks. See the post for the evidence on each mechanism; for most of them it is thin.

If you run it at a larger scale, on other tasks or with other models, please open an issue, whatever the result.

## Citation

```bibtex
@misc{lin2026network,
  title        = {A network without a manager},
  author       = {Lin, Dingsheng},
  year         = {2026},
  howpublished = {BLOG_URL},
  note         = {TODO: final BibTeX}
}
```

## License

Apache License 2.0. See [LICENSE](LICENSE).
