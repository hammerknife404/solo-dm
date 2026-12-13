# Ledger field conventions

Full shape: `ledger-schema.json`. Worked example: `example-ledger.json`
(produced by a real tool run, valid, hash-verified).

## Rules edition

2014 / SRD 5.1 only. `character.inspiration` is a boolean ("Inspiration:").
`heroic_inspiration` and `weapon_masteries` do not exist; `rules_edition` is
`"2014"` or null; 2024-era `approved_sources` fail validation.

## Numbers

- `abilities` are raw scores (`con: 14`), never modifiers. Saves and skills
  are stored already computed, as modifiers.
- `proficiency_bonus` must equal `2 + (level-1)//4` (validator).
- `hit_dice.max` must equal `level` (single class; multiclass = re-import).
- `0 <= hp_current <= hp_max`, `temp_hp >= 0`, death saves 0..3, exhaustion
  0..6 -- for character and sidekick alike.

## Resources and recharge tags

Every `spell_slots.*` and `class_resources.*` pool is
`{current, max, recharge}`. Canonical tags: `"short rest"`, `"long rest"`
(`short`/`long` accepted and canonicalized by the tools).

| Tag | Short rest | Long rest |
|---|---|---|
| `short rest` | recharges | recharges |
| `long rest` | -- | recharges |
| none, spell slot | -- | recharges (treated as long) |
| none, class resource | -- | **not recharged; reported** (tag it) |
| anything else (`dawn`, `special`) | -- | **not recharged; reported** |

New pools created by levelup/import must carry a tag.

## Clock

Keep `in_game_datetime` ISO-8601 (`1492-03-01T08:00`; fantasy years are fine).
Then `state_tool 'time +1h'` advances it and expires `timed_effects` whose
`expires_at` has passed, and `/rest` checks the 24-hour long-rest gate and
moves the clock to the rest's end. A prose clock still works but every time
check becomes a DM confirmation (`--dm-confirms-24h`).

## Rest state

`character.rest_state` / `sidekick.rest_state`: `last_long_rest_end`,
`last_short_rest_end` (in-game ISO). Written only by `/rest`.

## Advancement contract

`character.advancement`: `mode` (`milestone` | `xp` | `player_tracked`),
`hp_method` (`fixed` | `rolled`), plus `ladder` (milestone) or
`xp_current`/`xp_next` (xp), and `log`. Committed at setup, never defaulted.
Milestone mode always keeps the next two rungs committed. `xp_mode` is a
legacy mirror that must agree if present. The sidekick advances with the
character's `hp_method`, one level at a time, never above the character.

## Combat state and the retcon horizon

`combat_state` is null outside combat. `state_tool 'combat start'` sets
`started_at` (real-world ISO); `'combat end'` clears it. The /sudo retcon
horizon is the latest of `last_checkpoint`, `last_session_end`,
`last_state_save`, and `combat_state.started_at`; state before it is frozen.

## Blind pools

`{pool_id, scope, values, next_index, created_at, expires_when,
source_roll_id}`. Values come only from a `roll_dice.py --out` file via
`state_tool 'pool-add'`; consumed strictly in order by `'pool-take'`; dropped
only when exhausted or when the scope expired. Nobody edits `values` or
`next_index`.

## Corrections versus overrides

- `sudo_overrides` -- deliberate overrides (`sudo_tool.py set`): timestamp,
  session, instruction, tier, path, op, old, new, cascade, override_id.
- `state_corrections` -- clerical fixes (`sudo_tool.py correct`): timestamp,
  session, path, old, new, reason. A correction is not a fictional retcon.

`session` is `save_metadata.session_number` at the time (0 = setup).

## Extensions

Module- or publisher-specific data goes in `extensions.<module-id>`. Unknown
top-level keys fail validation; legacy leftovers live in `legacy_extra`.
