# Ledger model: save, live, session lifecycle

Schema v2.1.0, engine 5. Machine contract: `ledger-schema.json`. Executable
checks: `validate_ledger.py` (run by every tool on every write).

## Three layers

```
ledger_<slug>.json   SAVE     last durable snapshot. Written only by checkpoint,
                              endsession, import (new/merge). Has a revision.
live_<slug>.json     LIVE     the campaign during play. Created by resume, mutated
                              in place by state/rest/levelup/sudo. Same revision
                              as the save it came from until the next save.
state display        VIEW     rendered from LIVE (`state_tool.py LIVE show`).
                              Never a separate database.
```

The model never re-types state into JSON. Every change goes through a tool
that edits LIVE; every save copies LIVE into SAVE (and back, so both match).

## Session lifecycle

```
 importcharacter new           resume                    checkpoint (any number)
 ──────────────────► INACTIVE ─────────► ACTIVE ──────────────────┐
     session 0          ▲     session+1   │  ▲                     │
                        │                 │  └─────────────────────┘
                        │   endsession    │
                        └─────────────────┘  (session number unchanged)

 chat dies while ACTIVE ──► resume ──► INTERRUPTED (same session) ──checkpoint──► ACTIVE
 pending_recovery_save  ──► resume ──► RECOVERY    (same/next)    ──checkpoint──► ACTIVE
```

| Field | Rule |
|---|---|
| `session_number` | Session currently open, or last closed. 0 = never opened. Only `resume` increments it, and only from INACTIVE. |
| `session_status` | `inactive` (closed), `active` (open; a SAVE in this state means the chat ended without /endsession), `interrupted` / `recovery` (set by resume; first checkpoint writes `active`). |
| `pending_session` | Object while open, `null` while inactive (validator enforces). Holds `recap_segments` and `unsaved_event_notes`. |
| `ledger_revision` | +1 per save. Never written by hand, by /sudo, or by in-play tools. |
| `save_id` | New on every save. |
| `save_type` | `initial`, `import`, `checkpoint`, `session_end`, `recovery`. |
| `last_state_save` | Staleness key (with revision). Compare parsed datetimes, never strings. |
| `last_checkpoint` / `last_session_end` | Equal to `last_state_save` on the save that wrote them. A recovery save satisfies one of the two. |
| `pending_recovery_save` | Set by migrate / reconcile (non-primary winner) / overlay-anchor. The next checkpoint or endsession writes `save_type: recovery` and clears it. |
| `content_hash` | SHA-256 of canonical JSON without the hash. Proves a recovery copy is intact. |

## What resume picks as the baseline

1. A live file exists, belongs to the same campaign, is valid, has an open
   session, revision >= the save, and differs from the save → **LIVE wins**: it
   holds in-play changes that were never checkpointed. (`--discard-live` to drop.)
2. Otherwise → the save file.

## Exit codes (all tools)

| Code | Meaning |
|---|---|
| 0 | done (`sudo classify` returns the class 0-3 instead) |
| 4 | not eligible / trigger not fired |
| 10 | usage or file contract (wrong filename, no open session, already ended) |
| 11 | path / item / pool not found |
| 12 | patch or rule conflict |
| 13 | validation failed |
| 14 | refused by policy (sudo) |

Any nonzero exit: **nothing was written.**
