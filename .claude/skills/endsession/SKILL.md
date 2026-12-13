---
name: endsession
description: >
  Finalize and persist a D&D 5e Solo DM Engine session on /endsession. Appends
  the session summary, closes the session, writes the save plus the memory
  record.
---

# /endsession

Trigger immediately; no confirmation. Reference: `references/persistence.md`.

1. Apply any final state changes through `state_tool` first.
2. Write a 3-5 sentence summary from `pending_session.recap_segments` plus
   events since the last checkpoint: promises, discoveries, consequences,
   where the scene stands. No stat readouts.
3. Run:

   ```bash
   python3 scripts/endsession_tool.py apply live_<slug>.json --out ledger_<slug>.json \
     --summary "<summary>" [--memory-out memory_<slug>.md]
   ```

   Revision +1, `session_end` (or `recovery`), `inactive`, one
   `session_summaries` entry for the current session number, `pending_session`
   cleared; save written, live synced. Refuses if no session is open, so a
   repeated /endsession cannot add a second summary.
4. Store the memory record verbatim, replacing the previous one.
5. Show the HUMAN ANCHOR section in chat.
6. Delivery: Claude Code → offer to commit the save and memory record.
   claude.ai → present the file and state plainly that the project-knowledge
   copy must be replaced by hand before the next session.

## Failure

- Exit 10 "requires an open session": the session already ended; nothing to do.
- Exit 13: nothing written; show the errors.
- Never claim complete success unless the save and the memory record both landed.
