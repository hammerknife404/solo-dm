#!/usr/bin/env python3
"""sudo_tool.py - /sudo path resolution, override classes, audit log (5e / 2014).

Read verbs take any ledger file. Write verbs (set, correct, log, revert) take
ONLY the live file (live_<slug>.json) with an open session, mutate it in place,
validate, and write atomically. ledger_revision is never touched here.

  read      LEDGER PATH
  horizon   LEDGER
  classify  LEDGER PATH [--new JSON] [--op OP] [--retcon] [--at TS] [--verb V]
  explain   LEDGER PATH [--new JSON] [--reason R]
  set       LIVE PATH [--value JSON] [--op set|add|sub|append|remove]
                      [--reason R] [--instruction TEXT] [--yes] [--create]
                      [--hp recompute|keep]
  correct   LIVE PATH  (same flags as set) clerical fix -> state_corrections
  log       LIVE --path P --old JSON --new JSON [--tier N] [--reason R]
  revert    LIVE [--yes]

Selectors: [3] ordinal, [Torch] identity field (name/item/pool_id/id/title/label)
or string entry, [level=6] any field=value.
Ops: set (default) replaces; add/sub apply a numeric delta; append adds VALUE
to the list at PATH; remove deletes the list entry PATH selects (no --value).
--create is required to create a key that does not exist yet (typo guard).

HP follows CON: a write that changes a creature's HP per level (its CON
modifier or hp_bonus_per_level) is refused until --hp says what hp_max does:
recompute (a real change: hp_max moves by delta x level, damage carries) or
keep (the old value was mis-entered; hp_max is already right). The choice is
logged on the entry, and revert replays it in reverse.

Exit codes: classify returns the class 0-3. Otherwise 0 ok, 10 usage,
11 path unresolved, 12 type conflict, 13 validation failed (nothing written),
14 refused (Class 3, Class 2 without --yes, procedure-owned path, stale revert).
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
import ledger_core as core  # noqa: E402

E_USAGE, E_PATH, E_TYPE, E_VALID, E_REFUSED = (core.E_USAGE, core.E_PATH, core.E_TYPE,
                                               core.E_VALID, core.E_REFUSED)
CLASS_NAMES = ["read", "local", "wide", "frozen"]
IDENTITY_KEYS = ("name", "item", "pool_id", "id", "title", "label")
APPEND_ONLY = ("session_summaries", "sudo_overrides", "state_corrections")
_UNSET = object()

# Paths that are a procedure, not a value: the owning tool recomputes everything
# that depends on them. No flag bypasses this.
PROCEDURE_PATHS = {
    r"^(character|sidekick)\.level$":
        "leveling is a procedure. Run /levelup (levelup_tool.py --actor character|sidekick); "
        "it verifies the trigger, applies HP, PB, hit dice and features together.",
    r"^character\.classes(\[[^\]]*\])?(\.(level|hit_die))?$":
        "class levels and Hit Dice move together. A new level: /levelup with patch.class_taken. "
        "Fixing the class split: importcharacter merge with patch.classes (re-derives hit_dice, "
        "keeping spent dice). Subclass or class-name fixes on one entry are writable.",
}
WHOLE_POOL = re.compile(r"^blind_pools\[[^\]]+\]$")
DERIVED_HD = re.compile(r"^character\.hit_dice\.(current|max)$")

SHORTHAND = [(re.compile(r"^(advancement|rest_state)(?=[.\[]|$)"), r"character.\1")]


def normalize_path(path: str) -> tuple[str, str | None]:
    p = path.strip()
    for pattern, repl in SHORTHAND:
        if pattern.match(p):
            full = pattern.sub(repl, p, count=1)
            return full, f"shorthand {p!r} normalized to {full!r}"
    return p, None


# ---------------------------------------------------------------------------
# path parsing and resolution
# ---------------------------------------------------------------------------
_TOKEN = re.compile(r"([^.\[\]]+)|\[([^\]]*)\]")


class PathError(Exception):
    def __init__(self, message: str, parent_path: str = "", keys: list[str] | None = None):
        super().__init__(message)
        self.parent_path, self.keys = parent_path, keys or []


def parse_path(path: str) -> list[tuple[str, str]]:
    out, pos = [], 0
    while pos < len(path):
        if path[pos] == ".":
            pos += 1
            continue
        m = _TOKEN.match(path, pos)
        if not m:
            raise PathError(f"cannot parse path at offset {pos}: {path[pos:]!r}")
        out.append(("key", m.group(1).strip()) if m.group(1) is not None else ("sel", m.group(2).strip()))
        pos = m.end()
    if not out:
        raise PathError(f"no path segments in {path!r}")
    return out


def _label(entry: Any, i: int) -> str:
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict):
        return next((entry[k] for k in IDENTITY_KEYS if isinstance(entry.get(k), str)), f"<{i}>")
    return f"<{i}>"


def _match_in_list(seq: list, selector: str) -> int:
    """Ordinal first; then exact identity field (or string entry); then unique prefix."""
    if re.fullmatch(r"-?\d+", selector):
        idx = int(selector)
        if -len(seq) <= idx < len(seq):
            return idx % len(seq)
        raise PathError(f"index {idx} out of range (list length {len(seq)})")
    kv = re.fullmatch(r"\s*(\w+)\s*=\s*(.+?)\s*", selector)
    if kv:  # [field=value], e.g. advancement.ladder[level=6]
        key, val = kv.group(1), kv.group(2).casefold()
        hits = [i for i, e in enumerate(seq) if isinstance(e, dict) and key in e
                and str(e[key]).casefold() == val]
        if len(hits) == 1:
            return hits[0]
        raise PathError(f"[{selector}] matched {len(hits)} entries; need exactly one",
                        keys=[_label(e, i) for i, e in enumerate(seq)])
    want = selector.casefold()

    def names(entry):
        if isinstance(entry, str):
            return [entry]
        if isinstance(entry, dict):
            return [entry[k] for k in IDENTITY_KEYS if isinstance(entry.get(k), str)]
        return []
    exact = [i for i, e in enumerate(seq) if any(n.casefold() == want for n in names(e))]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise PathError(f"{selector!r} is ambiguous ({len(exact)} matches); use an ordinal index")
    prefix = [i for i, e in enumerate(seq) if any(n.casefold().startswith(want) for n in names(e))]
    if len(prefix) == 1:
        return prefix[0]
    raise PathError(f"no unique entry matching {selector!r}", keys=[_label(e, i) for i, e in enumerate(seq)])


def _keys_of(obj: Any) -> list[str]:
    if isinstance(obj, dict):
        return sorted(obj)
    if isinstance(obj, list):
        return [_label(e, i) for i, e in enumerate(obj)] or ["<empty list>"]
    return []


def resolve(data: Any, path: str, *, create: bool = False) -> tuple[Any, Any, list[str]]:
    """Walk to the parent container. Returns (parent, accessor, created_keys)."""
    segments = parse_path(path)
    cur, trail, created = data, [], []
    for kind, raw in segments[:-1]:
        where = ".".join(trail) or "<root>"
        try:
            if isinstance(cur, list):
                cur = cur[_match_in_list(cur, raw)]
            elif isinstance(cur, dict):
                if raw not in cur:
                    if not create:
                        raise PathError(f"key {raw!r} not present")
                    cur[raw] = {}
                    created.append(".".join(trail + [raw]))
                cur = cur[raw]
            else:
                raise PathError(f"cannot descend into {type(cur).__name__} at {raw!r}")
        except PathError as exc:
            raise PathError(str(exc), where, exc.keys or _keys_of(cur)) from None
        trail.append(raw if kind == "key" else f"[{raw}]")
    kind, raw = segments[-1]
    where = ".".join(trail) or "<root>"
    try:
        if isinstance(cur, list):
            return cur, _match_in_list(cur, raw), created
        if isinstance(cur, dict):
            return cur, raw, created
    except PathError as exc:
        raise PathError(str(exc), where, exc.keys or _keys_of(cur)) from None
    raise PathError(f"cannot address {raw!r} on {type(cur).__name__}", where, _keys_of(cur))


def get_value(data: Any, path: str) -> Any:
    parent, acc, _ = resolve(data, path)
    if isinstance(parent, dict) and acc not in parent:
        raise PathError(f"key {acc!r} not present", path.rsplit(".", 1)[0], _keys_of(parent))
    return parent[acc]


def _type_compatible(old: Any, new: Any) -> bool:
    if old is None or new is None:
        return True
    if isinstance(old, bool) != isinstance(new, bool):
        return False
    if isinstance(old, (int, float)) and isinstance(new, (int, float)):
        return True
    return type(old) is type(new)


# ---------------------------------------------------------------------------
# retcon horizon + classification
# ---------------------------------------------------------------------------

def horizon(ledger: dict):
    sm = ledger.get("save_metadata") or {}
    cands = [(core.parse_ts(sm.get(k)), f"save_metadata.{k}")
             for k in ("last_checkpoint", "last_session_end", "last_state_save")]
    combat = ledger.get("combat_state")
    if isinstance(combat, dict):
        cands.append((core.parse_ts(combat.get("started_at")), "combat_state.started_at (active encounter)"))
    live = [c for c in cands if c[0] is not None]
    if not live:
        return None, "no timestamped save or encounter start; horizon undefined"
    return max(live, key=lambda c: c[0])


CLASS0_VERBS = {"show", "log", "explain", "horizon", "read"}
_AO = "|".join(APPEND_ONLY)

CLASS3_RULES = [
    (r"^save_metadata(\.|$)", "save provenance is frozen"),
    (r"^(schema_version|engine_version|campaign_slug)$", "identity field is frozen"),
    (r"^ledger_revision$", "ledger_revision is owned by checkpoint/endsession/import; never set by hand"),
    (rf"^({_AO})(\[|\.\d)", "append-only history: append a correcting entry instead"),
    (r"^blind_pools\[[^\]]+\]$", "replacing a whole blind pool can un-consume or rewrite rolls"),
    (r"^blind_pools\[[^\]]+\]\.(values|next_index|pool_id|created_at)", "blind-pool rolls are frozen once generated"),
    (r"^pending_session\.(started_at|last_checkpoint_at)$", "session bookkeeping owned by the save tools"),
]

CLASS2_RULES = [
    (r"^combat_state(\.|$)", "combat state; rewrites an in-flight encounter"),
    (r"^in_game_datetime$", "time jump; clocks, durations, and rests depend on it"),
    (r"^current_location$", "teleport; travel time and encounters depend on it"),
    (r"^main_objective$", "campaign direction"),
    (r"^(campaign_configuration|content_boundaries|narrative_preferences)(\.|$)", "campaign configuration"),
    (r"^house_rules(\.|\[|$)", "house rules change adjudication globally"),
    (r"^blind_pools(\.|\[|$)", "blind pools underwrite roll integrity"),
    (r"^quests(\[[^\]]*\])?\.?status", "quest status transition"),
    (r"^clocks_and_threats(\.|\[|$)", "clock or threat track"),
    (r"^factions(\.|\[|$)", "faction standing has wide narrative reach"),
    (r"^(character|sidekick)\.(class|subclass|species|background)$", "build identity; derived stats depend on it"),
    (r"^(character|sidekick)\.(xp_mode|advancement)(\.|\[|$)", "advancement contract"),
    (r"^npcs\[[^\]]*\]\.status$", "named-NPC life/death"),
    (r"^npcs\[[^\]]*\]$", "whole named-NPC record"),
]

CLASS1_RULES = [
    (r"^(character|sidekick)\.(hp_current|hp_max|hp_bonus_per_level|temp_hp|ac|initiative|speed|size)", "local creature statistic"),
    (r"^(character|sidekick)\.(abilities|skills|saving_throws|proficiency_bonus|expertise)", "local creature statistic"),
    (r"^(character|sidekick)\.(conditions|exhaustion|inspiration|concentration|death_saves)", "local condition / status"),
    (r"^(character|sidekick)\.rest_state(\.|$)", "rest bookkeeping (written by /rest, locally correctable)"),
    (r"^(character|sidekick)\.(spell_slots|hit_dice|class_resources|spellcasting|prepared_spells|known_spells|cantrips)", "local resource"),
    (r"^(character|sidekick)\.(inventory|currency|encumbrance|attunement|attacks|features|feats)", "local inventory / kit"),
    (r"^(character|sidekick)\.(passive_|senses|languages|resistances|immunities|vulnerabilities|proficiencies)", "local creature statistic"),
    (r"^(character|sidekick)\.(compensation|loyalty|relationship_state|backstory_notes)", "sidekick / descriptive note"),
    (r"^npcs\[[^\]]*\]\.(disposition|notes|inventory|prices?|relationship|promises_and_debts)", "NPC disposition / goods / notes"),
    (r"^npcs$", "adding an NPC record"),
    (r"^(timed_effects|known_locations|unresolved_rulings)(\.|\[|$)", "local tracker"),
    (r"^(light_and_visibility|environment)(\.|$)", "scene state"),
    (rf"^({_AO})$", "appending a new entry to append-only history"),
]


def procedure_block(path: str, ledger: dict | None = None) -> str | None:
    for pattern, message in PROCEDURE_PATHS.items():
        if re.search(pattern, path):
            return message
    if ledger is not None and DERIVED_HD.match(path) and core.hd_pools(
            (ledger.get("character") or {}).get("hit_dice")):
        return ("a derived total (sum of the per-die pools); edit "
                "character.hit_dice.pools.<die>.current instead")
    return None


def classify(ledger: dict, path: str, *, verb: str | None = None, retcon: bool = False,
             at: str | None = None, op: str | None = None) -> tuple[int, str, list[str]]:
    notes: list[str] = []
    if verb and verb.lower() in CLASS0_VERBS:
        return 0, f"read-only verb {verb!r}", notes
    if retcon or at:
        hz, source = horizon(ledger)
        target = core.parse_ts(at) if at else None
        if hz is None:
            return 3, "retcon with no computable horizon", [source]
        notes.append(f"horizon {hz.isoformat()} from {source}")
        if target is None:
            return 3, "retcon without --at; cannot prove the target is post-horizon", notes
        if target < hz:
            return 3, f"pre-horizon retcon ({target.isoformat()} < horizon)", notes
        notes.append("target is post-horizon; state is still live")
    if op == "remove" and WHOLE_POOL.match(path):
        return 2, "removing a whole blind pool (its rolls are discarded, never rewritten)", notes
    for rules, cls in ((CLASS3_RULES, 3), (CLASS2_RULES, 2), (CLASS1_RULES, 1)):
        for pattern, reason in rules:
            if re.search(pattern, path):
                if cls == 2 and pattern.startswith("^combat_state"):
                    notes.append("combat is live" if ledger.get("combat_state") else "no live combat")
                return cls, reason, notes
    return 2, "unrecognized path; escalated by policy", notes


def _families(path: str) -> set[str]:
    table = [
        (r"^combat_state", {"combat", "narrative", "pools"}),
        (r"^in_game_datetime", {"combat", "narrative", "clocks", "pools", "history"}),
        (r"^current_location", {"combat", "narrative", "clocks"}),
        (r"^(quests|main_objective|npcs|factions|clocks_and_threats)", {"narrative", "clocks"}),
        (r"^blind_pools", {"pools", "combat"}),
        (r"^(character|sidekick)\.(hp_|temp_hp|conditions|exhaustion|death_saves|spell_slots|"
         r"class_resources|hit_dice|concentration|ac)", {"combat"}),
        (r"^(character|sidekick)\.(class|subclass|species|background|advancement|xp_mode)", {"narrative", "history"}),
        (rf"^({_AO})", {"history", "narrative"}),
    ]
    fams: set[str] = set()
    for pattern, tags in table:
        if re.match(pattern, path):
            fams |= tags
    return fams or {"combat", "narrative", "clocks", "pools", "history"}


def cascade_hints(ledger: dict, path: str) -> list[str]:
    """Machine-detectable dependencies, filtered to what this path can disturb."""
    fams, hints = _families(path), []
    if "combat" in fams and ledger.get("combat_state"):
        hints.append("combat is live: initiative, positions, and spent actions depend on current state")
    if "narrative" in fams:
        segs = (ledger.get("pending_session") or {}).get("recap_segments") or []
        if segs:
            hints.append(f"{len(segs)} pending recap segment(s) may already narrate this state")
    if "history" in fams and ledger.get("session_summaries"):
        hints.append(f"{len(ledger['session_summaries'])} append-only session summary entries")
    if "clocks" in fams:
        hints += [f"clock in motion: {c['name']}" for c in ledger.get("clocks_and_threats") or []
                  if isinstance(c, dict) and c.get("name")]
    if "pools" in fams:
        hints += [f"blind pool {p.get('pool_id')} has {p['next_index']} consumed value(s)"
                  for p in ledger.get("blind_pools") or [] if isinstance(p, dict) and p.get("next_index")]
    return hints


# ---------------------------------------------------------------------------
# HP follows CON
# ---------------------------------------------------------------------------
HP_ACTORS = ("character", "sidekick")


def per_level_snapshot(ledger: dict) -> dict[str, int]:
    out = {}
    for actor in HP_ACTORS:
        creature = ledger.get(actor)
        if isinstance(creature, dict):
            try:
                out[actor] = core.hp_per_level(creature)
            except core.ToolError:
                pass  # malformed CON/bonus: the validator reports it on write
    return out


def hp_follow(ledger: dict, before: dict[str, int], mode: str | None, notes: list[str]) -> bool:
    """After a write: apply --hp to every creature whose HP per level moved.
    Raises (nothing written) when it moved and no mode was chosen."""
    after = per_level_snapshot(ledger)
    moved = [a for a in after if a in before and after[a] != before[a]]
    if not moved:
        return False
    if mode is None:
        rows = [f"{a} {before[a]:+d} -> {after[a]:+d} per level x {ledger[a].get('level')} levels = "
                f"{(after[a] - before[a]) * (ledger[a].get('level') or 0):+d} hp_max" for a in moved]
        raise core.ToolError(E_REFUSED, "REFUSED - this changes HP per level (CON modifier or "
                             "hp_bonus_per_level): " + "; ".join(rows) + ". Re-run with --hp recompute "
                             "(a real change: hp_max follows, damage taken carries) or --hp keep (the old "
                             "value was mis-entered and hp_max is already right). Nothing written.")
    for actor in moved:
        if mode == "recompute":
            notes.append(core.retro_hp(ledger[actor], before[actor], after[actor], actor))
        else:
            notes.append(f"{actor}.hp_max kept at {ledger[actor].get('hp_max')} (--hp keep): "
                         f"per-level HP {before[actor]:+d} -> {after[actor]:+d}")
    return True


# ---------------------------------------------------------------------------
# value guards
# ---------------------------------------------------------------------------

def is_pure_append(old: Any, new: Any) -> bool:
    old = [] if old is None else old
    return isinstance(old, list) and isinstance(new, list) and new[:len(old)] == old


def blind_pool_guard(old: Any, new: Any) -> str | None:
    """A bare blind_pools write may only REMOVE whole pools. Existing pools must
    be unchanged; new pools come only from state_tool pool-add --roll (real dice)."""
    if not isinstance(new, list):
        return "blind_pools must stay a list"
    old_by_id = {p.get("pool_id"): p for p in old or [] if isinstance(p, dict)}
    for pool in new:
        pid = pool.get("pool_id") if isinstance(pool, dict) else None
        if pid not in old_by_id:
            return (f"pool {pid!r} is new: create pools with `state_tool.py LIVE 'pool-add ... --roll "
                    "ROLL.json'` so the values are real dice, never typed in")
        if pool != old_by_id[pid]:
            return f"pool {pid!r} differs from the recorded pool; consumed or generated values are frozen"
    return None


def compute_new(op: str, current: Any, value: Any) -> Any:
    if op == "set":
        return value
    if op in ("add", "sub"):
        if not isinstance(current, (int, float)) or isinstance(current, bool):
            raise TypeError(f"--op {op} needs a numeric current value, found {type(current).__name__}")
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise TypeError(f"--op {op} needs a numeric --value")
        return current + value if op == "add" else current - value
    if op == "append":
        if not isinstance(current, list):
            raise TypeError(f"--op append needs a list at the path, found {type(current).__name__}")
        return current + [value]
    raise TypeError(f"unknown op {op!r}")


# ---------------------------------------------------------------------------
# audit records + receipt
# ---------------------------------------------------------------------------

def append_override(ledger: dict, *, path: str, old: Any, new: Any, tier: int, reason: str,
                    instruction: str | None, cascade: list[str], op: str, applied_by: str) -> dict:
    entry = {
        "timestamp": core.now_iso(),
        "session": core.current_session(ledger),
        "instruction": instruction or f"/sudo {op} {path} {json.dumps(new, ensure_ascii=False)}",
        "scope_note": reason or "",
        "tier": tier,
        "path": path,
        "op": op,
        "old": old,
        "new": new,
        "cascade": "; ".join(cascade) if cascade else "none",
        "applied_by": applied_by,
        "override_id": f"sudo-{uuid.uuid4().hex[:8]}",
    }
    ledger.setdefault("sudo_overrides", []).append(entry)
    return entry


def append_correction(ledger: dict, *, path: str, old: Any, new: Any, reason: str) -> dict:
    entry = {"timestamp": core.now_iso(), "session": core.current_session(ledger),
             "path": path, "old": old, "new": new, "reason": reason,
             "correction_id": f"fix-{uuid.uuid4().hex[:8]}"}
    ledger.setdefault("state_corrections", []).append(entry)
    return entry


def _render(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 300 else text[:297] + "..."


def receipt(title: str, tier: int, path: str, old: Any, new: Any, reason: str,
            cascade: list[str], logged: str, extra: list[str] | None = None) -> str:
    lines = [f"=== {title} ===", f"OVERRIDE CLASS: {tier} ({CLASS_NAMES[tier]})", f"PATH: {path}",
             f"OLD:  {_render(old)}", f"NEW:  {_render(new)}", f"REASON: {reason or '(none given)'}",
             f"CASCADE: {'; '.join(cascade) if cascade else 'none'}"]
    lines += [f"NOTE: {e}" for e in extra or []]
    lines += [f"LOGGED: {logged}", "=" * (len(title) + 8)]
    return "\n".join(lines)


def _path_error(exc: PathError) -> int:
    print(f"path error: {exc}", file=sys.stderr)
    if exc.parent_path:
        print(f"nearest valid parent: {exc.parent_path}", file=sys.stderr)
    if exc.keys:
        print(f"available keys: {', '.join(map(str, exc.keys[:40]))}", file=sys.stderr)
    print("not guessing which field was meant.", file=sys.stderr)
    return E_PATH


def _coerce(text: str | None) -> Any:
    if text is None:
        return _UNSET
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text  # bare strings are a convenience


# ---------------------------------------------------------------------------
# write verbs
# ---------------------------------------------------------------------------

def _write_live(ledger: dict, live: Path) -> int | None:
    errors = core.write_atomic(ledger, live)
    if errors:
        print("VALIDATION FAILED -- nothing written:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return E_VALID
    return None


def cmd_mutate(args, ledger: dict, live: Path, *, correction: bool) -> int:
    path, shorthand_note = normalize_path(args.path)
    notes = [shorthand_note] if shorthand_note else []
    op = args.op
    value = _coerce(args.value)
    if op == "remove" and value is not _UNSET:
        raise core.ToolError(E_USAGE, "--op remove takes no --value; the path selects the entry")
    if op != "remove" and value is _UNSET:
        raise core.ToolError(E_USAGE, f"--op {op} needs --value")

    try:
        parent, acc, _ = resolve(copy.deepcopy(ledger), path)  # dry probe for existence
        exists = isinstance(parent, list) or acc in parent
    except PathError as exc:
        if not args.create:
            return _path_error(exc)
        exists = False
    if not exists and not args.create:
        return _path_error(PathError(f"key {acc!r} not present (pass --create to add a new key "
                                     "deliberately)", path.rsplit(".", 1)[0], _keys_of(parent)))

    tier, reason, cls_notes = classify(ledger, path, op=op)
    notes += cls_notes
    cascade = cascade_hints(ledger, path) if tier >= 2 else []
    title = "STATE CORRECTION" if correction else "SUDO OVERRIDE"
    blocked = procedure_block(path, ledger)
    if blocked:
        print(receipt(title, tier, path, "<unread>", value if value is not _UNSET else None, blocked,
                      cascade, "REFUSED - procedure-owned path"), file=sys.stderr)
        return E_REFUSED
    if tier == 3:
        print(receipt(title, 3, path, "<unread>", None, reason, cascade,
                      "REFUSED (Class 3 frozen). Use `explain` for a reconciliation plan."), file=sys.stderr)
        return E_REFUSED
    if tier == 2 and not args.yes:
        print(receipt(title, 2, path, "<unread>", None, reason, cascade,
                      "REFUSED - state the blast radius, get one confirmation, re-run with --yes"),
              file=sys.stderr)
        return E_REFUSED

    hp_before = per_level_snapshot(ledger)
    try:
        parent, acc, created = resolve(ledger, path, create=args.create)
    except PathError as exc:
        return _path_error(exc)
    old = parent[acc] if (isinstance(parent, list) or acc in parent) else None
    if created or not exists:
        notes.append(f"NEW KEY created: {path}" + (f" (and parents {created})" if created else ""))

    if op == "remove":
        if not isinstance(parent, list):
            raise core.ToolError(E_TYPE, "--op remove needs a path that selects a list entry, "
                                 "e.g. character.conditions[Poisoned]")
        parent.pop(acc)
        new = None
    else:
        try:
            new = compute_new(op, old, value)
        except TypeError as exc:
            raise core.ToolError(E_TYPE, f"type conflict at {path}: {exc}") from None
        if not _type_compatible(old, new):
            raise core.ToolError(E_TYPE, f"type conflict at {path}: expected {type(old).__name__}, "
                                 f"got {type(new).__name__}")
        if re.fullmatch(rf"({_AO})", path) and not is_pure_append(old, new):
            raise core.ToolError(E_REFUSED, "REFUSED - append-only history may only grow at the end")
        if path == "blind_pools":
            problem = blind_pool_guard(old, new)
            if problem:
                raise core.ToolError(E_REFUSED, f"REFUSED - {problem}")
        parent[acc] = new
    hp_moved = hp_follow(ledger, hp_before, args.hp, notes)
    if args.hp and not hp_moved:
        notes.append(f"--hp {args.hp} ignored: HP per level is unchanged")

    reason_text = args.reason or reason
    if correction:
        if not args.reason:
            raise core.ToolError(E_USAGE, "correct requires --reason (what was entered wrong and why)")
        entry = append_correction(ledger, path=path, old=old, new=new, reason=args.reason)
        logged = "state_corrections[+1]"
    else:
        entry = append_override(ledger, path=path, old=old, new=new, tier=tier, reason=reason_text,
                                instruction=args.instruction, cascade=cascade, op=op,
                                applied_by="sudo_tool set")
        logged = "sudo_overrides[+1]"
    if hp_moved:
        entry["hp"] = args.hp
    failed = _write_live(ledger, live)
    if failed:
        return failed
    print(receipt(title, tier, path, old, new, reason_text, cascade,
                  f"{logged} | ledger_revision unchanged ({ledger.get('ledger_revision')}) | "
                  "live, not yet saved -- checkpoint persists it", notes))
    if tier == 2:
        print("next: run /checkpoint now (Class 2 policy).")
    return core.E_OK


def cmd_log(args, ledger: dict, live: Path) -> int:
    path, _ = normalize_path(args.path)
    entry = append_override(ledger, path=path, old=_coerce(args.old), new=_coerce(args.new),
                            tier=args.tier, reason=args.reason, instruction=args.instruction,
                            cascade=[args.cascade] if args.cascade else [], op="log",
                            applied_by="external (log only)")
    failed = _write_live(ledger, live)
    if failed:
        return failed
    print(receipt("SUDO OVERRIDE", args.tier, path, entry["old"], entry["new"], args.reason,
                  [args.cascade] if args.cascade else [],
                  f"sudo_overrides[+1] (log only; this tool changed no value) | "
                  f"ledger_revision unchanged ({ledger.get('ledger_revision')})"))
    return core.E_OK


def cmd_revert(args, ledger: dict, live: Path) -> int:
    overrides = [e for e in ledger.get("sudo_overrides") or [] if isinstance(e, dict)]
    reverted = {e.get("reverts") for e in overrides if e.get("reverts")}
    applied = [e for e in overrides if e.get("path") and not e.get("reverts")
               and e.get("op") != "log" and e.get("override_id") not in reverted]
    if not applied:
        raise core.ToolError(E_USAGE, "no revertible override on record")
    last = applied[-1]
    path = last["path"]
    tier, reason, _ = classify(ledger, path)
    if procedure_block(path, ledger):
        raise core.ToolError(E_REFUSED, f"refusing: {path} is procedure-owned ({procedure_block(path, ledger)})")
    if tier == 3:
        raise core.ToolError(E_REFUSED, f"refusing: {path} is Class 3 ({reason})")
    if re.fullmatch(rf"({_AO})", path):
        raise core.ToolError(E_REFUSED, "refusing: reverting an append to history would truncate it; "
                             "append a correcting entry instead")
    if last.get("op") == "remove":
        raise core.ToolError(E_REFUSED, f"refusing: last override removed an entry from {path}; "
                             "re-add it explicitly with --op append")
    if tier == 2 and not args.yes:
        raise core.ToolError(E_REFUSED, f"Class 2 revert of {path} ({reason}): confirm once, re-run with --yes")
    try:
        current = get_value(ledger, path)
    except PathError as exc:
        return _path_error(exc)
    if current != last.get("new"):
        raise core.ToolError(E_REFUSED, f"refusing: {path} is now {_render(current)}, not the "
                             f"{_render(last.get('new'))} that override {last.get('override_id')} wrote. "
                             "Something changed it since; set the value explicitly instead.")
    hp_before = per_level_snapshot(ledger)
    parent, acc, _ = resolve(ledger, path)
    parent[acc] = last.get("old")
    notes: list[str] = []
    # replay the original --hp choice; an entry from before --hp existed moved no HP: keep
    hp_mode = last.get("hp") if last.get("hp") in ("recompute", "keep") else "keep"
    hp_moved = hp_follow(ledger, hp_before, hp_mode, notes)
    entry = append_override(ledger, path=path, old=current, new=last.get("old"), tier=tier,
                            reason=f"revert of {last.get('override_id')}", instruction="/sudo revert",
                            cascade=[], op="set", applied_by="sudo_tool revert")
    entry["reverts"] = last.get("override_id")
    if hp_moved:
        entry["hp"] = hp_mode
    failed = _write_live(ledger, live)
    if failed:
        return failed
    print(receipt("SUDO OVERRIDE", tier, path, current, last.get("old"), entry["scope_note"], [],
                  f"sudo_overrides[+1] (original preserved) | ledger_revision unchanged "
                  f"({ledger.get('ledger_revision')})", notes))
    return core.E_OK


# ---------------------------------------------------------------------------
# read verbs
# ---------------------------------------------------------------------------

def cmd_classify(args, ledger: dict) -> int:
    path, note = normalize_path(args.path)
    tier, reason, notes = classify(ledger, path, verb=args.verb, retcon=args.retcon,
                                   at=args.at, op=args.op)
    print(f"class:  {tier} ({CLASS_NAMES[tier]})\npath:   {path}\nreason: {reason}")
    for n in ([note] if note else []) + notes:
        print(f"note:   {n}")
    if procedure_block(path, ledger):
        print(f"blocked: {procedure_block(path, ledger)}")
    if tier >= 2:
        for hint in cascade_hints(ledger, path):
            print(f"cascade: {hint}")
        print("action: state the blast radius, take one explicit confirmation, then set --yes"
              if tier == 2 else "action: refuse; `explain` prints a reconciliation plan")
    return tier


def cmd_explain(args, ledger: dict) -> int:
    path, _ = normalize_path(args.path)
    new = _coerce(args.new)
    tier, reason, notes = classify(ledger, path)
    try:
        current = get_value(ledger, path)
    except PathError as exc:
        return _path_error(exc)
    print(f"=== EXPLAIN: {path} ===\nclass:   {tier} ({CLASS_NAMES[tier]})\nreason:  {reason}")
    print(f"current: {_render(current)}")
    if new is not _UNSET:
        print(f"desired: {_render(new)}")
    for n in notes:
        print(f"note:    {n}")
    if procedure_block(path, ledger):
        print(f"\nProcedure-owned: {procedure_block(path, ledger)}")
        return tier
    if tier < 3:
        gate = "confirm, then --yes (Class 2)" if tier == 2 else "no confirmation needed"
        print(f"\nWritable: `sudo_tool.py set LIVE {path} --value ...` ({gate}). "
              "Use `correct` instead when fixing a clerical entry error.")
        return tier
    hints = cascade_hints(ledger, path)
    print("\n--- RECONCILIATION PLAN (descriptive only; executes nothing) ---")
    print(f"1. Frozen (Class 3): {reason}")
    print(f"2. Current value: {_render(current)}")
    if new is not _UNSET:
        print(f"3. Requested value: {_render(new)}")
    print("4. Dependent state to review: " + ("; ".join(hints) if hints else "none machine-detectable"))
    print("5. Carry it out through the owning procedure (save tools, migration, recovery) or record a "
          "state_corrections entry explaining the discrepancy -- never by writing this path.")
    if args.reason:
        print(f"6. Stated reason: {args.reason}")
    return 3


def main() -> int:
    ap = argparse.ArgumentParser(description="/sudo console tool")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("read"); p.add_argument("ledger"); p.add_argument("path")
    p = sub.add_parser("horizon"); p.add_argument("ledger")
    p = sub.add_parser("classify"); p.add_argument("ledger"); p.add_argument("path")
    p.add_argument("--new"); p.add_argument("--verb"); p.add_argument("--retcon", action="store_true")
    p.add_argument("--at")
    p.add_argument("--op", choices=["set", "add", "sub", "append", "remove"],
                   help="the op you will apply; `remove` on blind_pools[id] is Class 2")
    p = sub.add_parser("explain"); p.add_argument("ledger"); p.add_argument("path")
    p.add_argument("--new"); p.add_argument("--reason", default="")
    for name in ("set", "correct"):
        p = sub.add_parser(name); p.add_argument("ledger"); p.add_argument("path")
        p.add_argument("--value"); p.add_argument("--reason", default="")
        p.add_argument("--op", default="set", choices=["set", "add", "sub", "append", "remove"])
        p.add_argument("--instruction"); p.add_argument("--yes", action="store_true")
        p.add_argument("--create", action="store_true")
        p.add_argument("--hp", choices=["recompute", "keep"],
                       help="required when the write changes HP per level (CON, hp_bonus_per_level)")
    p = sub.add_parser("log"); p.add_argument("ledger")
    p.add_argument("--path", required=True); p.add_argument("--old", required=True)
    p.add_argument("--new", required=True); p.add_argument("--tier", type=int, default=1, choices=[0, 1, 2, 3])
    p.add_argument("--reason", default=""); p.add_argument("--instruction"); p.add_argument("--cascade")
    p = sub.add_parser("revert"); p.add_argument("ledger"); p.add_argument("--yes", action="store_true")
    args = ap.parse_args()

    ledger = core.load_ledger(args.ledger)
    if args.cmd == "read":
        try:
            print(json.dumps(get_value(ledger, normalize_path(args.path)[0]), indent=2, ensure_ascii=False))
        except PathError as exc:
            return _path_error(exc)
        return core.E_OK
    if args.cmd == "horizon":
        hz, source = horizon(ledger)
        print(f"horizon: {hz.isoformat() if hz else 'undefined'}\nsource:  {source}")
        return core.E_OK
    if args.cmd == "classify":
        return cmd_classify(args, ledger)
    if args.cmd == "explain":
        return cmd_explain(args, ledger)

    live = core.require_live_path(ledger, args.ledger)
    core.require_open_session(ledger, f"/sudo {args.cmd}")
    if args.cmd in ("set", "correct"):
        return cmd_mutate(args, ledger, live, correction=args.cmd == "correct")
    if args.cmd == "log":
        return cmd_log(args, ledger, live)
    return cmd_revert(args, ledger, live)


if __name__ == "__main__":
    core.run(main)
