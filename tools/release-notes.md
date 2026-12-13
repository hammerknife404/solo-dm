A solo D&D 5e (2014 / SRD 5.1) campaign engine for Claude. Every die is actually rolled in code, the campaign lives in one save file that's validated on every write, and HP, slots, Hit Dice, rests, level-ups and time come from tools, not from Claude's memory.

## Download
**`solo-dm-engine-{VERSION}.zip`** (below). Unzip and open `START-HERE.md`. Full guide: the [wiki](https://github.com/hammerknife404/solo-dm/wiki).

```
solo-dm-engine/
  START-HERE.md   setup for both paths + command list
  claude-ai/      9 .skill files (upload all) + srd/ (3 SRD files for Project knowledge)
  claude-code/    the same engine as a project folder for Claude Code
```

## Quick start
- **claude.ai:** enable code execution and Skills, upload all 9 `.skill` files, make a Project, add the 3 SRD files from `claude-ai/srd/` (and your sheet), then say "new campaign". After each `/checkpoint` or `/endsession`, download `ledger_<campaign>.json` and replace the copy in the Project.
- **Claude Code:** `cd claude-code && claude`, then "new campaign". Python 3.10+.

## Commands
`/startsession` · `/rest short|long` · `/levelup` · `/checkpoint` · `/endsession` · `/importcharacter` · `/sudo` (explicit only). Damage, slots, items, coin, conditions and time are tracked during play.

## Included
- Live-file model: in-play changes survive a dead chat. Saves are revisioned and hash-checked, with a memory-record backup and recovery at `/startsession`.
- Rests driven by recharge tags, with a 24-hour gate and clock advance. The sidekick rests too.
- Level-ups for milestone, XP or player-tracked advancement; fixed or rolled HP; sidekick support; **multiclass Hit Dice**.
- DM override console with permission levels, an append-only audit trail and revert.
- Re-import that preserves campaign state (damage, spent resources, consumed items).

## Not included
- The SRD 5.1 text: add it yourself (level-ups read class tables from it).
- A DM style guide: the engine handles rules; tone and pacing are up to you (project instructions).

2014 rules only: no 2024 PHB material.
