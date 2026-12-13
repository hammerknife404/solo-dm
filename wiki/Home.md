# Solo DM Engine

Claude runs a solo D&D 5e campaign (2014 rules / SRD 5.1), and the numbers are
real. Every die is rolled in code. Every change to HP, slots, Hit Dice, items
and time goes through a tool. The whole campaign lives in one save file that
is validated on every write.

**[Download the latest release](https://github.com/hammerknife404/solo-dm/releases/latest)**,
unzip it, and open `START-HERE.md`.

## How it works

```mermaid
flowchart LR
  You([You]) -- "play, /rest, /levelup" --> DM[Claude as DM]
  DM -- every roll --> Dice[roll_dice.py]
  DM -- every change --> Live[(live file)]
  Live -- "/checkpoint, /endsession" --> Save[(save file)]
  Save -- /startsession --> Live
```

Claude narrates; the tools keep the numbers. If a tool refuses a change,
nothing was written, and Claude tells you why. That's the engine protecting
your campaign, not a bug.

## Start here

| | |
|---|---|
| **New player** | [Installation](Installation) → [Starting a Campaign](Starting-a-Campaign) → [Playing a Session](Playing-a-Session) |
| **Rules** | [Rests](Rests) · [Leveling Up](Leveling-Up) · [Sudo Console](Sudo-Console) |
| **Your files** | [Saves and Recovery](Saves-and-Recovery) · [Character Sheets](Character-Sheets) · [Ledger Format](Ledger-Format) |
| **Help** | [Commands](Commands) · [Troubleshooting](Troubleshooting) |
| **Contributing** | [Development](Development) |

## What it is not

- Not 2024 rules: no Weapon Mastery, no Heroic Inspiration, no 2024 species
  or feats.
- Not the whole of 5e: the SRD 5.1 ships with it (one subclass per class,
  one feat). Level-ups read class tables from that text, so a class or
  subclass from another book works if you add its table the same way.
- It doesn't write the story. Tone, pacing and style come from you (Project
  instructions) and Claude.
