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
- Total `hit_dice.max` must equal `level`. Single class: `{current, max, die}`.
- Multiclass: `classes: [{class, subclass?, level, hit_die}]`, levels summing to
  `level`; `class` stays the primary (first) class. If every class shares one
  die, `hit_dice` keeps the single form with that `die`. Mixed dice use
  per-die pools, and the totals are derived (tools write them; sudo refuses
  them):

  ```json
  "classes": [{"class": "Ranger", "subclass": "Hunter", "level": 4, "hit_die": "d10"},
              {"class": "Rogue", "level": 1, "hit_die": "d8"}],
  "hit_dice": {"current": 3, "max": 5,
               "pools": {"d10": {"current": 2, "max": 4}, "d8": {"current": 1, "max": 1}}}
  ```

  Validator: each pool's `max` == levels of classes with that die; no `die`
  beside `pools`; pools need `classes`. Change the class split only through
  /levelup (`class_taken`) or an import merge (`classes`), which re-derive the
  pools and keep spent dice per die.
- `0 <= hp_current <= hp_max`, `temp_hp >= 0`, death saves 0..3, exhaustion
  0..6 -- for character and sidekick alike.
- Effective HP maximum: `hp_max` stays the unreduced value. Exhaustion 4+
  halves it (rounded down, min 1), then `hp_max_reductions`
  (`[{amount, source}]`, written by state `max-hp`, cleared by a long rest)
  are subtracted. heal, rests, level-up and import cap `hp_current` there; an
  effective maximum of 0 from a reduction is death. The validator checks only
  `hp_current <= hp_max`, so saves from before this rule still load.
- Attunement: at most 3 inventory items with `attuned: true` per creature
  (and at most 3 `attunement.item_ids`); the validator refuses a 4th.
- `hp_bonus_per_level` (int >= 0, default 0): max HP per level beyond Hit Die
  + CON (Dwarven Toughness, Tough, Draconic Resilience). HP per level = CON
  modifier + this. /levelup adds it to every gain; a change to either one
  moves hp_max by delta x level (levelup does it itself; /sudo requires `--hp
  recompute|keep`). `levelup_tool.py hp` derives the expected max: exact under
  `fixed`, a range under `rolled` (rolls aren't stored).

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
moves the clock to the rest's end. In combat, `combat next` moves it 6
seconds per round, so the clock can carry seconds (`1492-03-01T08:00:54`).
A prose clock still works but every time check becomes a DM confirmation
(`--dm-confirms-24h`), and rounds do not move it.

## Timed effects

`state_tool 'effect add NAME --for 1h [--concentration] [--temp-hp N]'` writes:

```json
{"name": "False Life", "who": "character", "started_at": "1492-03-01T08:00",
 "expires_at": "1492-03-01T09:00", "temp_hp": 7, "temp_hp_active": true}
```

- `who`: caster (for `concentration`) and bearer (for `temp_hp`).
- `concentration: true`: `who.concentration` names this effect. When the
  concentration ends (failed save, a new spell, 0 HP, death), the effect ends;
  when the effect ends, the concentration ends. One per creature.
- `temp_hp` / `temp_hp_active`: the grant, and whether it is still the
  creature's temp HP. It stops being active when a larger `temp` replaces it,
  when damage or a long rest uses it up, or when a smaller grant does not
  take over. On expiry an active grant removes whatever is left of it.
- `expires_at: null`: lasts until `effect end`.

Every `state_tool` op and `/rest` reconciles these links afterwards.
`/sudo` edits exactly the path it names and does not reconcile; the next
`state_tool` op does. Entries without `who` (older ledgers, free-form
notes) only expire on time.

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
