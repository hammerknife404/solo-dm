---
name: checkpoint
description: >
  Validated mid-session save for the 5e Solo DM Engine. Use on /checkpoint and
  after combat, level-ups, long rests, Class 2 overrides, or big decisions.
  Saves the live file without advancing time.
---

# /checkpoint

A full save, not a diff and not a session end. Reference:
`references/persistence.md`.

1. Write one recap segment: decisions, discoveries, promises, consequences,
   unresolved scene state since the last save. No stat readouts. Fold in any
   `note` entries (the tool prints them).
2. Run:

   ```bash
   python3 scripts/checkpoint_tool.py apply live_<slug>.json --out ledger_<slug>.json \
     --recap "<segment>" [--memory-out memory_<slug>.md]
   ```

   Revision +1, new save_id, `checkpoint` (or `recovery` if flagged),
   `active`, recap appended; writes the save, then syncs the live file. Refuses
   with no open session or a filename that doesn't match the slug.
3. Store the memory record verbatim (printed, or the `--memory-out` file).
4. Deliver the save: Claude Code → offer to commit `ledger_<slug>.json` and
   the memory record; claude.ai → present the file.
5. One-line confirmation, then resume the same scene. No time, no encounter
   check, no NPC moves, no session summary.

```text
Checkpoint saved (revision N). Replace the project ledger only if this chat is lost before /endsession.
```

## Failure

- Exit 13: nothing written; show the errors; the previous save stands.
- File written, memory not stored → say memory recovery is missing.
- Never re-run because delivery failed (double revision bump).
