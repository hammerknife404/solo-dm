#!/usr/bin/env python3
"""endsession_tool.py - formal session-end save (5e / 2014).

  apply LIVE --out SAVE --summary TEXT [--memory-out PATH] [--now ISO]

Refuses unless a session is open (so a double /endsession cannot append a
second summary). Bumps ledger_revision once, rotates save_id, sets save_type
session_end (or recovery), stamps saved_at = last_state_save =
last_session_end, writes session_status inactive, appends exactly one
session_summaries entry for the CURRENT session_number (never increments it;
resume does), clears pending_session, writes SAVE then syncs LIVE.

Exit codes: 0 ok, 10 usage/contract (incl. already ended), 13 validation.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import ledger_core as core  # noqa: E402


def apply_endsession(ledger: dict, summary: str, stamp: str) -> list[str]:
    core.require_open_session(ledger, "endsession")
    sm = ledger["save_metadata"]
    notes: list[str] = []

    number = core.current_session(ledger)
    used = [s.get("session") for s in ledger.get("session_summaries") or []
            if isinstance(s, dict) and isinstance(s.get("session"), int)]
    if number < 1 or (used and number <= max(used)):
        fixed = max(used + [0]) + 1
        notes.append(f"session_number: {number} -> {fixed} (summary for session {number} already "
                     "exists or numbering predates this engine; repaired so the log stays unique)")
        sm["session_number"] = number = fixed

    notes += core.begin_save(ledger, stamp, "session_end", consume_recovery=True)
    sm["last_session_end"] = stamp
    sm["session_status"] = "inactive"
    notes.append(f"saved_at / last_state_save / last_session_end: {stamp}")
    notes.append(f"session_status: inactive (session {number} closed)")

    pending = ledger.get("pending_session") or {}
    ledger.setdefault("session_summaries", []).append({
        "session": number,
        "date": ledger.get("in_game_datetime") or "unknown",
        "started_at": pending.get("started_at"),
        "ended_at": stamp,
        "summary": summary,
    })
    notes.append(f"session_summaries: appended session {number}")
    if pending.get("recap_segments"):
        notes.append(f"pending_session: cleared ({len(pending['recap_segments'])} recap segments "
                     "folded into the summary)")
    ledger["pending_session"] = None
    if ledger.get("combat_state"):
        notes.append("NOTE: combat_state is still active; it is saved as-is and resumes next session")
    return notes


def main() -> int:
    ap = argparse.ArgumentParser(description="Solo DM Engine session end")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("apply")
    p.add_argument("live", help="live_<slug>.json")
    p.add_argument("--out", required=True, help="ledger_<slug>.json")
    p.add_argument("--summary", required=True, help="3-5 sentence session summary")
    p.add_argument("--memory-out", default=None)
    p.add_argument("--now", default=None)
    args = ap.parse_args()

    if not args.summary.strip():
        raise core.ToolError(core.E_USAGE, "--summary must not be empty")
    ledger = core.load_ledger(args.live)
    live_path = core.require_live_path(ledger, args.live)
    save_path = core.require_save_path(ledger, args.out)
    notes = apply_endsession(ledger, args.summary.strip(), core.now_iso(args.now))
    notes += core.write_save_and_live(ledger, save_path, live_path)

    print("=== SESSION ENDED ===")
    print("\n".join(f"  {n}" for n in notes))
    core.emit_memory_record(ledger, args.memory_out)
    return core.E_OK


if __name__ == "__main__":
    core.run(main)
