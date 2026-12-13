---
name: importcharacter
description: >
  Import or re-import a character sheet into the Solo DM Engine ledger, or set
  up a new campaign without a sheet. Use on /importcharacter, a sheet upload at
  setup or after an external level-up, or a new-campaign request.
---

# /importcharacter

Extraction and mapping are model judgment (`sheet-mapping.md`). The tool owns
the arithmetic and the write.

## New campaign

1. Map the sheet to schema shape (`sheet-mapping.md`). No sheet ("New
   Campaign Setup") → build the same `character.json` with the player, with
   `"sheet_source": {"origin": "manual"}`.
2. Ask the setup questions the sheet can't answer → `setup.json`:
   `in_game_datetime` (ISO, e.g. `1492-03-01T08:00`), `current_location`,
   `main_objective`, `campaign_configuration` (setting, genre, tone,
   structure, lethality, unbalanced_threats, approved_sources,
   legacy_material_policy, + death/captivity/betrayal/horror policies),
   `content_boundaries`, `narrative_preferences` (detail, exploration,
   travel, grid, roll_mode), `house_rules`, optional `sidekick`, `npcs`, ...
3. Commit the advancement contract now, explicitly → `advancement.json`. Both
   are asked, never defaulted:
   - mode: `milestone` (+ the next two ladder rungs), `xp` (+ `xp_current`,
     `xp_next`), or `player_tracked` (nothing else).
   - `hp_method`: `fixed` or `rolled` -- once, for the whole campaign.

   ```json
   {"mode": "milestone", "hp_method": "fixed",
    "ladder": [{"level": 2, "trigger": "<beat>"}, {"level": 3, "trigger": "<beat>"}]}
   ```
4. Show one compact summary (name, class/level, abilities, AC, HP, key
   attacks/features, spell counts, inventory count, unknowns) and confirm.
5. Run:

   ```bash
   python3 scripts/importcharacter_tool.py new --character character.json \
     --setup setup.json --advancement advancement.json \
     --slug <slug> --name "<Campaign Name>" --out ledger_<slug>.json
   ```

   Revision 1, `initial`, `inactive`, session 0. Current values start at max
   unless the sheet says otherwise. Every class resource needs a recharge tag.
   Never overwrites an existing file.
6. Start play with /startsession (`resume` opens session 1).

## Sidekick

Optional, at setup or later by re-import. Build it from a stat block of CR 1
or lower with the player, using the sidekick class rules in
`rules-local/sidekicks.md` (Claude Code) or `sidekicks.md` in Project
knowledge (claude.ai). Those are the player's own copy of Tasha's. If neither
exists, say so; never build one from memory. Put it in `setup.json` as
`sidekick` with `class` (Expert / Spellcaster / Warrior), `level` 1,
`abilities`, the stat block's HP, `hit_dice` `{"current": 1, "max": 1, "die":
"<stat-block die>"}`, attacks, features, and a recharge tag on every pool.
Engine conventions: `references/sidekicks.md`. Joining a higher-level
character: import at 1, then `/levelup --actor sidekick` once per level.

## Starter campaign

"Start the starter campaign" / "just let me play": use `starter/` (Claude
Code) or the `claude-ai/starter/` files in Project knowledge. Show the
summary from the starter `README.md`, then ask the two advancement questions
anyway (the files default to milestone + fixed HP) and whether the content
boundaries suit. Patch only what the player changes, then run step 5 with
`--slug coldwater --name "Coldwater Delve"` and the three starter files.
Open with the hook from the README, verbatim.

## Re-import (existing campaign)

A build merge, never a replacement. Ground-truth level-ups from D&D Beyond
come through here; in-engine level-ups go to /levelup.

1. Map the new sheet; show an old → new build diff; confirm ambiguous
   resources or removed slot levels with the player.
2. Patch = only changed build fields plus merge keys:

   ```json
   {"level": 5, "hp_max": 42, "hit_dice": {"max": 5},
    "spell_slots": {"2": {"max": 2, "recharge": "long rest"}},
    "features": ["..."], "proficiency_bonus": 3,
    "inventory_additions": [{"id": "cloak-elvenkind", "item": "Cloak of Elvenkind", "qty": 1}],
    "ladder_add": [{"level": 7, "trigger": "<beat>"}]}
   ```

   Multiclass record (`classes` present, or the sheet now has 2+ classes):
   send `classes` with the sheet's per-class levels instead of `hit_dice`; a
   level increase without `classes` is refused, `hit_dice` is refused.
3. Run (on the live file if a session is open):

   ```bash
   python3 scripts/importcharacter_tool.py merge live_<slug>.json --patch patch.json \
     --out ledger_<slug>.json [--memory-out memory_<slug>.md]
   ```

   Damage taken and spent Hit Dice/slots/resources carry over; new pools start
   full; revision +1, `import`; save written and live synced; memory record
   emitted (store it).

Refused: campaign state (conditions, coin, inventory, hp_current,
inspiration, ...), identity (`name`, `class`), unknown keys, a level drop, a
level increase whose trigger hasn't fired (milestone rungs not reached / XP
short; `player_tracked` is fine), inventory additions without a stable `id`.
An existing `id` is never re-added: a stale sheet never restores spent
ammunition, drunk potions, or lost items.

## Corrections are not sudo

A parser or clerical error →
`sudo_tool.py correct LIVE PATH --value V --reason "PDF field misread"`
(logged to `state_corrections`).
