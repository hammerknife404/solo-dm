---
name: diceroll
description: >
  Generate real code-executed dice rolls for D&D 5e Solo DM Engine play. Use on
  /diceroll and automatically for every attack, check, save, damage, or secret
  roll. Never invents or adjusts a result.
---

# Dice

`scripts/roll_dice.py` is the only randomness in the engine. Never narrate a
number it did not produce.

## Procedure

1. Decide a roll is warranted.
2. Commit the DC / AC / threshold / purpose **before** rolling. For a hidden
   DC, commit the purpose ("trap check, DC withheld"), not the number.
3. Run it; apply the rule; report raw dice and totals (secret rolls: report
   only the consequence).
4. A completed roll is final. Reroll only for an invalid command or a rule
   that says reroll.

```bash
python3 scripts/roll_dice.py "1d20+7 adv" --commit "AC 16" --label "Longbow"
python3 scripts/roll_dice.py "1d20+6, 1d8+3" --commit "AC 14; damage only on a hit"
python3 scripts/roll_dice.py "4x1d20+2" --commit "DC 13 DEX saves, four goblins"
python3 scripts/roll_dice.py "crit 1d8+3" --commit "critical damage"
python3 scripts/roll_dice.py "pool 8d20" --commit "crypt blind pool" --secret --out pool.json
```

Notation: `NdS±M`, `adv`/`dis`, `khN`/`klN`, `1d%`, `crit` (doubles dice),
`Kx...` independent repeats, comma-separated groups, `pool Nd20`. Bare `Nd20`
with N>1 is rejected (use `Nx1d20` or a keep mode).

## Rules

- Flag natural 1/20 on d20s; apply special effects only where a rule says so
  (no generic fumbles; checks and saves don't auto-succeed on a 20).
- Attack + damage may roll together; damage is ignored on a miss. Never batch
  a roll whose existence depends on an unresolved result (a save that only
  happens on a hit, the next death save).
- Player roll mode: state the committed target and wait for the player's
  total; still use this tool for DM-side and secret rolls.
- Blind pools: always `--out` a file and load it with
  `state_tool.py LIVE 'pool-add ...'`; consume with `'pool-take ...'`.
  Values are never retyped, skipped, reused, or regenerated.
- Results feed state through `state_tool` (damage, heal, death-save), never
  through prose.

If code execution is unavailable, say so; do not substitute a narrated result.
