# Migration

`startsession_tool.py migrate LEDGER --out OUT`. Only 2.1.0 is playable.
Report every printed line to the player; never migrate silently or by hand.

## 2.0.0 → 2.1.0 (de-2024)

1. `heroic_inspiration` → `inspiration` (character and sidekick).
2. `weapon_masteries` removed; non-empty contents kept in
   `legacy_extra.removed_weapon_masteries.<creature>`.
3. `rules_edition` → `"2014"`.
4. 2024 / 5.2 / 5.5 entries leave `approved_sources` for
   `legacy_extra.removed_sources`.
5. `schema_version` → `2.1.0`; `pending_recovery_save` set; `recovery_note`
   says why.

## Pre-2.0.0 (no `schema_version`)

- Versions set; `ledger_revision` defaults to 1.
- A top-level ISO `last_session_end` becomes `save_metadata.last_state_save`
  and `last_session_end`; a non-ISO one is kept in `legacy_extra`.
- Unknown timestamps become the explicit sentinel `1970-01-01T00:00:00+00:00`
  (never "now"), named in `recovery_note`.
- Missing `save_type` → `recovery`, shaped as a checkpoint so it validates.
- Missing arrays/config get placeholder defaults; required
  `campaign_configuration` keys get `"unknown (legacy migration)"` and are
  listed for the player to confirm.
- Unknown top-level keys move to `legacy_extra`; the de-2024 steps above run
  too.
- A ledger still invalid after this (e.g. missing character data) is reported
  with exact errors; it is not patched with invented facts.
