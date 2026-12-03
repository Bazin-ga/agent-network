# Using the network

This repository contains the network only. It does **not** include the task interfaces for ARC-AGI-3, AlgoTune or ProgramBench, the launch scripts, or any run data. To use the network on your own task, write a task interface as described below and a launcher that starts the agents.

## Requirements

- Python 3 with numpy (we ran Python 3.12).
- [CORAL](https://github.com/Human-Agent-Society/CORAL) and [Claude Code](https://docs.claude.com/en/docs/claude-code). Each agent is one Claude Code session in its own worktree.
- A model endpoint that Claude Code can use. We used DeepSeek V4.1 Flash; Claude Code needs an Anthropic-compatible API, so an OpenAI-compatible endpoint needs a translating proxy.
- An embedding service (see below), or `--embed none`.

## Start netd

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

## What netd reads and writes under RUN

| Path | Who writes it | What |
|---|---|---|
| `kb/net/secret` | you | key for the agents' `net` tokens |
| `kb/net/events.jsonl`, `state.pkl`, `files/` | netd | event log, state, attachments |
| `kb/net/STOP` | netd | written when the network decides to stop (mechanism 13 in [MECHANISMS.md](MECHANISMS.md)) |
| `kb/ctxrot/<agent>/mark` | netd | a fresh-session mark for the launcher (mechanism 14 in [MECHANISMS.md](MECHANISMS.md)) |
| `gw/port`, `gw/secret` | task interface | where it listens, and its admin and token key |
| `gw/pushes.jsonl` | task interface (optional) | one JSON line `{"agent", "t"}` per push it accepted; counts as activity |
| `open/shared/` | agents | the public area, mounted in each sandbox at `/run/coral/open/shared/` |
| `results/…/agents/<agent>/` | CORAL | worktrees with `.coral_agent_id` and transcripts in `.claude-home/projects/`, read for liveness and corrections |

## How agents use net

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

## What the launcher does

The launcher is not part of this repository. Ours did the following, and yours will need to do the same:

1. **Gate.** Before starting an agent's session, `POST /gate` to netd with the agent's `X-Net-Agent` and `X-Net-Token` headers, and start the session only when the reply has `"ok": true`. A dormant agent is woken the same way.
2. **Prompts.** Add `prompt.md` to the agent's CORAL instructions, with `{AGENT}` and `{N}` replaced by the agent's id and the number of slots. Use `reflect.md` as the checkpoint after each eval and `pivot.md` when recent evals did not raise the team's score.
3. **Inbox hook.** Register `net inbox --hook` as a Claude Code `PostToolUse` hook. It prints the unread inbox as `additionalContext`, stays silent in sub-agents and when there is no news, and gives up after 3 seconds.
4. **Pass-through.** Point the agents' task tool at netd's `--gw-proxy-port` and not at the task interface directly. That is where deliveries without a claim are refused.
5. **Fresh sessions.** Watch `RUN/kb/ctxrot/<agent>/mark` (`{seq, t, item, via, tokens, gap_s, rotate}`). When `rotate` is true and the session is past `tokens`, close it and continue in a fresh session from a handoff note. Report to `POST /ctx` with `{"op": "measure", "seq", "decision": "rotate|below|gap|fresh|released", "ctx"}` and `{"op": "fresh", "seq", "item"}`.
6. **Sandbox.** Mount the open workspace at `/run/coral/open/` (`agents/<name>/`, `notes/<name>/`, `logs/`, `shared/`) as `prompt.md` describes: readable by all, `shared/` writable by all.
7. **Stop.** End the run when `RUN/kb/net/STOP` appears.

## The task interface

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

## The embedding service

`--embed URL` points at a service with one endpoint: `POST URL/embed` with `{"texts": ["...", ...]}`, returning `{"vecs": [[...], ...]}`, one vector per text, in order. Any sentence-embedding model works. netd sends every uncached text in one request, so the service must return all the vectors. With `--embed none` every similarity is 0, search falls back to word overlap, and related pushes and the neighbourhood do nothing.

We used [BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3) through sentence-transformers on CPU, with `max_seq_length` 512.

## Tests

With numpy installed, from the repository root (8 tests):

```
python3 -I netr/tests/test_netr.py
```


[← Back to README](../README.md)
