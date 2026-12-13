# Playing a Session

```mermaid
flowchart LR
  A["/startsession"] --> B[play]
  B --> C["/checkpoint"]
  C --> B
  B --> D["/endsession"]
```

1. **`/startsession`** loads and verifies the save, opens the next session,
   shows your state, recaps, and sets the scene.
2. **Play.** Talk normally. Claude tracks the mechanics for you (below).
3. **`/checkpoint`** after combat, level-ups, long rests, and big decisions.
4. **`/endsession`** writes a 3-5 sentence summary, closes the session, and
   does the final save.

## What gets tracked for you

Damage (temp HP first, resistances, crits at 0 HP), healing, temp HP (the
higher pool stays unless you choose the new one), death saves,
spell slots and class resources, ammunition and consumables, loot, coin (with
change-making), conditions, exhaustion (level 4 halves your HP maximum),
HP-maximum drains such as a wight's Life Drain (until a long rest), magic-item
attunement (three at most), concentration (with the DC on damage), time, and combat start, turn order and end. Milestones and XP too.

In a fight, each round is 6 seconds on the in-game clock, so a 1-minute
spell lasts exactly 10 rounds. When the fight ends Claude saves with
`/checkpoint` before moving on.

Spells and effects with a duration are tracked with an end time on the
in-game clock. They are linked to the state they hold up: a concentration
spell ends when concentration breaks (failed save, a new concentration spell,
dropping to 0 HP), concentration ends when the spell runs out, and temporary
HP from a spell such as False Life disappears when the spell does. Temp HP
from somewhere else is left alone.

Each change is applied by a tool, then narrated, and the state panel is shown.
Several changes from one event are applied together or not at all.

## Dice

- Claude commits the DC, AC or purpose **before** rolling. A hidden DC is
  committed as "DC withheld".
- Rolls are final: no rerolls unless a rule says so.
- Natural 20 / 1 are flagged. A natural 20 doesn't auto-succeed on checks or
  saves, and there are no generic fumbles.
- **Player roll mode:** Claude states the target and waits for your total.
  DM-side and secret rolls still use the engine.
- **Blind pools:** for things like "each room of the crypt gets a secret d20",
  the dice are rolled up front, stored, and used in order. They can't be
  retyped, skipped or rerolled.

## If the chat dies

Open a new chat and say `/startsession`.

- **Claude Code:** the live file is on disk, so nothing is lost, not even
  changes you never checkpointed.
- **claude.ai:** the live file dies with the chat, and play resumes from the
  last save. **Checkpoint often.**

The session resumes as `interrupted` (same session number). See
[Saves and Recovery](Saves-and-Recovery).

## Fixing a mistake

Wrong number? Use the [Sudo Console](Sudo-Console): `/sudo set ...` or
`/sudo correct ...`. Every change is logged, nothing is silent.
