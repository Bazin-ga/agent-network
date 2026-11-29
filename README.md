# Archived: the network behind the ARC-AGI-3 and AlgoTune results

This tag (`arc-algotune-results`) archives, unmodified, the network code and prompts that produced the ARC-AGI-3 (32 agents, 55.3) and AlgoTune (32 agents, 7.11×) results in the post. Both runs used this same code.

- `net11/`: the coordination package (run configuration `net12`): its modules, the `net` tool `net11/bin/net11`, the prompts in `net11/prompts/` (`net12.md` is the role prompt; `net12_reflect.md` and `net11_pivot.md` are the two heartbeat texts), and `net11/tests/`.
- `openidx.py`, `opensbx.py`: helpers next to the package, as in the runs.
- `archs-net12.py`: the `net12` entry of the run configuration, quoted as it was.

It is kept exactly as it ran: comments still carry internal version names and paths, and some tests need launcher files that are not included. For the current, cleaned implementation, see `main`.

Licensed under the Apache License 2.0 (see `LICENSE`).
