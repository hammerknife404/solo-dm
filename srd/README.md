# SRD 5.1 (2014)

The System Reference Document 5.1 as Markdown: the rules source the engine
reads instead of Claude's memory (class tables at level-up, spells, monsters,
items, conditions). Kept verbatim; never edit these files to change a rule.
House rules go in the ledger's `house_rules`.

| File | Contents | Size (est. tokens) |
|---|---|---|
| `01-races-and-classes.md` | races, 12 classes with level tables, multiclassing, XP/advancement | ~48k |
| `02-equipment-and-rules.md` | equipment, feats, ability checks, adventuring, resting, combat, spellcasting, spell lists, traps/diseases/poisons, conditions, planes | ~61k |
| `03-spells.md` | all spell descriptions, A-Z | ~82k |
| `04-magic-items.md` | magic items, A-Z | ~50k |
| `05-monsters.md` | monster rules and stat blocks, creatures, NPCs | ~120k |

**Search, don't load.** Each file is far too large to read whole. Find the
heading and read only that section:

```bash
grep -n '^# Fighter' srd/01-races-and-classes.md      # class (then its level table)
grep -n '^### Bless$' srd/03-spells.md                 # spell
grep -n '^### Ghoul$' srd/05-monsters.md               # stat block
```

Not in the SRD, so not here: sidekick classes (Warrior/Expert/Spellcaster),
subclasses beyond one per class, most feats (only Grappler), and any 2024
material.

On claude.ai the release bundle carries the same text as 3 files for Project
knowledge (`claude-ai/srd/`), built from these by `tools/build_bundle.py`.

This work includes material taken from the System Reference Document 5.1
("SRD 5.1") by Wizards of the Coast LLC and available at
https://dnd.wizards.com/resources/systems-reference-document. The SRD 5.1 is
licensed under the Creative Commons Attribution 4.0 International License
available at https://creativecommons.org/licenses/by/4.0/legalcode.
