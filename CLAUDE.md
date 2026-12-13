# Solo DM Engine (D&D 5e, 2014 / SRD 5.1)

Skills live in `.claude/skills/<name>/`. Each SKILL.md is the procedure; this
file is only the map. Shared code and docs exist once, in `engine/`.

## Routing

| Player says | Skill | Tool |
|---|---|---|
| `/startsession`, "let's continue" | startsession | `startsession_tool.py` migrate / extract-record / reconcile / overlay-anchor / resume |
| damage, healing, HP-max drains, slots, items, coin, conditions, time, combat start/end, blind pools | state | `state_tool.py LIVE 'op' ...` |
| any roll | diceroll | `roll_dice.py` (only RNG) |
| `/rest short\|long` | rest | `rest_tool.py` plan / apply |
| `/levelup`, milestone or XP reached | levelup | `levelup_tool.py` trigger / plan / apply (`--actor sidekick`) |
| `/sudo ...` (explicit only) | sudo | `sudo_tool.py` |
| `/checkpoint`, after combat / level-up / long rest | checkpoint | `checkpoint_tool.py apply` |
| `/endsession` | endsession | `endsession_tool.py apply` |
| sheet upload, new campaign | importcharacter | `importcharacter_tool.py` new / merge |

## Invariants

1. **The live file is the live state.** `live_<slug>.json` is created by
   `resume` and mutated only by tools. Never hold state in context and
   hand-serialize it; never edit ledger JSON by hand.
2. **Saves are written only by** checkpoint, endsession, and import merge, to
   `ledger_<slug>.json`, which they also copy back over the live file.
3. `ledger_revision` +1 per save, never otherwise. In-play tools never touch it.
4. `session_number` = open or last-closed session; only `resume` opens one.
5. Every tool validates (sanity checker + JSON Schema) and writes atomically;
   a nonzero exit means **nothing was written** -- report the error, do not
   work around it.
6. Dice come only from `roll_dice.py`; commit the DC/AC/purpose first.
7. Append-only history (`session_summaries`, `sudo_overrides`,
   `state_corrections`) never shrinks; consumed blind-pool values never change.
8. Level is written only by `levelup_tool.py`; recharge tags drive `/rest`.
9. 2014 rules only: no `heroic_inspiration`, no `weapon_masteries`.
10. Keep `in_game_datetime` ISO-8601 (e.g. `1492-03-01T08:00`) so time, rests,
    and timed effects are machine-checked.

## Files

```
campaigns/<slug>/ledger_<slug>.json   durable save (commit it)
campaigns/<slug>/live_<slug>.json     live state (git-ignored)
campaigns/<slug>/memory_<slug>.md     memory record (--memory-out)
srd/*.md                              SRD 5.1 rules text, verbatim (see srd/README.md)
rules-local/                          your own non-open rules, e.g. Tasha's sidekicks (git-ignored)
```

`srd/` files are 48k-120k est. tokens each: `grep -n` for the heading and read
only that section, never the whole file. Rulings come from there, not memory.

## References (read when the skill says to)

- `engine/references/ledger-model.md` -- save vs live, session lifecycle, save metadata
- `engine/references/ledger-fields.md` -- field conventions, retcon horizon, blind pools
- `engine/references/persistence.md` -- Claude Code vs claude.ai Projects, memory record
- `engine/references/migration.md` -- 2.0.0 and legacy migration
- `engine/references/sidekicks.md` -- sidekick rules source and engine conventions
- `engine/references/ledger-schema.json`, `example-ledger.json`

Campaign doctrine (tone, pacing, state-display format) lives in the player's
project instructions or `CLAUDE.local.md` (git-ignored); `DM-STYLE-TEMPLATE.md`
is the starting point.

## Maintaining

- Edit shared code in `engine/lib/`; skills symlink to it.
- `python3 -m pytest -q tests/` before committing. CI (`ci.yml`) runs it on every PR
  (Python 3.10 and 3.13).
- `python3 tools/package_skills.py` builds `dist/*.skill` for claude.ai upload.
- `python3 tools/build_bundle.py` builds one shareable zip (skills + project).
- Release: add `tools/changelog/vX.Y.Z.md` (highlights), then Actions → Release
  → Run workflow with `vX.Y.Z` (or push the tag); it tests, builds the zip,
  publishes it with `tools/release-notes.md`, and regenerates the wiki's
  Release-Notes page (`tools/wiki_release_notes.py`, never hand-edited).
- Wiki: edit `wiki/*.md`; merging to main publishes it (`wiki.yml`). Update it
  with any player-visible behavior change.
