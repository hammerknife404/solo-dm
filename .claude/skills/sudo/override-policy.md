# Override policy

Override classes are unrelated to the state-display tiers (Delta / Expanded).
A Class 1 override still renders an Expanded display.

| Class | Scope | Handling |
|---|---|---|
| 0 read | `show`, `read`, `explain`, `horizon`, `log` | Answer. Nothing changes. |
| 1 local | PC/sidekick stats, HP, AC, abilities, skills, slots, Hit Dice, resources, rest_state, conditions, exhaustion, inspiration, inventory, coin, attunement; NPC disposition/notes/goods/prices; adding an NPC; timed effects, light, environment, known locations, unresolved rulings; appending to history | Apply, log, Expanded display. No confirmation. |
| 2 wide | combat_state, in_game_datetime, current_location, main_objective, named-NPC status or whole record, quest status, clocks, factions, campaign configuration / house rules / boundaries / narrative preferences, class / subclass / species / background, advancement contract, removing a blind pool, any unrecognized path | One-line blast radius, one explicit yes, `--yes`, log, /checkpoint now. |
| 3 frozen | see below | Refuse under every flag. `explain` may print a plan; execution belongs to the owning procedure. |

## Procedure-owned (refused at any class)

`character.level`, `sidekick.level` → /levelup. Writing the integer alone
leaves PB, HP, Hit Dice, slots, and features stale. Under `player_tracked`,
"/sudo set character.level 5" means "run /levelup", not "change the number".

`character.classes` levels / hit dice (the class split) → /levelup
(`class_taken`) or an import merge (`classes`); both re-derive Hit Dice.
Subclass or class-name fixes on one entry stay writable.

`character.hit_dice.current` / `.max` while per-die pools exist → derived
totals; edit `character.hit_dice.pools.<die>.current`.

## Class 3 (frozen)

- Pre-horizon retcons. Horizon = latest of `last_checkpoint`,
  `last_session_end`, `last_state_save`, `combat_state.started_at`
  (`sudo_tool.py horizon`). After it, state is live; before it, it has been
  saved, summarized, and built on.
- Editing or deleting an existing history entry (`session_summaries`,
  `sudo_overrides`, `state_corrections`). Appending a correcting entry is
  always fine; a bare-path write must extend the list unchanged.
- Save provenance: `save_metadata.*`, `ledger_revision`, `schema_version`,
  `engine_version`, `campaign_slug`, `pending_session` timestamps.
- Blind pools: `values`, `next_index`, `pool_id`, `created_at`, or replacing a
  whole pool. Removing a whole pool is Class 2: `classify ... blind_pools[<id>]
  --op remove`, then `set ... blind_pools[<id>] --op remove --yes` (a bare
  `blind_pools` write may also only remove whole pools). New pools come only
  from `state_tool 'pool-add ... --roll FILE'`.
- Fabricated dice. /sudo sets outcomes and says so; it never reports a roll
  that `roll_dice.py` did not execute and never rerolls a resolved result.
- Platform safety requirements.

## Cascade check (before any retcon, time jump, named-NPC death/resurrection,
or Class 3 plan)

List what already depends on the state being rewritten:

1. Resources spent, items used, coin moved, XP awarded since then.
2. NPCs killed, turned, promised, or paid; faction and disposition shifts.
3. Quests advanced, clocks ticked, timed effects started or expired.
4. Anything already in `session_summaries` or a recap segment.

`classify` prints machine-detectable dependencies as `cascade:` lines,
filtered to what the path can disturb. That list is a floor; narrative
dependencies are yours. Any dependency makes it Class 2 minimum, and each one
gets an explicit resolution (kept, reversed, reinterpreted) before applying --
never by inference.
