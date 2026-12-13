# Development

```
CLAUDE.md                     routing table + invariants (start here)
.claude/skills/<skill>/       SKILL.md + scripts/<tool>.py
engine/lib/                   ledger_core.py, validate_ledger.py (single source)
engine/references/            schema, model, fields, persistence, migration, example
tests/                        end-to-end tests through every CLI
tools/package_skills.py       dist/*.skill for claude.ai
tools/build_bundle.py         dist/solo-dm-engine-<ver>.zip
.github/workflows/ci.yml      tests on every PR (Python 3.10, 3.13)
.github/workflows/release.yml test → bundle → GitHub release
wiki/                         this wiki's source (wiki.yml publishes it on merge)
```

Skills reach `engine/` through **symlinks**, so shared code exists once. The
packagers copy the real files in.

## Invariants

1. The live file is the live state. Only tools mutate it.
2. Only checkpoint, endsession and import write saves.
3. `ledger_revision` goes up by 1 per save, never otherwise.
4. Only `resume` opens a session.
5. Every tool validates and writes atomically; nonzero exit = nothing
   written.
6. Dice come only from `roll_dice.py`, with the target committed first.
7. History is append-only; consumed blind-pool values never change.
8. Level is written only by `levelup_tool.py`; recharge tags drive `/rest`.
9. 2014 rules only.
10. `in_game_datetime` is ISO-8601.

## Work loop

```bash
python3 -m pytest -q tests/        # before every commit
python3 tools/package_skills.py    # .skill files for local upload
python3 tools/build_bundle.py      # the shareable zip
```

- Edit shared code in `engine/lib/`, never in a skill folder.
- A new top-level or character field goes in **both** `ledger-schema.json` and
  `validate_ledger.py`.

## Releasing

**Actions → Release → Run workflow**, version `vX.Y.Z` (or push the tag). It
refuses an existing or malformed version, runs the tests, builds the bundle,
and publishes it with `tools/release-notes.md` plus GitHub's generated
changelog.

## Wiki

Edit `wiki/*.md` in the repo, not the web editor. Merging to `main` publishes
it. Change the wiki in the same PR as any player-visible behavior change.

## Exit-code contract

0 ok · 4 not eligible · 10 usage · 11 not found · 12 conflict · 13 validation
· 14 refused. `sudo classify` returns the class (0-3).
