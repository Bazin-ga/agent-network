# Mechanisms, code map and ablation switches

## The fifteen mechanisms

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


[← Back to README](../README.md)
