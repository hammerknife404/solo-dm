---
name: startsession
description: >
  Initialize or resume D&D 5e Solo DM Engine play. Use on /startsession or an
  implicit resume-play opener. Finds, verifies, migrates, and reconciles the
  ledger, then builds the live file for this chat.
---

# /startsession

References: `references/ledger-model.md` (lifecycle), `references/persistence.md`
(recovery order), `references/migration.md`.

## 1. Find candidates (model judgment)

Search, in order: the project/repo save `ledger_<slug>.json`; the campaign's
memory record; an uploaded sheet or anchor; an explicit "new campaign" request.

- Several campaigns and the opener names none → ask once. Never pick the first hit.
- A memory record → `python3 scripts/startsession_tool.py extract-record MEMORY.md --out mem.json`
  (verifies header and hash; a truncated copy is refused).
- No ledger and no snapshot → if the player asked for a new campaign, route to
  /importcharacter (`new`; without a sheet, build the character by hand with
  `sheet_source.origin: "manual"`). Otherwise ask: new campaign, or missing
  ledger? Never assume.

## 2. Migrate anything not 2.1.0

```bash
python3 scripts/startsession_tool.py migrate candidate.json --out candidate.json
```

Report every printed line to the player.

## 3. Reconcile (more than one full candidate, or a memory-only recovery)

```bash
python3 scripts/startsession_tool.py reconcile \
  --candidate ledger_<slug>.json:project --candidate mem.json:memory --out selected.json
```

First candidate = primary. No project save at all → add `--no-primary`.
Candidates from different campaigns are refused. Invalid or hash-mismatched
candidates are skipped with the reason printed.

Only a human anchor is newer than every full snapshot → write the fields it
states, in ledger shape, to `anchor.json`, then:

```bash
python3 scripts/startsession_tool.py overlay-anchor stale.json --anchor anchor.json --out selected.json
```

Tell the player the recovery is partial (the tool prints which fields changed).

## 4. Build the live file

```bash
python3 scripts/startsession_tool.py resume selected.json --live live_<slug>.json
```

- Inactive save → opens session N+1, `active`.
- Save left open (chat died) → same session, `interrupted`; say so.
- `pending_recovery_save` → `recovery`; say why (printed).
- An existing open live file newer than the save is **kept** (uncheckpointed
  play); the tool says so. `--discard-live` only if the player wants that lost.

From here on, every state change goes through a tool against `live_<slug>.json`.

## 5. Open the scene

1. Run the state skill's `state_tool.py live_<slug>.json show` → render the
   Expanded state display from it.
2. Recap: provisional `recap_segments` (mid-session save) and resume the exact
   scene, or the last `session_summaries` entry in 2-3 sentences.
3. One short scene re-establishment, then hand control to the player.

Initialization consumes no in-game time and triggers nothing.

## Failure

Nonzero exit = nothing written. Show the exact errors. Never continue from an
invalid ledger, never rebuild state from the transcript, never let a newer file
from another campaign win.
