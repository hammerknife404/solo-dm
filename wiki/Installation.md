# Installation

Get `solo-dm-engine-<version>.zip` from
[Releases](https://github.com/hammerknife404/solo-dm/releases/latest) and unzip it:

```
solo-dm-engine/
  START-HERE.md
  DM-STYLE-TEMPLATE.md   DM voice, tone and difficulty: copy and edit
  LICENSE
  claude-ai/             9 .skill files + srd/ (3 SRD files for Project knowledge)
  claude-code/           project folder
```

Pick one path. **Claude Code is recommended**: saves are written for you.
claude.ai needs no terminal, but you put the save file back by hand after
every save.

## claude.ai (browser, desktop or mobile app)

1. **Settings:** turn on code execution / file creation, and Skills.
2. **Upload all 9** `.skill` files from `claude-ai/` (Skills section of
   Settings → Capabilities, or Customize → Skills, depending on app version).
   They share one validator, so mixing versions is not supported. Upgrading
   means replacing all 9.
3. **Create a Project** for the campaign. Add to its knowledge:
   - the **3 SRD files** from `claude-ai/srd/` (level-ups read class tables
     from them)
   - your character sheet, if you have one
   - optional: `DM-STYLE-TEMPLATE.md`, pasted into the Project instructions
     and edited
4. Start a chat in the Project: **"new campaign"**. See
   [Starting a Campaign](Starting-a-Campaign).

> **Important:** on claude.ai the save file has to be put back by hand. After
> `/checkpoint` or `/endsession`, download `ledger_<campaign>.json` and
> **replace** the copy in Project knowledge. See [Saves and Recovery](Saves-and-Recovery).

## Claude Code

Requires Python 3.10+. Optional: `pip install jsonschema` (adds a second
validation layer).

```bash
cd solo-dm-engine/claude-code
claude
```

The skills load automatically from `.claude/skills/`, and the SRD is already in
`srd/`. Say **"new campaign"**. For your own DM style, copy `DM-STYLE-TEMPLATE.md`
to `CLAUDE.local.md` and edit it; Claude Code loads it alongside `CLAUDE.md`,
and git ignores it. Saves go to `campaigns/<slug>/`. Commit them with
git if you like; the live file is git-ignored.

## Upgrading

- **claude.ai:** delete the 9 old skills, upload the 9 new ones. Your save file
  is untouched; older formats are migrated at `/startsession`.
- **Claude Code:** replace the folder, keep `campaigns/`.
