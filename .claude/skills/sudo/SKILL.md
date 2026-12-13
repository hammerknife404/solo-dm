---
name: sudo
description: >
  DM-level override console for the D&D Solo DM Engine. Trigger only on an
  explicit /sudo command — never the bare word "sudo" in dialogue, narration,
  or an inline sudo: override.
---

# /sudo -- override console

Same authority as an inline `sudo:` override, with discipline: every change
is classified, applied to the live file, logged, and shown. **No silent
edits.** Class policy, hard limits, and the cascade check:
`override-policy.md` (read it before any Class 2+ change).

Routine play is not sudo: damage, slots, items, time, combat → `state`.

## Grammar

```
/sudo <verb> <path> [value] [--reason "..."]
```

Verbs: `show` `set` `add` `sub` `append` `remove` `correct` `log` `revert`
`explain` `horizon` (and natural language, normalized to one of these --
echo the normalized command).

Paths are dotted; list entries by `[ordinal]`, `[Name]` (matches
name/item/pool_id/id/title/label, or a string entry), or `[field=value]`:

```
character.hp_current                 npcs[Old Hesk].disposition
character.spell_slots.1.current      character.inventory[arrows].qty
character.conditions[prone]          character.advancement.ladder[level=6].trigger
```

Schema names only: slots are `current`/`max`; character items are named by
`item` (NPC inventories are free-form).

## Procedure

1. `python3 scripts/sudo_tool.py read live_<slug>.json PATH` -- the audit `old`.
2. `python3 scripts/sudo_tool.py classify live_<slug>.json PATH [--retcon --at TS]`
   -- exit code = class.
3. By class:
   - **1** apply.
   - **2** state the blast radius in one line, get one explicit yes, apply
     with `--yes`, then /checkpoint.
   - **3** refuse; `explain` prints a reconciliation plan. No flag overrides it.
4. Apply:

   ```bash
   python3 scripts/sudo_tool.py set live_<slug>.json PATH --value JSON --reason "..." [--yes]
   python3 scripts/sudo_tool.py set live_<slug>.json PATH --op add|sub --value N
   python3 scripts/sudo_tool.py set live_<slug>.json PATH --op append --value JSON
   python3 scripts/sudo_tool.py set live_<slug>.json PATH[entry] --op remove
   python3 scripts/sudo_tool.py correct live_<slug>.json PATH --value JSON --reason "PDF misread"
   python3 scripts/sudo_tool.py revert live_<slug>.json [--yes]
   ```

   `set` logs to `sudo_overrides`; `correct` (clerical fix, not a retcon) logs
   to `state_corrections`. A key that doesn't exist yet needs `--create`
   (typo guard). Writes touch only the live file; the revision never changes
   here.

   **HP follows CON.** A write that changes HP per level (CON modifier or
   `hp_bonus_per_level`) is refused (14) until `--hp` decides; never adjust
   `hp_max` by hand for it:
   - `--hp recompute`: a real change (tome, curse, Tough taken). hp_max moves
     by delta x level; damage taken carries.
   - `--hp keep`: the old value was mis-entered and hp_max is already right.

   `revert` replays the choice in reverse. To audit `hp_max` itself:
   `levelup_tool.py hp LEDGER`.
5. Print the receipt, then the Expanded state display with `Recent Override:`.
6. No in-game time passes and no NPC reacts; an override is out of character.

`revert` undoes the most recent override only if the value is still what that
override wrote, and appends a reversing entry; it never deletes history.

## Exit codes

`classify`: 0-3 = class. Otherwise 0 applied · 10 usage / not the live file /
no open session · 11 path not found (shows nearest parent and keys; never
guess) · 12 type conflict · 13 validation (e.g. hp_current > hp_max: raise
hp_max first) · 14 refused (Class 3, Class 2 without `--yes`, procedure-owned
path, stale revert, history truncation, pool rewrite, a CON change without
`--hp`).

## Receipt

```text
=== SUDO OVERRIDE ===
OVERRIDE CLASS: 1 (local)
PATH: character.hp_current
OLD:  11
NEW:  22
REASON: missed potion of healing last encounter
CASCADE: none
LOGGED: sudo_overrides[+1] | ledger_revision unchanged (3) | live, not yet saved
=====================
```
