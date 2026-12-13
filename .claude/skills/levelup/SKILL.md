---
name: levelup
description: >
  Run a complete, auditable D&D 5e Solo DM Engine level-up for the character or
  sidekick. Use on /levelup, or when a milestone/XP trigger fires or the player
  declares a level. Verifies the trigger and applies HP, PB, and pools correctly.
---

# /levelup

The level integer is never written alone; this tool is its only writer.
Reference: `references/ledger-fields.md` (advancement contract).

## 1. Trigger

```bash
python3 scripts/levelup_tool.py trigger live_<slug>.json --to N [--actor sidekick]
```

Exit 4 → say which trigger and stop. Never level on vibes or decide a
milestone was met because the player asked.

- milestone: rung N marked reached (`state_tool 'milestone N'` when the fiction
  met it).
- xp: `xp_current >= xp_next`.
- player_tracked: the declaration is the trigger; ask for no justification and
  never hint at pacing.
- sidekick: N = its level + 1 and N <= the character's level.

One level per apply. A jump from 4 to 6 is two runs.

## 2. Plan and ask

```bash
python3 scripts/levelup_tool.py plan live_<slug>.json --to N [--actor sidekick]
```

Ask only what applies at N (player authority, never pick for them): subclass,
ASI or feat (4/8/12/16/19, Fighter 6/14, Rogue 10), fighting style, expertise,
spells. A sidekick: whatever its class table offers at N (ASI, expertise,
skills, spells). Multiclassed or multiclassing: which class takes the level; feature
levels then follow that CLASS's level. A new class needs its prerequisites
(2014: 13+ in the primary abilities of current and new class) -- DM check.

## 3. Patch from the rules source, not memory

Read the class table, never recall it: Claude Code, `srd/01-races-and-classes.md`
(`grep -n '^# <Class>'`, then read that section only -- the file is ~48k est.
tokens); claude.ai, `srd-core-rules-and-classes.md` in Project knowledge.
Sidekick classes (Tasha's; not SRD) come from `rules-local/sidekicks.md` (or
`.pdf`) in Claude Code, `sidekicks.md` in Project knowledge on claude.ai.
That is the player's own copy. If neither exists, say so and stop; never level
a sidekick from memory. Engine conventions: `references/sidekicks.md`.

Mandatory: `proficiency_bonus`, `features`, and for the character
`saving_throws`, `skills`; for a sidekick at 5/9/13/17 also `attacks` with
every bonus and DC raised. Restate unchanged values.

```json
{
  "proficiency_bonus": 3,
  "features": ["...", "Extra Attack"],
  "saving_throws": {"str": 4, "dex": 6},
  "skills": {"stealth": 6},
  "spell_slots": {"1": {"max": 4}, "2": {"max": 2}},
  "class_resources": {"Action Surge": {"max": 1, "recharge": "short rest"}},
  "hp_gain_roll": 7,
  "xp_next": 14000,
  "ladder_add": [{"level": 7, "trigger": "<committed beat>"}]
}
```

- HP: `fixed` → tool computes (die/2)+1+CON; `rolled` → `roll_dice.py "1dX"`
  first, pass `hp_gain_roll`; final. Both add `hp_bonus_per_level` (Dwarven
  Toughness 1, Tough 2, Draconic Resilience 1). Minimum 1 per level. Damage
  taken carries across the new maximum; 0 HP stays 0. A same-patch CON
  increase or new `hp_bonus_per_level` (e.g. Tough as the ASI) applies to this
  level and retroactively to earlier ones.
- `plan` prints an HP check. If hp_max doesn't match its derivation, run
  `levelup_tool.py hp LEDGER` and settle it (a missing bonus, a hand edit)
  before applying.
- Total Hit Dice become N. PB must match N (total level). New pools need a
  recharge tag.
- Multiclass: `"class_taken": "Rogue"` (required once `classes` has 2+
  entries) and, for a class not yet held, `"hit_die": "d8"`. The tool seeds
  `classes` from the single-class record, adds the level to that class,
  re-derives Hit Dice (spent kept per die; new die starts full), uses that
  class's die for HP, and puts `subclass` on that class. `hit_dice` in the
  patch is refused once `classes` exists. Spell slots for a multiclass caster
  come from the multiclass spellcaster table -- still a patch value.
- xp mode: `xp_next` for level N+1 is required. Milestone: rungs N+1 and N+2
  must be committed after this level (`ladder_add` any missing).
- Rejected: campaign state (inventory, coin, conditions, hp_current, ...),
  `level` itself, unknown keys.

## 4. Apply, show, save

```bash
python3 scripts/levelup_tool.py apply live_<slug>.json --to N --patch patch.json [--actor sidekick]
```

Show the printed build diff. If the sidekick advances in step, repeat with
`--actor sidekick`. Then /checkpoint immediately.

Retrains, rebuilds, and converting a stat-block companion into a
sidekick: re-import / setup work, not this tool.
