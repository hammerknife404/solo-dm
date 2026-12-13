# Commands

| Command | Does | Notes |
|---|---|---|
| `/startsession` | load, verify, migrate, open a session, recap | also "let's continue" |
| `/checkpoint` | full save mid-session | no time passes |
| `/endsession` | summary, close the session, final save | refuses if already closed |
| `/rest short` / `/rest long` | interruption check, then recovery | see [Rests](Rests) |
| `/levelup` | verify the trigger, then HP / PB / pools / features | see [Leveling Up](Leveling-Up) |
| `/importcharacter` | new campaign from a sheet, or re-import | see [Character Sheets](Character-Sheets) |
| `/sudo <verb> <path> [value]` | DM override console | explicit only; see [Sudo Console](Sudo-Console) |
| `/diceroll <notation>` | a manual roll | rolls also happen automatically |

## Natural language works

| You say | Claude runs |
|---|---|
| "I drink a healing potion" | roll 2d4+2 → `heal`, `item potion-healing -1` |
| "We buy rope, 1gp" | `coin -1gp` |
| "I cast Hunter's Mark" | `spend spell_slots.1`, `effect add Hunter's Mark --for 1h --concentration` |
| "I read the False Life scroll" | `item scroll-false-life -1`, roll 1d4+4 → `effect add False Life --for 1h --temp-hp 7` |
| "The mage dispels my Bless" | `effect end Bless` |
| "We camp for the night" | `/rest long` |
| "Wait, I had 22 HP, not 11" | `/sudo set character.hp_current 22` (asks why) |

## Dice notation

`1d20+7 adv` · `1d20-1 dis` · `4d6kh3` · `crit 1d8+3` (doubles dice) ·
`4x1d20+2` (four separate rolls) · `1d20+6, 1d8+3` (attack and damage) ·
`1d%` · `pool 8d20` (blind pool).
