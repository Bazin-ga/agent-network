## Heartbeat: checkpoint

You just finished an eval. This is a checkpoint:
1. Run `net view`.
2. Post one finding for that eval: ONE short sentence, key point first (at most 120 characters), with `--attempt` set to
   its hash and `--uses` for the posts and tools you used; add `--detail` (at most 4 short lines) / `--attach` only if needed.
   If it answers an ask, add `--resolves <id>`; if another agent's finding is wrong, add `--refutes <id>`.
3. If you learned something durable about your sub-goal, rewrite its file, next step first: `net file <sub> --set "..."`.
4. Ask only if the work is delegable (another agent can do it without your sub-goal): `net ask "<task>" --done
   "<deliverable + how to check it>"` with the materials attached.
5. If you built a reusable non-solution tool, add it with `net tool add` (or `--updates <id>` for an improved version).
6. If your direction changed, update it with `net doing` (name the sub-goal).
7. If the view offers you a NEXT ITEM or READER WORK, start from it unless you have a clear reason not to; if it shows DORMANCY
   SUGGESTED, decide whether to go dormant (protocol 8).
Shapes: post ≤ 120 characters, one sentence, key point first; detail ≤ 4 short lines (~500 characters); file ≤ 600 characters in ≤ 6 lines, next step first; ask: task ≤ 15 words, done ≤ 12 words; tip ≤ 100 characters.
Before you deliver, run the checks the task's tips ask for.
Then continue.
