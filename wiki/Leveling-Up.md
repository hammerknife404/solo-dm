# Leveling Up

`/levelup` is the **only** way the level changes. Setting the number alone
would leave PB, HP, Hit Dice, slots and features stale, so `/sudo` refuses it.

```mermaid
flowchart LR
  T{trigger fired?} -->|no| S[say which, stop]
  T -->|yes| P[plan: what's due at N]
  P --> Q[you choose: ASI/feat, subclass, spells...]
  Q --> R[Claude reads the class table from the SRD]
  R --> A[apply → build diff → /checkpoint]
```

## Triggers

| Mode | Fires when |
|---|---|
| milestone | rung N is marked reached in the fiction (`milestone N`) |
| xp | XP ≥ the next threshold |
| player_tracked | you declare it |
| sidekick | its level + 1, never above your level |

One level per apply: 4 → 6 is two runs.

## What the tool enforces

- Proficiency bonus = `2 + (level−1)//4`.
- Total Hit Dice = total level.
- **HP:** `fixed` = die/2 + 1 + CON; `rolled` = a real roll, which is final.
  Both add `hp_bonus_per_level` (Dwarven Toughness 1, Tough 2). Minimum 1 per
  level. Damage taken carries across the new max; 0 HP stays 0. A CON
  increase, or a new per-level bonus such as Tough, applies retroactively to
  earlier levels.
- **HP check:** `levelup_tool.py hp` shows how your max HP is built from your
  Hit Dice, CON and per-level bonus. Under fixed HP the max must match
  exactly; under rolled it must fall inside the possible range. The level-up
  plan runs this check first.
- New resource pools must say how they recharge.
- **xp mode:** the next threshold must be given. **milestone:** the next two
  rungs must stay committed.
- It never writes inventory, coin or conditions. Current HP moves only with
  the new max.

## Multiclassing

Say which class takes the level. Claude passes `class_taken`, plus `hit_die`
for a class you don't have yet:

```json
{"class_taken": "Rogue", "hit_die": "d8", "proficiency_bonus": 3, "...": "..."}
```

The tool adds the level to that class, uses **that class's** die for HP, and
re-derives Hit Dice per die (spent dice stay spent; the new die starts
fresh). Feature levels (ASI, Extra Attack, subclass) follow the **class**
level. Prerequisites (13+ in the primary abilities) and multiclass spell slots
are the DM's lookup.

## Sidekick

The sidekick levels when you do: one apply per level, never above yours. It
uses your campaign's HP method. Its PB rises at 5/9/13/17, and every attack
bonus and DC is restated then.

Its class tables (Expert, Spellcaster, Warrior) come from *Tasha's Cauldron
of Everything*. That book isn't open content, so the engine ships none of it.
Add your own copy as `rules-local/sidekicks.md` (Claude Code) or
`sidekicks.md` in Project knowledge (claude.ai). Without it, Claude won't
level the sidekick from memory. Details:
[`engine/references/sidekicks.md`](https://github.com/hammerknife404/solo-dm/blob/main/engine/references/sidekicks.md).

## Leveled outside the game?

Leveled on D&D Beyond? Re-import the sheet instead; see
[Character Sheets](Character-Sheets). The trigger rules still apply.
