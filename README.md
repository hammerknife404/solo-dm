# solo-dm

Skills and deterministic tooling for running a solo D&D 5e (2014 / SRD 5.1)
campaign with Claude.

```
CLAUDE.md                 routing table + invariants (start here)
.claude/skills/<skill>/   SKILL.md + scripts/<tool>.py (symlinks into engine/)
engine/lib/               ledger_core.py, validate_ledger.py  (single source)
engine/references/        schema, model, fields, persistence, migration, example ledger
tests/                    end-to-end tests: python3 -m pytest -q tests/
tools/package_skills.py   builds dist/*.skill for claude.ai upload
tools/build_bundle.py     builds dist/solo-dm-engine-<ver>.zip to share (both paths)
.github/workflows/release.yml  Actions -> Release -> Run workflow (vX.Y.Z): test, build, publish
wiki/                     GitHub wiki source; published by .github/workflows/wiki.yml on merge
campaigns/<slug>/         ledger_<slug>.json (save), live_<slug>.json (live)
```

Skills: startsession, state, diceroll, rest, levelup, sudo, checkpoint,
endsession, importcharacter.

## claude.ai

```bash
python3 tools/package_skills.py
```

Upload each `dist/<skill>.skill`. The zips carry real copies of the shared
engine files, so rebuild and re-upload after any change under `engine/`.

## Claude Code

Open the repo; the skills under `.claude/skills/` load automatically. Campaign
files go in `campaigns/<slug>/`; commit the save and memory record after
checkpoints and session ends.

Requires Python 3.10+. `jsonschema` is optional (the built-in checker always
runs; the JSON Schema layer runs when it is installed).
