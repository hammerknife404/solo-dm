# Starter campaign: Coldwater Delve

A ready-to-play level 1 character and opening, for when you'd rather roll
dice than fill in a sheet. Everything is SRD 5.1 (2014).

## The hook

The miners of Coldwater Delve broke into a sealed shaft three days ago, and
since then two have come home with no memory of the dark and one has not
come home at all. The mine's owner has asked your shrine for a priest who
can walk where the lamps go out. You stand at the adit mouth at first light,
and the canary in its cage has stopped singing.

## The character

**Hesk Ironvow**, hill dwarf Life cleric 1, acolyte. Built with the standard
array, so nothing is rolled or invented.

| | |
|---|---|
| HP / AC | 12 / 18 (chain mail, shield) |
| Abilities | STR 13 · DEX 8 · CON 16 · INT 10 · WIS 16 · CHA 12 |
| Attacks | warhammer +3 (1d8+1) · light crossbow +1 (1d8-1) · *sacred flame* DC 13 (1d8) |
| Spells | 2 first-level slots; *bless* and *cure wounds* always prepared, plus *healing word*, *guiding bolt*, *shield of faith*, *detect magic*; cantrips *guidance*, *sacred flame*, *spare the dying* |
| Why solo-friendly | heavy armor, self-healing (Disciple of Life adds 2 + slot level), poison resistance, darkvision |

## Files

| File | What it is |
|---|---|
| `character.json` | the sheet, in engine format |
| `setup.json` | opening scene, NPCs, two quests, one threat clock, tone and boundaries |
| `advancement.json` | milestone leveling: level 2 at the sealed shaft, level 3 when Tamsin's fate is known; fixed HP |

## Start it

Say **"start the starter campaign"**. Claude shows the summary, asks
whether to keep the defaults (milestone leveling, fixed HP, the content
boundaries in `setup.json`), and then imports it:

```bash
python3 .claude/skills/importcharacter/scripts/importcharacter_tool.py new \
  --character starter/character.json --setup starter/setup.json \
  --advancement starter/advancement.json \
  --slug coldwater --name "Coldwater Delve" --out campaigns/coldwater/ledger_coldwater.json
```

Then **/startsession**. On claude.ai the three files and this README are in the release
zip under `claude-ai/starter/`: add them to the Project knowledge first.

Want a different character in the same opening? Keep `setup.json` and
`advancement.json`, and build or import your own sheet instead.
