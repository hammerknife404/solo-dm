# Ledger Format

Schema **2.1.0**, engine **5**. Full contract:
[`ledger-schema.json`](https://github.com/hammerknife404/solo-dm/blob/main/engine/references/ledger-schema.json).
A real, valid example:
[`example-ledger.json`](https://github.com/hammerknife404/solo-dm/blob/main/engine/references/example-ledger.json).

## Top level

| Group | Keys |
|---|---|
| Identity | `campaign_slug`, `campaign_name`, `schema_version`, `engine_version` |
| Save | `ledger_revision`, `save_metadata` (save id/type, timestamps, session status/number, content hash) |
| World | `in_game_datetime`, `current_location`, `main_objective`, `environment`, `light_and_visibility`, `known_locations` |
| Config | `campaign_configuration`, `content_boundaries`, `narrative_preferences`, `house_rules` |
| Creatures | `character`, `sidekick` |
| Story | `npcs`, `factions`, `quests`, `clocks_and_threats`, `timed_effects`, `unresolved_rulings` |
| Play | `combat_state`, `blind_pools`, `pending_session` (recap segments while a session is open) |
| History (append-only) | `session_summaries`, `sudo_overrides`, `state_corrections` |
| Custom | `extensions.<your-module>` (invented root keys are rejected) |

## Conventions the validator enforces

- `abilities` are raw scores (14), never modifiers.
- `proficiency_bonus` = `2 + (level−1)//4`.
- `0 ≤ hp_current ≤ hp_max`, death saves 0..3, exhaustion 0..6. `hp_max` is
  the unreduced maximum; the tools cap HP at the effective maximum (halved at
  exhaustion 4+, minus any `hp_max_reductions`, which a long rest clears).
- At most 3 items with `"attuned": true` per creature.
- Every pool is `{current, max, recharge}`.
- `in_game_datetime` is ISO-8601 (`1492-03-01T08:00`) so rests and timed
  effects can be checked by machine.
- Total Hit Dice = level.

## Hit Dice

Single class, or a multiclass whose classes share one die:

```json
"hit_dice": {"current": 3, "max": 4, "die": "d10"}
```

Mixed dice: per-die pools, with the totals derived from them:

```json
"classes": [{"class": "Ranger", "subclass": "Hunter", "level": 4, "hit_die": "d10"},
            {"class": "Rogue", "level": 1, "hit_die": "d8"}],
"hit_dice": {"current": 3, "max": 5,
             "pools": {"d10": {"current": 2, "max": 4}, "d8": {"current": 1, "max": 1}}}
```

## Writes

Every tool validates (built-in checker + JSON Schema when `jsonschema` is
installed), hashes, and writes atomically. **A nonzero exit means nothing was
written.**
