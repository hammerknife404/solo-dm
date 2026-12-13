# Troubleshooting

**Rule one:** a refused command changed nothing, and your save is safe.

## Exit codes

| Code | Meaning | Usually |
|---|---|---|
| 0 | done | |
| 4 | not eligible / trigger not fired | rest blocked, level not earned yet |
| 10 | usage or file contract | no open session, wrong file name, already ended |
| 11 | not found | typo in a path, item or pool name |
| 12 | rule or patch conflict | an illegal value, or a missing required field |
| 13 | validation failed | the result would break the save |
| 14 | refused by policy | `/sudo` Class 3, or no explicit yes |

## Common messages

| Message | Fix |
|---|---|
| "requires an open session" | `/startsession` first. After `/endsession`, the session is closed |
| "proficiency_bonus does not match level" | the level was changed without `/levelup`. Run `/levelup` |
| "rung N … is not marked reached" | mark it when the fiction meets it (`milestone N`), not before |
| "one long-rest benefit per 24h" | the 24-hour rule. Take a short rest or let time pass |
| "mixed Hit Dice … each entry needs its die" | multiclass: say which die you spend |
| "regains N of M spent Hit Dice … the player chooses" | pick which dice to regain (`hit_dice_regain`) |
| "this ledger is 2.0.0" | an old save. `/startsession` migrates it automatically |
| "NOTE: jsonschema not installed" | harmless. `pip install jsonschema` adds the second check |
| "content_hash mismatch" / "truncated or altered" | that backup copy is damaged, so another candidate is used |

## Claude can't run code

Turn on code execution (claude.ai) or check Python 3.10+ (Claude Code). The
engine won't invent dice or numbers without its tools. That's intended.

## Lost the chat on claude.ai

Open a new chat in the Project → `/startsession`. Play since your last
`/checkpoint` is gone. If you didn't replace the Project file after the last
save and memory is on, the memory record is the newer copy, and recovery
picks it automatically.
