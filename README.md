# solo-dm

**Claude runs your solo D&D 5e campaign, and the numbers are real.**

Every die is rolled in code. Every change to HP, spell slots, Hit Dice, items
and time goes through a tool, never Claude's memory. The whole campaign lives
in one save file that is validated on every write, so session 12 has the same
numbers session 1 left behind.

2014 rules / SRD 5.1 · one character plus an optional sidekick · Claude Code
(recommended) or claude.ai

## What it looks like

One exchange from a test campaign. The DM prose is written for this example;
every tool line is real, unedited output.

> **You:** I loose an arrow at the bandit captain, then mark him with Hunter's Mark.

```text
$ roll_dice.py "1d20+7, 1d8+3" --commit "Longbow vs bandit captain AC 15"
commit=Longbow vs bandit captain AC 15
1d20+7 -> [16] +7 = 23
1d8+3 -> [8] +3 = 11

$ state_tool.py live_greywater.json 'spend spell_slots.1' "concentration Hunter's Mark"
  character.spell_slots.1: 3->2/3
  character: concentrating on "Hunter's Mark"
```

> **DM:** The shaft takes him under the collarbone. He snarls, breaks cover,
> and his blade opens your forearm on the way past.

```text
$ state_tool.py live_greywater.json 'damage 11'
  character: 11 damage
  character: CONCENTRATION CHECK on "Hunter's Mark": CON save DC 10 (roll via roll_dice.py; on failure 'concentration clear')
  character: HP 34->23/34

$ roll_dice.py "1d20+2" --commit "CON save DC 10, concentration on Hunter's Mark"
1d20+2 -> [2] +2 = 4

$ state_tool.py live_greywater.json 'concentration clear'
  character: concentration on "Hunter's Mark" ended
```

> **DM:** The mark slips away as the pain lands. 23 of 34 HP, two of three 1st-level
> slots left. He's bleeding, and so are you.

The target is committed before the die is rolled. A failed save is a failed
save. If a tool refuses a change, nothing was written and Claude tells you why.

## Get started

**[Download the latest release](https://github.com/hammerknife404/solo-dm/releases/latest)**,
unzip it, and open `START-HERE.md`. It has two paths:

| | Claude Code (recommended) | claude.ai (no terminal) |
|---|---|---|
| Setup | open the folder, run `claude` | upload 9 `.skill` files, make a Project |
| Saving | automatic, to `campaigns/<slug>/` | **manual:** download the save after each `/checkpoint` or `/endsession` and replace the copy in Project knowledge |
| Engine updates | pull or re-unzip | re-upload all 9 skills |

Then say **"new campaign"** (or upload a character sheet and say
`/importcharacter`), and **`/startsession`** each time you sit down to play.
To skip setup entirely, say **"start the starter campaign"**: a level 1
dwarf cleric and an opening hook, ready to go ([`starter/`](starter/)).

Claude's DM voice is yours to set. Copy [`DM-STYLE-TEMPLATE.md`](DM-STYLE-TEMPLATE.md)
into your project instructions (claude.ai) or `CLAUDE.local.md` (Claude Code)
and edit it. The engine handles rules, not tone.

Full guide: **[the wiki](https://github.com/hammerknife404/solo-dm/wiki)**:
[Commands](https://github.com/hammerknife404/solo-dm/wiki/Commands) ·
[Playing a Session](https://github.com/hammerknife404/solo-dm/wiki/Playing-a-Session) ·
[Troubleshooting](https://github.com/hammerknife404/solo-dm/wiki/Troubleshooting).

## What it is not

- Not 2024 rules: no Weapon Mastery, no Heroic Inspiration.
- Not a party simulator: one PC and at most one sidekick.
- Rules come from the SRD 5.1 text in [`srd/`](srd/), not Claude's memory.
  Anything outside the SRD (other subclasses, most feats, Tasha's sidekick
  classes) you supply yourself, in the git-ignored [`rules-local/`](rules-local/).

## Contributing

Layout, invariants and the test/release loop are in
[`CLAUDE.md`](CLAUDE.md) and the wiki's
[Development](https://github.com/hammerknife404/solo-dm/wiki/Development)
page. Run `python3 -m pytest -q tests/` before committing.

## License

Code: [MIT](LICENSE).

This work includes material taken from the System Reference Document 5.1
("SRD 5.1") by Wizards of the Coast LLC, available at
https://dnd.wizards.com/resources/systems-reference-document. The SRD 5.1 is
licensed under the Creative Commons Attribution 4.0 International License,
available at https://creativecommons.org/licenses/by/4.0/legalcode.
