---
name: rest
description: >
  Resolve a short or long rest for the 5e Solo DM Engine. Use on /rest short,
  /rest long, or natural-language rest attempts. Runs the interruption check
  first, then recovery, the 24-hour gate, and the clock advance.
---

# /rest

Normalize the request to `short` or `long` and echo it. Reference:
`references/ledger-fields.md` (recharge tags, clock).

## 1. Plan

```bash
python3 scripts/rest_tool.py plan live_<slug>.json --type short|long --end-time <ISO>
```

Exit 4 = not eligible (combat active, character at 0 HP, long rest within 24h
of the last). Say why and stop. The plan lists HP and Hit Dice, what each
actor recharges, what will **not** recharge (`dawn`, untagged), the sidekick's
own eligibility, and the clock change.

## 2. Commit, then world first

Narrate duration and watch order. Run the interruption check (committed
threshold, real roll) **before** any benefit.

- Interrupted → no `apply`. Time still passes: `state_tool 'time +...'`. A
  fight → `state_tool 'combat start'`.
- Completed → apply.

## 3. Apply

```bash
python3 scripts/rest_tool.py apply live_<slug>.json --type short|long \
  --end-time <ISO> [--patch patch.json] [--no-sidekick]
```

```json
{"hit_dice_spent": [{"die": "d10", "roll": 7}],
 "slot_recovery": {"1": 1},
 "sidekick": {"hit_dice_spent": [{"die": "d8", "roll": 4}]}}
```

```json
{"food_and_water": true, "maintain_concentration": false, "prepared_spells": ["..."]}
```

- Hit-die rolls come from `roll_dice.py` first; the tool adds CON and checks
  the die. Mixed-die multiclass (`hit_dice.pools`): every entry needs its
  `die`, which picks the pool. `hit_dice_spent` / `slot_recovery` are short-rest only;
  `food_and_water` / `prepared_spells` long-rest only. Unknown keys → exit 12.
- Long rest: exhaustion -1 with food and water and HP-maximum reductions end
  first, then HP to the maximum that leaves (still halved at exhaustion 4+);
  regain max(1, half of total) Hit Dice, recharge short/long
  pools, clear temp HP and death saves, exhaustion -1 with food and water,
  concentration ends unless maintained. With per-die pools, when spent dice
  exceed the regain across 2+ dice, the player picks: the plan asks, and apply
  needs `{"hit_dice_regain": {"d10": 1, "d8": 1}}` summing to the regain
  (exit 12 otherwise).
- The sidekick rests automatically when present and eligible, and gets its own
  `rest_state`. `--no-sidekick` if it isn't resting with the party.
- The clock moves to `--end-time` (ISO); an end time before now is refused.
  Timed effects whose `expires_at` falls before it expire, as with `time`.
- The tool reports pools it did not recharge; handle `dawn` etc. explicitly
  (`state_tool 'restore ...'` when the trigger happens).

## 4. After

Timed effects that ended during the rest are already expired (apply lists
them). Tick clocks for the elapsed time, show the Expanded state display, offer
/checkpoint (always after a long rest).

Prose clock: `--end-time` must still be ISO for bookkeeping; pass
`--dm-confirms-24h` after confirming elapsed time in the fiction, then set the
clock with `state_tool 'time set ...'`.
