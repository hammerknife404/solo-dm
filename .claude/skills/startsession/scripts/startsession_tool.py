#!/usr/bin/env python3
"""startsession_tool.py - deterministic load-time operations (5e / 2014).

The model locates candidate files and picks the campaign; this tool owns
everything after that.

  migrate LEDGER --out OUT
        2.0.0 -> 2.1.0, or pre-2.0.0 legacy -> 2.1.0. No-op on 2.1.0.

  extract-record MEMORY_RECORD.md --out OUT
        parse a CAMPAIGN MEMORY RECORD, verify header + content hash, and
        write its RECOVERY_SNAPSHOT_JSON as a candidate ledger file.

  reconcile --candidate PATH[:LABEL] ... --out OUT [--no-primary]
        pick the winner by ledger_revision, then last_state_save (parsed, not
        string-compared). First candidate = primary (project ledger); ties
        prefer it. A non-primary winner is flagged pending_recovery_save.
        All candidates must share one campaign_slug.

  overlay-anchor LEDGER --anchor ANCHOR.json --out OUT
        apply only fields explicitly present in a legacy human anchor onto a
        stale ledger. Provenance and append-only fields are refused.

  resume SAVE --live LIVE [--discard-live] [--now ISO]
        build the live file for this chat (see references/persistence.md).
        Opens session N+1 when the baseline is inactive; reopens session N as
        interrupted/recovery when it was left open.

Exit codes: 0 ok, 10 usage/contract, 12 refused overlay field, 13 validation.
"""

from __future__ import annotations

import argparse
import copy
import re
import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).parent))
import ledger_core as core  # noqa: E402
from validate_ledger import KNOWN_TOP_LEVEL_KEYS  # noqa: E402


# ---------------------------------------------------------------------------
# migrate
# ---------------------------------------------------------------------------

def _de_2024(ledger: dict, notes: list[str]) -> None:
    legacy_extra = ledger.setdefault("legacy_extra", {})
    for key in ("character", "sidekick"):
        creature = ledger.get(key)
        if not isinstance(creature, dict):
            continue
        if "heroic_inspiration" in creature:
            value = creature.pop("heroic_inspiration")
            creature.setdefault("inspiration", bool(value))
            notes.append(f"{key}.heroic_inspiration -> {key}.inspiration")
        if "weapon_masteries" in creature:
            wm = creature.pop("weapon_masteries")
            if wm:
                legacy_extra.setdefault("removed_weapon_masteries", {})[key] = wm
                notes.append(f"{key}.weapon_masteries removed; preserved in "
                             f"legacy_extra.removed_weapon_masteries.{key}")
            else:
                notes.append(f"{key}.weapon_masteries removed (was empty)")
        if creature.get("rules_edition") != "2014":
            notes.append(f"{key}.rules_edition set to '2014' (was {creature.get('rules_edition')!r})")
            creature["rules_edition"] = "2014"
    sources = (ledger.get("campaign_configuration") or {}).get("approved_sources")
    if isinstance(sources, list):
        removed = [s for s in sources if isinstance(s, str) and re.search(r"2024|5\.2|5\.5", s)]
        if removed:
            ledger["campaign_configuration"]["approved_sources"] = [s for s in sources if s not in removed]
            legacy_extra.setdefault("removed_sources", []).extend(removed)
            notes.append(f"approved_sources: removed 2024-era {removed!r} -> legacy_extra.removed_sources")
    if not legacy_extra:
        ledger.pop("legacy_extra")


def _flag_recovery(ledger: dict, notes: list[str], why: str) -> None:
    sm = ledger.setdefault("save_metadata", {})
    sm["pending_recovery_save"] = True
    sm["recovery_note"] = why
    notes.append("pending_recovery_save: true (next checkpoint/endsession writes save_type recovery)")


def migrate_2_0(ledger: dict) -> list[str]:
    notes: list[str] = []
    _de_2024(ledger, notes)
    ledger["schema_version"] = "2.1.0"
    notes.append("schema_version: 2.0.0 -> 2.1.0")
    _flag_recovery(ledger, notes, "migrated 2.0.0 -> 2.1.0")
    return notes


LEGACY_CONFIG_DEFAULTS = {
    "setting": "unknown (legacy migration)", "genre": [], "tone": "unknown (legacy migration)",
    "structure": "unknown (legacy migration)", "lethality": "unknown (legacy migration)",
    "unbalanced_threats": False, "approved_sources": ["SRD 5.1"],
    "legacy_material_policy": "unknown (legacy migration)",
}


def migrate_legacy(ledger: dict) -> list[str]:
    notes: list[str] = []
    unknown: list[str] = []
    ledger["schema_version"], ledger["engine_version"] = "2.1.0", "5"
    notes.append("schema_version/engine_version: set to 2.1.0 / 5 (unversioned legacy ledger)")
    if not isinstance(ledger.get("ledger_revision"), int) or isinstance(ledger.get("ledger_revision"), bool):
        ledger["ledger_revision"] = 1
        notes.append("ledger_revision: defaulted to 1")

    sm = ledger.setdefault("save_metadata", {})
    legacy_end = ledger.pop("last_session_end", None)
    if core.parse_ts(legacy_end) and not sm.get("last_state_save"):
        sm["last_state_save"] = sm["last_session_end"] = legacy_end
        notes.append(f"top-level last_session_end {legacy_end!r} -> save_metadata.last_state_save "
                     "and last_session_end")
    elif legacy_end is not None:
        ledger.setdefault("legacy_extra", {})["last_session_end"] = legacy_end
        notes.append("top-level last_session_end was not ISO-8601; kept in legacy_extra")
    if not core.parse_ts(sm.get("last_state_save")):
        sm["last_state_save"] = sm.get("saved_at") if core.parse_ts(sm.get("saved_at")) else core.SENTINEL_TS
        if sm["last_state_save"] == core.SENTINEL_TS:
            unknown.append("last_state_save")
    if not core.parse_ts(sm.get("saved_at")):
        sm["saved_at"] = sm["last_state_save"]
    sm.setdefault("save_id", f"save-legacy-r{ledger['ledger_revision']}")
    if "session_status" not in sm:
        sm["session_status"] = "active" if isinstance(ledger.get("pending_session"), dict) else "inactive"
        notes.append(f"session_status: defaulted to {sm['session_status']!r}")
    sm.setdefault("session_number", 0)
    if "save_type" not in sm:
        # A recovery save must look like a checkpoint or a session end; when
        # no formal end is recorded, it is shaped as a checkpoint.
        sm["save_type"] = "recovery"
        if sm.get("last_session_end") != sm["last_state_save"]:
            sm["last_checkpoint"] = sm["last_state_save"]
        notes.append("save_type: defaulted to 'recovery'")
    if sm.get("session_status") == "inactive" and ledger.get("pending_session") is not None:
        ledger.setdefault("legacy_extra", {})["pending_session"] = ledger.pop("pending_session")
        notes.append("pending_session on an inactive ledger moved to legacy_extra.pending_session")

    defaults = {
        "npcs": [], "factions": [], "quests": [], "clocks_and_threats": [],
        "unresolved_rulings": [], "session_summaries": [], "sudo_overrides": [],
        "state_corrections": [], "house_rules": [],
        "in_game_datetime": "unknown", "current_location": "unknown", "main_objective": "unknown",
        "campaign_name": ledger.get("campaign_slug", "unknown"),
        "content_boundaries": {"fade_to_black": [], "prohibited": [], "ask_first": []},
        "narrative_preferences": {"detail_level": "high", "exploration_granularity": "purposeful",
                                  "travel_compression": "moderate", "grid_preference": "cartesian",
                                  "roll_mode": "engine"},
    }
    for key, default in defaults.items():
        if key not in ledger:
            ledger[key] = copy.deepcopy(default)
            notes.append(f"{key}: placeholder default added")
    config = ledger.setdefault("campaign_configuration", {})
    for key, default in LEGACY_CONFIG_DEFAULTS.items():
        if key not in config:
            config[key] = copy.deepcopy(default)
            unknown.append(f"campaign_configuration.{key}")
    for key in ("fade_to_black", "prohibited"):
        ledger["content_boundaries"].setdefault(key, [])

    for key in list(ledger):
        if key not in KNOWN_TOP_LEVEL_KEYS:
            ledger.setdefault("legacy_extra", {})[key] = ledger.pop(key)
            notes.append(f"{key}: unrecognized top-level field -> legacy_extra.{key}")

    _de_2024(ledger, notes)
    if unknown:
        notes.append(f"placeholders (ask the player to confirm): {', '.join(unknown)}")
    _flag_recovery(ledger, notes, "legacy migration; placeholders: " + (", ".join(unknown) or "none"))
    return notes


def cmd_migrate(args) -> int:
    ledger = core.load_ledger(args.ledger)
    version = ledger.get("schema_version")
    if version == "2.1.0":
        notes = ["schema_version is already 2.1.0; nothing migrated"]
    elif version == "2.0.0":
        notes = migrate_2_0(ledger)
    elif version is None:
        notes = migrate_legacy(ledger)
    else:
        raise core.ToolError(core.E_USAGE, f"unrecognized schema_version {version!r}")
    core.write_or_raise(ledger, args.out)
    print("=== MIGRATION ===")
    print("\n".join(f"  {n}" for n in notes))
    print(f"\nWritten to {args.out}. Report every line above to the player.")
    return core.E_OK


# ---------------------------------------------------------------------------
# extract-record
# ---------------------------------------------------------------------------

def cmd_extract(args) -> int:
    text = Path(args.record).read_text(encoding="utf-8")
    ledger = core.parse_memory_record(text)
    core.write_or_raise(ledger, args.out)
    sm = ledger["save_metadata"]
    print(f"=== RECORD EXTRACTED ===\n  {ledger['campaign_slug']} revision {ledger['ledger_revision']}, "
          f"last_state_save {sm['last_state_save']}, hash verified\n\nWritten to {args.out}. "
          "Pass it to `reconcile` as a candidate.")
    return core.E_OK


# ---------------------------------------------------------------------------
# reconcile
# ---------------------------------------------------------------------------

def _split_candidate(spec: str) -> tuple[str, str]:
    path, sep, label = spec.rpartition(":")
    if not sep or not path or "/" in label or not label:
        return spec, Path(spec).stem
    return path, label


def cmd_reconcile(args) -> int:
    valid: list[tuple[str, dict, str]] = []
    primary_label = None
    for i, spec in enumerate(args.candidate):
        path, label = _split_candidate(spec)
        if i == 0 and not args.no_primary:
            primary_label = label
        try:
            data = core.load_ledger(path)
        except core.ToolError as exc:
            print(f"note: {label}: {exc}", file=sys.stderr)
            continue
        problems = core.validate_full(data)
        hash_problem = core.verify_content_hash(data)
        if problems or hash_problem:
            print(f"note: {label} ({path}) skipped:", file=sys.stderr)
            for p in problems + ([hash_problem] if hash_problem else []):
                print(f"  - {p}", file=sys.stderr)
            continue
        valid.append((label, data, path))

    if not valid:
        raise core.ToolError(core.E_USAGE, "no valid candidate ledger among the inputs")
    slugs = {d.get("campaign_slug") for _, d, _ in valid}
    if len(slugs) > 1:
        raise core.ToolError(core.E_USAGE, f"candidates belong to different campaigns {sorted(slugs)}; "
                             "pass only one campaign's candidates (a newer file from another "
                             "campaign must never win)")

    def score(item):
        _, data, _ = item
        ts = core.parse_ts((data.get("save_metadata") or {}).get("last_state_save"))
        return (data.get("ledger_revision", -1), ts.timestamp() if ts else float("-inf"))

    best = max(score(v) for v in valid)
    tied = [v for v in valid if score(v) == best]
    winner = next((v for v in tied if v[0] == primary_label), tied[0])

    print("=== RECONCILE ===")
    for item in valid:
        label, data, path = item
        sm = data.get("save_metadata") or {}
        mark = "  <-- WINNER" if item is winner else ""
        print(f"  {label} ({path}): revision {data.get('ledger_revision')}, "
              f"last_state_save {sm.get('last_state_save')}{mark}")

    label, ledger, _ = winner
    notes: list[str] = []
    if label != primary_label:
        why = (f"reconcile: {label!r} won" + (f" over primary {primary_label!r}" if primary_label
                                                 else " (no project ledger available)"))
        _flag_recovery(ledger, notes, why)
        print(f"\n{why}. " + notes[0])
    else:
        print(f"\n{label} is current; no recovery flag needed.")
    core.write_or_raise(ledger, args.out)
    print(f"\nWritten to {args.out}.")
    return core.E_OK


# ---------------------------------------------------------------------------
# overlay-anchor
# ---------------------------------------------------------------------------

OVERLAY_FORBIDDEN = {
    "schema_version", "engine_version", "campaign_slug", "ledger_revision",
    "save_metadata", "session_summaries", "sudo_overrides", "state_corrections",
    "legacy_extra", "pending_session", "blind_pools",
}


def _diff_merge(base: dict, patch: dict, prefix: str, changes: list[str]) -> None:
    for key, value in patch.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _diff_merge(base[key], value, path + ".", changes)
            continue
        old = base.get(key, "<absent>")
        if old != value:
            kind = " (list replaced wholesale)" if isinstance(value, list) else ""
            changes.append(f"{path}: {old!r} -> {value!r}{kind}")
        base[key] = copy.deepcopy(value)


def cmd_overlay(args) -> int:
    ledger = core.load_ledger(args.ledger)
    overlay = core.load_json(args.anchor)
    if not isinstance(overlay, dict):
        raise core.ToolError(core.E_USAGE, "--anchor must be a JSON object in ledger shape")
    bad = sorted(set(overlay) & OVERLAY_FORBIDDEN)
    if bad:
        raise core.ToolError(core.E_TYPE, f"anchor overlay may not set {bad}: an anchor carries no "
                             "provenance or history; those fields stay as the stale ledger has them")
    changes: list[str] = []
    _diff_merge(ledger, overlay, "", changes)
    notes: list[str] = []
    _flag_recovery(ledger, notes, "anchor overlay onto a stale ledger; unmentioned fields are stale")
    core.write_or_raise(ledger, args.out)
    print("=== ANCHOR OVERLAY APPLIED ===")
    print("\n".join(f"  {c}" for c in changes) or "  (no field changed)")
    print(f"  {notes[0]}\n\nWritten to {args.out}.")
    print("\nWARNING: incomplete recovery -- every field not listed above is the stale "
          "ledger's last known value. Tell the player.")
    return core.E_OK


# ---------------------------------------------------------------------------
# resume
# ---------------------------------------------------------------------------

def _pick_baseline(save: dict, live_path: Path, discard_live: bool) -> tuple[dict, str]:
    if not live_path.exists():
        return save, "baseline: save file (no live file present)"
    if discard_live:
        return save, "baseline: save file (--discard-live; previous live file overwritten)"
    live = core.load_ledger(live_path)
    problems = core.validate_full(live)
    if live.get("campaign_slug") != save.get("campaign_slug"):
        problems.append("live file belongs to a different campaign_slug")
    if problems:
        return save, "baseline: save file (existing live file invalid, overwritten): " + "; ".join(problems[:3])
    live_rev, save_rev = live.get("ledger_revision", -1), save.get("ledger_revision", -1)
    if core.session_is_open(live) and live_rev >= save_rev and live != save:
        return live, ("baseline: LIVE FILE -- it holds in-play changes made after revision "
                      f"{live_rev} that were never checkpointed (chat ended without a save); "
                      "they are kept. Use --discard-live to drop them instead.")
    return save, f"baseline: save file (live file revision {live_rev} is not newer)"


def cmd_resume(args) -> int:
    save = core.load_ledger(args.save)
    problem = core.verify_content_hash(save)
    if problem:
        raise core.ToolError(core.E_USAGE, problem)
    live_path = core.require_live_path(save, args.live)
    ledger, source_note = _pick_baseline(save, live_path, args.discard_live)
    ledger = copy.deepcopy(ledger)
    stamp = core.now_iso(args.now)
    sm = ledger.setdefault("save_metadata", {})
    notes = [source_note]
    was_open = core.session_is_open(ledger)

    if not was_open:
        sm["session_number"] = core.current_session(ledger) + 1
        notes.append(f"session_number: opened session {sm['session_number']}")
    else:
        notes.append(f"session_number: {core.current_session(ledger)} (reopening a session that "
                     "never formally ended)")
    if sm.get("pending_recovery_save"):
        sm["session_status"] = "recovery"
        notes.append(f"session_status: recovery ({sm.get('recovery_note') or 'pending_recovery_save set'})")
    elif was_open:
        sm["session_status"] = "interrupted"
        notes.append("session_status: interrupted -- tell the player the prior chat ended without "
                     "/endsession; the next checkpoint writes active")
    else:
        sm["session_status"] = "active"
        notes.append("session_status: active")
    sm["last_session_start"] = stamp

    if not isinstance(ledger.get("pending_session"), dict):
        ledger["pending_session"] = {"started_at": stamp, "last_checkpoint_at": None,
                                     "recap_segments": [], "unsaved_event_notes": []}
        notes.append("pending_session: initialized")
    combat = ledger.get("combat_state")
    if isinstance(combat, dict) and not combat.get("started_at"):
        combat["started_at"] = sm.get("last_state_save")
        notes.append(f"combat_state.started_at: was missing, set to {combat['started_at']} "
                     "(retcon horizon depends on it)")
    notes.append("ledger_revision: unchanged (the next checkpoint persists this)")

    core.write_or_raise(ledger, live_path)
    print("=== SESSION RESUMED ===")
    print("\n".join(f"  {n}" for n in notes))
    print(f"\nLive file: {live_path}  (all in-play tools mutate this file)")
    _print_resume_context(ledger)
    return core.E_OK


def _print_resume_context(ledger: dict) -> None:
    sm = ledger["save_metadata"]
    pending = ledger.get("pending_session") or {}
    print("\n=== RESUME CONTEXT ===")
    print(f"  last save: {sm.get('save_type')} at {sm.get('last_state_save')}")
    if pending.get("recap_segments"):
        print("  provisional recap segments (mid-session; recap these, resume the exact scene):")
        for seg in pending["recap_segments"]:
            print(f"    - {seg}")
    summaries = [s for s in ledger.get("session_summaries") or []]
    if summaries:
        last = summaries[-1]
        text = last.get("summary") if isinstance(last, dict) else str(last)
        print(f"  last session summary: {text}")
    if ledger.get("combat_state"):
        print(f"  COMBAT IN PROGRESS: round {ledger['combat_state'].get('round')}")
    print("  next: render the Expanded state display (`state_tool.py LIVE show`), "
          "re-establish the scene, advance nothing.")


def main() -> int:
    ap = argparse.ArgumentParser(description="Solo DM Engine load-time operations")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("migrate"); p.add_argument("ledger"); p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_migrate)

    p = sub.add_parser("extract-record"); p.add_argument("record"); p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("reconcile")
    p.add_argument("--candidate", action="append", required=True,
                   help="PATH or PATH:LABEL, repeatable; the first is the primary project ledger")
    p.add_argument("--no-primary", action="store_true",
                   help="no project ledger exists; any winner is a recovery baseline")
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_reconcile)

    p = sub.add_parser("overlay-anchor"); p.add_argument("ledger")
    p.add_argument("--anchor", required=True); p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_overlay)

    p = sub.add_parser("resume"); p.add_argument("save")
    p.add_argument("--live", required=True, help="live_<slug>.json")
    p.add_argument("--discard-live", action="store_true")
    p.add_argument("--now", default=None)
    p.set_defaults(func=cmd_resume)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    core.run(main)
