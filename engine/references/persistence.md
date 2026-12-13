# Persistence and recovery

## Where files live

| | Claude Code (this repo) | claude.ai Project |
|---|---|---|
| Save | `campaigns/<slug>/ledger_<slug>.json` | project knowledge file `ledger_<slug>.json` (user replaces it by hand) |
| Live | `campaigns/<slug>/live_<slug>.json` (survives the chat on disk) | sandbox working dir; gone when the chat ends |
| Memory record | `campaigns/<slug>/memory_<slug>.md` (`--memory-out`) | persistent memory (historically `/areas/dnd-<slug>.md`) |
| After a save | offer `git commit` of the save + memory record | present the file for download; remind the user to replace the project copy |

## Memory record

Checkpoint, endsession, and import merge print (or `--memory-out`) one block:

```
=== CAMPAIGN MEMORY RECORD ===
CAMPAIGN_SLUG / LEDGER_REVISION / LAST_STATE_SAVE / SAVE_TYPE / CONTENT_HASH
--- HUMAN ANCHOR ---          readable index (not a backup)
--- RECOVERY_SNAPSHOT_JSON ---
<complete ledger JSON>        the actual backup; hash-verified on load
=== END CAMPAIGN MEMORY RECORD ===
```

Store it verbatim, one per campaign, replacing the previous one. Never retype
it: `startsession_tool.py extract-record` parses it and refuses a truncated or
altered copy.

## Recovery order at /startsession

1. Collect candidates: project/repo save, `extract-record` output from
   memory, an uploaded file. All must share one `campaign_slug`.
2. `reconcile` (first candidate = project save; `--no-primary` if there is
   none). Highest revision wins, then latest `last_state_save`; a non-primary
   winner is flagged for a recovery save.
3. Only a human anchor newer than every full snapshot: `overlay-anchor` onto
   the newest full ledger, and tell the player the recovery is partial.
4. Nothing valid: report the exact errors. Never rebuild state from the
   transcript, and never treat "no ledger" as "new campaign" without asking.

## Partial failure

Never announce a complete save unless both the save file and the memory record
were written. If one failed, say which protection is missing. Never re-run a
save just because delivery failed -- that bumps the revision twice.
