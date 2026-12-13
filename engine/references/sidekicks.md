# Sidekicks

**Rules source.** The sidekick classes (Expert, Spellcaster, Warrior) come from
*Tasha's Cauldron of Everything* (2020). That is the latest official version.
The 2024 core books don't reprint sidekicks, and the 2018 Unearthed Arcana
playtest is superseded. Tasha's is not SRD or Creative Commons content, so this
repo ships none of its text. Supply your own copy:

| Where you play | Put the sidekick chapter here |
|---|---|
| Claude Code | `rules-local/sidekicks.md` (git-ignored; `.pdf` also works) |
| claude.ai Project | `sidekicks.md` in Project knowledge |

The DM never levels or builds a sidekick from memory. With no source
available, the DM says so and stops.

This page covers only what the engine adds on top of the book: bookkeeping for
one player with one sidekick.

## Record

- `sidekick.class`: the book's sidekick class (`Expert`, `Spellcaster`,
  `Warrior`). Sub-choices (warrior role, spellcaster list) go in `features` /
  `spellcasting`, as the book names them.
- `abilities` is required, because each level's HP gain uses CON.
- `hit_dice.die` is the stat block's Hit Die size. `hit_dice.max` equals the
  sidekick level. Drop the stat block's own Hit Dice count, but keep its HP at
  level 1.
- Every pool (Second Wind, spell slots, per-rest features) carries a recharge
  tag so `/rest` refills it. An untagged pool never refills.
- `attacks` (and any spell DC or attack bonus) are restated whenever the
  proficiency bonus rises, at 5/9/13/17. `levelup_tool.py` refuses the patch
  otherwise.

## Advancement

- The sidekick gains a level when the character does. Each level is one apply,
  and it never goes above the character's level. The tool checks both.
- **Joining late.** Build it at level 1 from its stat block per the book. Then
  run one `apply --actor sidekick` per level, up to the character's level, in
  the same scene. Each level gets its own HP gain and choices.
- **HP.** The campaign's `hp_method` covers the sidekick too:
  - `fixed`: die/2 + 1 + CON
  - `rolled`: `roll_dice.py "1dX"`, then pass the result as `hp_gain_roll`

  Minimum 1 HP per level.
- **Choices** the book offers at a level (ASI, expertise, skills, spells,
  role) belong to the player, exactly as for the character.

## At the table

- **Control.** The DM voices the sidekick. In combat it acts on sensible
  tactics of its own unless the player gives orders. The player's style file
  (`CLAUDE.local.md` / Project instructions) can change this.
- **Encounters.** Count the sidekick as a party member of its level when
  sizing a fight. A solo character plus sidekick is a two-person party, not a
  lone hero with a pet.
- **0 HP.** The sidekick makes death saves like the character:
  `state_tool 'death-save success --who sidekick'`.
- **Rests.** It rests with the character and keeps its own `rest_state`. Add
  `--no-sidekick` when it isn't resting with the character.
- **Saves.** The sidekick lives in the ledger. Run `/checkpoint` after its
  level-up, the same as for the character's.
