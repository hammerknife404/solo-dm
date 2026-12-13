# Sudo Console

The DM override console. It only runs on an explicit `/sudo`; the word "sudo"
in dialogue does nothing. Every change is classified, logged, and shown, and
**nothing is silent**.

```
/sudo <verb> <path> [value] [--reason "..."]
```

Verbs: `show` `set` `add` `sub` `append` `remove` `correct` `log` `revert`
`explain` `horizon`.

## Paths

List entries: `[ordinal]`, `[Name]` (matches name / item / pool_id / id /
title / label), or `[field=value]`.

```
character.hp_current                 npcs[Old Hesk].disposition
character.spell_slots.1.current      character.inventory[arrows].qty
character.conditions[prone]          character.advancement.ladder[level=6].trigger
character.hit_dice.pools.d8.current  character.classes[class=Rogue].subclass
```

## Classes

| Class | Covers | Handling |
|---|---|---|
| 0 read | show, explain, horizon, log | answered, no change |
| 1 local | HP, AC, stats, slots, Hit Dice, resources, conditions, items, coin, NPC notes, timed effects | applied and logged |
| 2 wide | time, location, objective, NPC status, quests, clocks, factions, campaign config, class/subclass/species | one-line blast radius, your explicit **yes**, then checkpoint |
| 3 frozen | anything before the last save, edits to history, save metadata, blind-pool values, invented dice | **refused**: `explain` prints a plan instead |

Removing a whole blind pool (e.g. the party left that dungeon) is Class 2:
`/sudo remove blind_pools[crypt]`. Its rolls are discarded, never rewritten;
editing or replacing a pool stays frozen.

## Always refused (procedure-owned)

| Path | Use instead |
|---|---|
| `character.level`, `sidekick.level` | `/levelup` |
| `character.classes` levels or hit dice | `/levelup` (`class_taken`) or a re-import |
| `character.hit_dice.current/max` with per-die pools | edit `hit_dice.pools.<die>.current` |

## set vs correct

- `set` is an override ("the DM rules it so") → `sudo_overrides`.
- `correct` is a clerical fix ("the PDF was misread") → `state_corrections`.

Both are append-only.

## HP follows CON

Changing CON (or `hp_bonus_per_level`) changes HP at every level you hold, so
`/sudo` asks which case this is:

| Flag | When | hp_max |
|---|---|---|
| `--hp recompute` | a real change: a tome, a curse, taking Tough | moves by (new − old per level) × level; damage taken carries |
| `--hp keep` | the old number was a typo and max HP was already right | unchanged |

Example: CON 13 → 14 at level 3 raises the modifier +1 → +2, so `--hp recompute` adds
**+3** max HP. That arithmetic is the tool's job, not the DM's.

## revert

Undoes the most recent override, but only if the value is still what that
override wrote. It appends a reversing entry; history is never deleted. A
reverted CON change replays its `--hp` choice in reverse.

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
