# Rests

```mermaid
flowchart LR
  P[plan: eligible?] -->|no| X[say why, stop]
  P -->|yes| W[interruption check<br/>committed threshold, real roll]
  W -->|interrupted| T[time passes, maybe combat<br/>no benefits]
  W -->|completes| A[apply: recovery + clock]
```

## Eligibility

| Blocked when | |
|---|---|
| combat is active | |
| the character is at 0 HP | unconscious, no voluntary Hit Dice |
| a long rest ended under 24 hours ago | the 24-hour rule |

Shorter than 1 h (short) or 8 h (long) is allowed with a warning.

## Short rest

- Spend Hit Dice: each die is rolled first (`roll_dice.py`), then the tool
  adds CON and checks the result is legal for that die.
- Pools tagged `short rest` recharge.
- Short-rest features like Arcane Recovery go in as `slot_recovery`. The
  feature's cap is the DM's lookup.

## Long rest

- HP to max, temp HP cleared, death saves reset. HP-maximum drains (Life
  Drain and the like) end first. At exhaustion 4+ the maximum is still halved,
  so exhaustion is lowered before HP is restored: resting from 5 to 4 leaves
  you at half, from 4 to 3 at full.
- Regain spent Hit Dice up to **half your total (minimum 1)**.
- Pools tagged `short rest` or `long rest` recharge. Untagged spell slots
  count as long rest.
- Exhaustion −1 **only with food and water** (applied before HP is restored).
- Concentration ends unless maintained.
- Prepared spells can be changed.

## Recharge tags drive everything

| Tag | Recharges on |
|---|---|
| `short rest` | short and long rests |
| `long rest` | long rests |
| `dawn`, `special`, anything else | **never automatically**: the rest reports it, and Claude restores it when the trigger happens |

## Sidekick

Rests with you automatically when present and eligible (its own HP, Hit Dice
and 24-hour clock). Leave it out with `--no-sidekick`.

## Multiclass Hit Dice

With mixed dice (e.g. Ranger d10 + Rogue d8):

- Each Hit Die spent names its die: `{"die": "d8", "roll": 6}`.
- On a long rest, if more dice are spent than you regain and they're of 2+
  kinds, **you pick**: `{"hit_dice_regain": {"d10": 1, "d8": 1}}`. Otherwise
  it's automatic.

## Clock

The rest ends at an in-game ISO time; the clock moves there. An end time
earlier than now is refused. Timed effects that end during the rest (Mage
Armor, Bless, ...) expire automatically.
