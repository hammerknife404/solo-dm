#!/usr/bin/env python3
"""checkpoint_tool.py - mid-session full save (5e / 2014).

  apply LIVE --out SAVE --recap TEXT [--memory-out PATH] [--now ISO]

LIVE is live_<slug>.json (the live state); SAVE is ledger_<slug>.json.
Bumps ledger_revision once, rotates save_id, sets save_type checkpoint (or
recovery, consuming pending_recovery_save), stamps saved_at = last_state_save
= last_checkpoint, writes session_status active, appends the recap segment,
writes SAVE then syncs LIVE to the same content, and emits the memory record.
Never touches last_session_end, session_number, or session_summaries.

Exit codes: 0 ok, 10 usage/contract (incl. no open session), 13 validation.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import ledger_core as core  # noqa: E402


def apply_checkpoint(ledger: dict, recap: str, stamp: str) -> list[str]:
    core.require_open_session(ledger, "checkpoint")
    notes = core.begin_save(ledger, stamp, "checkpoint", consume_recovery=True)
    sm = ledger["save_metadata"]
    sm["last_checkpoint"] = stamp
    prior = sm.get("session_status")
    sm["session_status"] = "active"
    notes.append(f"session_status: {prior} -> active" if prior != "active" else "session_status: active")
    notes.append(f"saved_at / last_state_save / last_checkpoint: {stamp}")
    pending = ledger.get("pending_session")
    if not isinstance(pending, dict):
        pending = ledger["pending_session"] = {"started_at": stamp, "recap_segments": [],
                                               "unsaved_event_notes": []}
    pending["last_checkpoint_at"] = stamp
    pending.setdefault("recap_segments", []).append(recap)
    if pending.get("unsaved_event_notes"):
        notes.append("unsaved_event_notes cleared -- the recap must cover them: "
                     + " | ".join(pending["unsaved_event_notes"]))
    pending["unsaved_event_notes"] = []
    notes.append(f"pending_session.recap_segments: +1 (now {len(pending['recap_segments'])})")
    return notes


def main() -> int:
    ap = argparse.ArgumentParser(description="Solo DM Engine checkpoint")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("apply")
    p.add_argument("live", help="live_<slug>.json")
    p.add_argument("--out", required=True, help="ledger_<slug>.json")
    p.add_argument("--recap", required=True, help="one recap segment: events since the last save")
    p.add_argument("--memory-out", default=None, help="write the memory record here instead of stdout")
    p.add_argument("--now", default=None)
    args = ap.parse_args()

    if not args.recap.strip():
        raise core.ToolError(core.E_USAGE, "--recap must not be empty")
    ledger = core.load_ledger(args.live)
    live_path = core.require_live_path(ledger, args.live)
    save_path = core.require_save_path(ledger, args.out)
    notes = apply_checkpoint(ledger, args.recap.strip(), core.now_iso(args.now))
    notes += core.write_save_and_live(ledger, save_path, live_path)

    print("=== CHECKPOINT SAVED ===")
    print("\n".join(f"  {n}" for n in notes))
    core.emit_memory_record(ledger, args.memory_out)
    return core.E_OK


if __name__ == "__main__":
    core.run(main)
