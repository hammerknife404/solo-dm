---
name: state
description: >
  Apply routine in-play state changes for the 5e Solo DM Engine: damage,
  healing, temp HP, death saves, spell slots and resources, items, coin,
  conditions, time, combat start/end, blind pools, milestones, XP. Use for
  every mechanical consequence during play.
---

# state -- routine play mutations

Every mechanical consequence goes through this tool against the live file.
Never adjust numbers in prose and never edit JSON by hand.

```bash
python3 scripts/state_tool.py live_<slug>.json 'damage 7' 'spend spell_slots.1' 'time +10m'
python3 scripts/state_tool.py live_<slug>.json show
```

Ops in one call are all-or-nothing. Add `--who sidekick` to creature ops.
Full op list: `python3 scripts/state_tool.py --help`.

| Situation | Op |
|---|---|
| hit for 9, resistant | `damage 9 --half` (temp HP absorbs first; reports concentration DC) |
| hit while at 0 HP by a crit | `damage 4 --crit` (2 death-save failures) |
| potion / healing | `heal 7` (from 0: conscious, saves reset) |
| death save rolled 14 / natural 1 / natural 20 | `death-save success` / `nat1` / `nat20` |
| cast a 2nd-level spell / use Ki | `spend spell_slots.2` / `spend class_resources.Ki 2` |
| arrows fired, potion drunk | `item arrows -3`, `item potion-healing -1` |
| loot | `item-add '{"item":"Silver Dagger","qty":1,"weight_each":1}'` |
| purchase | `coin -5gp +3sp` (never goes negative; make change explicitly) |
| poisoned / prone | `condition add poisoned`, `condition remove prone` |
| concentration | `concentration Hunter's Mark` / `concentration clear` |
| time passes | `time +1h30m` (ISO clock; expires timed effects) |
| initiative rolled / fight over | `combat start` / `combat next` / `combat end` |
| blind pool | `roll_dice.py "pool 8d20" --commit "..." --secret --out pool.json`, then `pool-add crypt --scope crypt entrance --roll pool.json`; `pool-take crypt` per use |
| milestone met in the fiction | `milestone 5` |
| XP award | `xp +450` |
| something to fold into the next recap | `note The ferryman lied about the toll` |

Not here: rests (/rest), level changes (/levelup), anything a guard refuses
(e.g. reviving the dead, moving time backwards, editing a pool) → /sudo.

After the ops, narrate the consequence and show the state (Delta or Expanded
per the engine's state-display rules). Changes are live but unsaved until
/checkpoint.

Exit codes: 10 usage or no open session, 11 not found, 12 rule refused,
13 validation. Nonzero = nothing written.
