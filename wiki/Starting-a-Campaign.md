# Starting a Campaign

Three ways in:

- **With a sheet:** upload it (D&D Beyond PDF or export) and say
  `/importcharacter`.
- **Without one:** say **"new campaign"** and build the character with Claude.
- **Just play:** say **"start the starter campaign"**. You get Hesk Ironvow,
  a level 1 hill dwarf Life cleric, dropped into *Coldwater Delve*: miners
  broke into a sealed shaft, one hasn't come home, and the canary has
  stopped singing. Claude still asks about leveling, HP and content
  boundaries before it starts.

## What Claude asks

The sheet can't answer these, so Claude asks once:

| Topic | Examples |
|---|---|
| Start | in-game date and time (ISO, e.g. `1492-03-01T08:00`), location, main objective |
| Campaign | setting, genre, tone, structure, lethality, unbalanced threats, approved sources |
| Policies | death, captivity, betrayal, horror |
| Boundaries | fade to black, prohibited, ask first |
| Narration | detail level, exploration granularity, travel compression, grid or no grid, **roll mode** (engine rolls everything, or you roll your own) |
| Extras | house rules, optional sidekick (needs your Tasha's copy; see [Leveling Up](Leveling-Up#sidekick)), starting NPCs |

## The advancement contract

Asked explicitly and never defaulted, because it decides when `/levelup` is
allowed:

| Mode | Level-up trigger | Committed now |
|---|---|---|
| `milestone` | a story beat on the ladder is marked reached | the next **two** beats ("rungs") |
| `xp` | XP reaches the threshold | current XP and the next threshold |
| `player_tracked` | you say so | nothing |

**HP method:** `fixed` (average) or `rolled`, chosen once for the whole
campaign.

Milestone example:

```json
{"mode": "milestone", "hp_method": "fixed",
 "ladder": [{"level": 2, "trigger": "The caravan's fate is discovered"},
            {"level": 3, "trigger": "The toll-keeper's debt is settled"}]}
```

## Then

Claude shows a one-screen summary to confirm, writes the save (revision 1,
session 0), and you start play with `/startsession`, which opens session 1.

Next: [Playing a Session](Playing-a-Session).
