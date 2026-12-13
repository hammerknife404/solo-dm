# Saves and Recovery

## Three layers

| File | What | Written by |
|---|---|---|
| `ledger_<slug>.json` | **save**: last durable snapshot, with a revision number | `/checkpoint`, `/endsession`, import |
| `live_<slug>.json` | **live**: the campaign during play | every in-play tool |
| state panel | **view**, rendered from live | never stored |

Every save copies live into the save file (and back), so the two match after
a save.

## Session lifecycle

```mermaid
stateDiagram-v2
  [*] --> Inactive: import (session 0)
  Inactive --> Active: /startsession (session +1)
  Active --> Active: /checkpoint
  Active --> Inactive: /endsession
  Active --> Interrupted: chat died, /startsession
  Interrupted --> Active: /checkpoint
```

- The **revision** goes up by 1 per save, never otherwise.
- The **session number** only goes up when `/startsession` opens a closed
  campaign.
- `/endsession` twice can't add a second summary: the second one is refused.

## claude.ai vs Claude Code

| | claude.ai Project | Claude Code |
|---|---|---|
| Save | Project knowledge. **You replace it by hand** after each save | `campaigns/<slug>/` on disk |
| Live | chat sandbox, gone when the chat ends | on disk, survives |
| Backup | memory record in Claude's memory | `memory_<slug>.md` |

## The memory record

Every save also prints a **memory record**: a readable summary plus the
complete save as JSON, with a SHA-256 hash. It's stored verbatim. At
`/startsession` it's parsed and hash-checked, and a truncated or edited copy is
refused.

## Recovery order

When several copies exist (Project save, memory record, an upload):

1. All must be the same campaign.
2. The highest revision wins, then the latest save time.
3. If the winner isn't the Project save, the next save is marked `recovery`,
   so you can see it happened.
4. If only a human-readable summary is newer, it's laid over the newest full
   save, and Claude tells you the recovery is partial.
5. Nothing valid? You get the exact errors. State is **never** rebuilt from
   chat history.

## Rules of thumb

- Checkpoint after anything you'd hate to replay.
- On claude.ai, replace the Project file after `/endsession`, every time.
- Never edit the JSON by hand. Use [`/sudo`](Sudo-Console).
