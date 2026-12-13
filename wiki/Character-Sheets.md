# Character Sheets

Claude maps the sheet; the tool does the arithmetic and the write.

## First import

Mapped from the sheet: identity, raw ability scores, proficiency bonus, saves,
skills, passives, AC, HP max, attacks, features, feats, spellcasting, slots,
Hit Dice, class resources, equipment, and currency.

- **Every class resource needs a recharge tag** (`short rest`, `long rest`,
  `dawn`, ...). Rests read it.
- Equipment gets a stable `id` per item.
- Anything 2024-only on the sheet is named and resolved with you first.

## Multiclass sheets

List each class with its level and hit die. `class` is the first class you
took:

```json
"class": "Fighter",
"classes": [{"class": "Fighter", "level": 3, "hit_die": "d10"},
            {"class": "Wizard", "subclass": "Evocation", "level": 2, "hit_die": "d6"}],
"hit_dice": {"max": 5}
```

The tool builds a Hit Dice pool for each die.

## Re-import (leveled or changed outside the game)

A **merge**, never a replacement:

| Replaced from the sheet | Merged (spent stays spent) | Never touched |
|---|---|---|
| abilities, PB, saves, skills, features, feats, attacks, spellcasting, AC, senses, ... | level, HP max (damage carries over), Hit Dice, slots, resources | current HP (only damage carries across a new max), conditions, coin, existing inventory, inspiration, rest state, advancement, name, class |

- New items are added only if their `id` is new. A stale sheet never brings
  back drunk potions or spent arrows.
- A level increase still needs its trigger: milestone reached, or XP
  threshold met.
- A level drop is refused, because that's a DM decision (`/sudo`).
- Multiclass: send `classes` with the new per-class levels. The new Hit Die
  lands on the right die.
