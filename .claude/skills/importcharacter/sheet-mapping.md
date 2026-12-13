# Sheet extraction and mapping

## Extract

PDFs: AcroForm field values first (e.g. `pypdf`), then page text, then visual
inspection of flattened pages, OCR last. Text/markdown sheets: read directly.
Record the method in `sheet_source.extraction_method`. Don't trust D&D Beyond
field names to be stable; map by value, label, and page context. List
meaningful unmapped non-empty fields instead of dropping them.

## Map everything adjudication needs

- Identity: name, class, subclass, species, background, level.
  `rules_edition` is always `"2014"`.
- Abilities as raw scores; proficiency bonus; saving throw and skill
  modifiers; expertise; passives; initiative; speed (all modes); size; senses;
  languages.
- `hp_max`, AC, attacks (to-hit, damage, properties, range), resistances,
  immunities, vulnerabilities.
- `hp_bonus_per_level`: extra max HP each level beyond Hit Die + CON --
  Dwarven Toughness 1, Tough 2, Draconic Resilience 1 (sum them). Omit when 0.
  Check: `levelup_tool.py hp LEDGER` after import should say OK.
- Features, feats, spellcasting (ability, save DC, attack bonus), known and
  prepared spells, slot maxima, class resources with `max` **and** `recharge`.
- Hit Dice: `{"max": level, "die": "d10"}`. Multiclass: also `classes`
  (`[{class, subclass, level, hit_die}]`, first class taken first; `class` =
  that class) and `hit_dice: {"max": level}` -- the tool builds per-die pools.
- Equipment: stable `id`, `item`, `qty`, weight, equipped, attuned,
  consumable, quest item; currency; carrying capacity.
- Provenance:

  ```json
  "sheet_source": {"origin": "dndbeyond_pdf", "file": "<name>", "extraction_method": "acroform"}
  ```

Unknown values stay null or are listed as unknown; never fabricate.

## 2024 content

There is no 2024 mode. If the sheet has Weapon Mastery, "Heroic Inspiration",
or 2024-only feats, species traits, or subclasses: name each one, propose the
closest 2014 equivalent, and get the player's confirmation before writing.
Where nothing fits, say so and let the player choose. Never convert or drop
silently. Masteries are never recorded or applied; Inspiration is the boolean
`inspiration`.

## Re-import judgment calls

- Prepared spells come from the sheet; item- or campaign-granted spells are
  tracked separately so a re-import doesn't erase them.
- A renamed or ambiguous resource is confirmed with the player before it is
  merged as "the same pool" (spent uses carry) or a new one (starts full).
- Removed spell-slot levels only via `remove_spell_slots`, after confirmation.
- The ledger's inventory is the baseline; the sheet only adds new stable-ID
  items. Ask once about ambiguous differences.
