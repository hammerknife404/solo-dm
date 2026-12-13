# Solo DM Engine: D&D 5e (2014 / SRD 5.1)

Build {VERSION}. Claude is your DM for a solo campaign. Every die is actually
rolled in code, and the whole campaign lives in one save file that is checked
on every write. HP, slots, Hit Dice, rests, level-ups, time and saves come
from tools, never from Claude's memory.

```
claude-ai/              9 .skill files (upload as skills) + srd/ (3 Project files)
claude-code/            the same engine as a project folder for Claude Code
DM-STYLE-TEMPLATE.md    Claude's DM voice, tone and difficulty: copy and edit
```

Pick one path. **Claude Code is the recommended one**: saves are written for
you. claude.ai needs no terminal, but you download and replace the save file
by hand after every save. Full guide: https://github.com/hammerknife404/solo-dm/wiki

## A. claude.ai (browser or app)

1. **Settings:** turn on code execution / file creation, and Skills.
2. **Upload** every `.skill` file in `claude-ai/` as a skill (Skills section of
   Settings → Capabilities, or Customize → Skills, depending on your app
   version). All 9 are required; they share one validator.
3. **Create a Project** for the campaign. Add to its knowledge:
   - the **3 SRD files** in `claude-ai/srd/` (level-ups read class tables
     from them)
   - your character sheet (PDF or export), if you have one
   - with a sidekick: your own copy of the Sidekicks section of *Tasha's
     Cauldron of Everything*, as `sidekicks.md` (not open content, so not
     bundled)
   - optional: paste `DM-STYLE-TEMPLATE.md` into the Project instructions
     and edit it (tone, pacing, lethality). The engine handles rules, not
     voice.
4. In a chat in that Project, say **"new campaign"** (or upload your
   sheet and say **/importcharacter**). Claude asks the setup questions:
   setting, tone, boundaries, milestone or XP, fixed or rolled HP. To skip
   setup, add the 4 files in `claude-ai/starter/` to the Project knowledge
   and say **"start the starter campaign"**.
5. **Saving:** after `/checkpoint` or `/endsession`, Claude gives you
   `ledger_<campaign>.json`. **Download it and replace the copy in the
   Project knowledge.** That file *is* your campaign. If memory is on,
   Claude also stores a hash-checked backup record.
6. Next time, open a new chat in the Project and say **/startsession**.

## B. Claude Code

Needs Python 3.10+. Optional: `pip install jsonschema` (an extra layer of
save validation).

```bash
cd claude-code
claude
```

Then say **"new campaign"**, **"start the starter campaign"** (a ready
level 1 character, see `claude-code/starter/README.md`), or **/startsession**. Saves go to
`campaigns/<slug>/`. The SRD 5.1 is already in `srd/`. For your own DM style, copy `DM-STYLE-TEMPLATE.md` to
`claude-code/CLAUDE.local.md` and edit it (Claude Code loads it with
`CLAUDE.md`; it is git-ignored). Here the skills hold copies of `engine/lib`;
in the source repo they are symlinks.

## Commands

| Say | What happens |
|---|---|
| `/startsession` | load and verify the save, open a session |
| (just play) | damage, healing, slots, items, coin, conditions and time are tracked for you |
| `/rest short` / `/rest long` | interruption check, Hit Dice, recharges, the 24-hour rule |
| `/levelup` | checks you've earned it, then HP, proficiency and resources (multiclass supported) |
| `/checkpoint` | save mid-session |
| `/endsession` | recap and close the session, final save |
| `/importcharacter` | new sheet, or re-import after a level-up outside the game |
| `/sudo ...` | DM override console, only when you type it explicitly |

## Good to know

- 2014 rules only: no 2024 PHB material (no Weapon Mastery, no Heroic
  Inspiration).
- If a tool refuses something, nothing was changed. Claude reports why.
  That's the engine protecting your save, not a bug.
- Never edit the save JSON by hand; use `/sudo` for corrections.
