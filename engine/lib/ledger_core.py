"""ledger_core.py - shared deterministic plumbing for every Solo DM Engine tool.

Single source of truth: engine/lib/ledger_core.py. Skill folders reach it
through a symlink (repo checkout) or a packaged copy (.skill upload). Never
edit a copy; edit this file and re-run tools/package_skills.py.

What lives here (and therefore exists exactly once):
  * exit codes
  * load / validate (sanity checker + JSON Schema) / content hash / atomic write
  * file-naming contract: save = ledger_<slug>.json, live = live_<slug>.json
  * session helpers (open/closed, current session number)
  * save bookkeeping (revision bump, save_id, recovery-flag consumption)
  * merge formulas shared by /levelup and /importcharacter
  * recharge-tag normalization shared by /rest, /levelup, /importcharacter
  * Campaign Memory Anchor / memory-record rendering and parsing
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from validate_ledger import validate as _sanity_validate  # noqa: E402
from validate_ledger import proficiency_for_level  # noqa: E402,F401  (re-export)
from validate_ledger import HIT_DIE_RE, hit_die_targets  # noqa: E402,F401  (re-export)

# ---------------------------------------------------------------------------
# exit codes (one table for every tool)
# ---------------------------------------------------------------------------
E_OK = 0
E_TRIGGER = 4     # not eligible / trigger not fired
E_USAGE = 10      # usage, parse, or file-contract error
E_PATH = 11       # path did not resolve
E_TYPE = 12       # patch / value conflicts with ledger shape
E_VALID = 13      # result failed validation -- nothing written
E_REFUSED = 14    # refused by policy (frozen path, missing confirmation, ...)

SENTINEL_TS = "1970-01-01T00:00:00+00:00"  # explicit "unknown" timestamp


class ToolError(Exception):
    """Raise with an exit code; tools catch it at the top level."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# io, time, hashing, validation
# ---------------------------------------------------------------------------

def load_json(path: str | Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception as exc:
        raise ToolError(E_USAGE, f"cannot read {path}: {exc}") from None


def load_ledger(path: str | Path) -> dict:
    data = load_json(path)
    if not isinstance(data, dict):
        raise ToolError(E_USAGE, f"{path} is not a JSON object")
    return data


def now_iso(override: str | None = None) -> str:
    if override:
        if parse_ts(override) is None:
            raise ToolError(E_USAGE, f"--now {override!r} is not an ISO-8601 timestamp")
        return override
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_ts(value: Any) -> datetime | None:
    """Parse ISO-8601 to an aware datetime (naive -> UTC). None if unparseable.
    Always compare parsed datetimes, never raw strings: two valid ISO strings
    with different offsets do not sort chronologically as text."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def compute_content_hash(ledger: dict) -> str:
    """SHA-256 over a canonical serialization, excluding the hash field."""
    snapshot = copy.deepcopy(ledger)
    (snapshot.get("save_metadata") or {}).pop("content_hash", None)
    canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def verify_content_hash(ledger: dict) -> str | None:
    """None if clean or absent; an error string if declared and wrong."""
    declared = (ledger.get("save_metadata") or {}).get("content_hash")
    if not declared:
        return None
    actual = compute_content_hash(ledger)
    if actual != declared:
        return (f"content_hash mismatch: declared {declared[:12]}... but recomputed "
                f"{actual[:12]}... -- this snapshot is not what it claims to be "
                "(truncated, hand-edited, or corrupted in transit).")
    return None


def _schema_path() -> Path | None:
    here = Path(__file__).parent              # deliberately NOT resolved: a
    real = Path(__file__).resolve().parent    # symlinked copy looks beside itself first
    for cand in (here.parent / "references" / "ledger-schema.json",
                 real.parent / "references" / "ledger-schema.json"):
        if cand.exists():
            return cand
    return None


def validate_full(data: Any) -> list[str]:
    """Sanity checker (always) + JSON Schema (when jsonschema is installed)."""
    errors = list(_sanity_validate(data))
    schema_file = _schema_path()
    try:
        import jsonschema  # type: ignore
    except ModuleNotFoundError:
        print("NOTE: jsonschema not installed; JSON Schema layer skipped, "
              "sanity checks still applied.", file=sys.stderr)
        return errors
    if schema_file is None:
        errors.append("FATAL: references/ledger-schema.json not found beside the tool")
        return errors
    schema = json.loads(schema_file.read_text(encoding="utf-8"))
    for err in jsonschema.Draft202012Validator(schema).iter_errors(data):
        where = "/".join(map(str, err.absolute_path)) or "$"
        errors.append(f"JSON Schema: {where}: {err.message}")
    return errors


def write_atomic(ledger: dict, out: str | Path) -> list[str]:
    """Hash, validate, temp-write, reparse, atomic rename. Returns errors;
    an empty list means the file was written."""
    out = Path(out)
    for key in ("character", "sidekick"):
        if isinstance(ledger.get(key), dict):
            sync_hit_dice(ledger[key])
    ledger.setdefault("save_metadata", {})["content_hash"] = compute_content_hash(ledger)
    errors = validate_full(ledger)
    if errors:
        return errors
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(out.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(ledger, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        json.loads(Path(tmp).read_text(encoding="utf-8"))
        os.replace(tmp, out)
    except Exception as exc:
        Path(tmp).unlink(missing_ok=True)
        return [f"write failed: {exc}"]
    return []


def write_or_raise(ledger: dict, out: str | Path) -> None:
    errors = write_atomic(ledger, out)
    if errors:
        raise ToolError(E_VALID, "VALIDATION FAILED -- nothing written:\n"
                        + "\n".join(f"  - {e}" for e in errors))


def run(main_fn) -> None:
    """Standard top-level wrapper: ToolError -> stderr + exit code."""
    try:
        code = main_fn()
    except ToolError as exc:
        print(str(exc), file=sys.stderr)
        code = exc.code
    raise SystemExit(code)


# ---------------------------------------------------------------------------
# file-naming contract
# ---------------------------------------------------------------------------
# save file  ledger_<slug>.json  last durable snapshot; written ONLY by
#                                checkpoint / endsession / importcharacter
# live file  live_<slug>.json    the live campaign state during play; every
#                                in-play tool mutates it in place

def save_name(slug: str) -> str:
    return f"ledger_{slug}.json"


def live_name(slug: str) -> str:
    return f"live_{slug}.json"


def _slug(ledger: dict) -> str:
    slug = ledger.get("campaign_slug")
    if not isinstance(slug, str) or not slug:
        raise ToolError(E_USAGE, "ledger has no usable campaign_slug")
    return slug


def require_save_path(ledger: dict, out: str | Path) -> Path:
    out = Path(out)
    expected = save_name(_slug(ledger))
    if out.name != expected:
        raise ToolError(E_USAGE, f"save path {out.name!r} does not match campaign_slug "
                        f"(expected {expected!r}). Refusing to risk overwriting a "
                        "different campaign's file.")
    return out


def require_live_path(ledger: dict, path: str | Path) -> Path:
    path = Path(path)
    expected = live_name(_slug(ledger))
    if path.name != expected:
        raise ToolError(E_USAGE, f"live path {path.name!r} does not match campaign_slug "
                        f"(expected {expected!r}). In-play tools mutate the live file; "
                        "the save file is written only by checkpoint/endsession/import.")
    return path


# ---------------------------------------------------------------------------
# sessions
# ---------------------------------------------------------------------------
# session_number = the session currently open, or the most recently closed one.
# 0 means no session has ever been opened. Opened (+1) only by
# `startsession_tool.py resume` on an inactive ledger; never changed by saves.

OPEN_STATUSES = {"active", "interrupted", "recovery"}


def session_is_open(ledger: dict) -> bool:
    return (ledger.get("save_metadata") or {}).get("session_status") in OPEN_STATUSES


def current_session(ledger: dict) -> int:
    value = (ledger.get("save_metadata") or {}).get("session_number")
    return value if isinstance(value, int) and value >= 0 else 0


def require_open_session(ledger: dict, what: str) -> None:
    if not session_is_open(ledger):
        raise ToolError(E_USAGE, f"{what} requires an open session, but session_status is "
                        f"{(ledger.get('save_metadata') or {}).get('session_status')!r}. "
                        "Run `startsession_tool.py resume` first.")


# ---------------------------------------------------------------------------
# save bookkeeping
# ---------------------------------------------------------------------------

def make_save_id(stamp: str, revision: int) -> str:
    dt = parse_ts(stamp)
    head = f"{dt:%Y%m%d-%H%M%S}" if dt else "nodate"
    return f"save-{head}-r{revision}-{uuid.uuid4().hex[:6]}"


def begin_save(ledger: dict, stamp: str, save_type: str, *, consume_recovery: bool) -> list[str]:
    """Revision bump + provenance shared by every durable write. The caller
    sets its own type-specific timestamps (last_checkpoint / last_session_end)."""
    notes: list[str] = []
    sm = ledger.setdefault("save_metadata", {})
    old_rev = ledger.get("ledger_revision", 0)
    ledger["ledger_revision"] = old_rev + 1
    sm["source_revision"] = old_rev
    notes.append(f"ledger_revision: {old_rev} -> {old_rev + 1}")
    sm["save_id"] = make_save_id(stamp, old_rev + 1)
    if consume_recovery and sm.get("pending_recovery_save"):
        sm["save_type"] = "recovery"
        sm["pending_recovery_save"] = False
        notes.append("save_type: recovery (pending_recovery_save consumed and cleared)")
    else:
        sm["save_type"] = save_type
        notes.append(f"save_type: {save_type}")
    sm["saved_at"] = stamp
    sm["last_state_save"] = stamp
    return notes


def write_save_and_live(ledger: dict, save_path: Path, live_path: Path | None) -> list[str]:
    """Durable write: the save file first, then the live file with identical
    content so live revision == saved revision. Raises on validation failure."""
    write_or_raise(ledger, save_path)
    notes = [f"save written: {save_path}"]
    if live_path is not None and live_path.resolve() != save_path.resolve():
        errors = write_atomic(ledger, live_path)
        if errors:
            raise ToolError(E_VALID, f"save file written, but live file {live_path} failed: {errors}")
        notes.append(f"live file synced: {live_path}")
    return notes


# ---------------------------------------------------------------------------
# merge formulas (/levelup and /importcharacter -- one formula, not two)
# ---------------------------------------------------------------------------

def ability_mod(score: Any) -> int:
    if not isinstance(score, (int, float)) or isinstance(score, bool):
        raise ToolError(E_TYPE, f"ability score must be a raw number, got {score!r}")
    return (int(score) - 10) // 2


def merge_hp(old_cur: float, old_max: float, new_max: float) -> tuple[float, str]:
    """Raising max HP is not healing: damage taken carries over; 0 stays 0."""
    if old_cur <= 0:
        return 0, "current HP was 0 and stays 0 (a max change is not a revival)"
    damage = old_max - old_cur
    new_cur = max(0, min(new_max - damage, new_max))
    return new_cur, f"carried {damage} damage taken across max {old_max} -> {new_max}"


def hp_per_level(creature: dict) -> int:
    """What every level adds on top of its Hit Die: CON modifier plus
    hp_bonus_per_level (Dwarven Toughness +1, Tough +2, ...)."""
    con = (creature.get("abilities") or {}).get("con", 10)
    bonus = creature.get("hp_bonus_per_level", 0)
    if not isinstance(bonus, int) or isinstance(bonus, bool):
        raise ToolError(E_TYPE, f"hp_bonus_per_level must be an integer, got {bonus!r}")
    return ability_mod(con) + bonus


def per_level_text(creature: dict) -> str:
    con = ability_mod((creature.get("abilities") or {}).get("con", 10))
    bonus = creature.get("hp_bonus_per_level", 0)
    return f"{con:+d} CON" + (f" {bonus:+d} bonus" if bonus else "")


def retro_hp(creature: dict, old_per: int, new_per: int, label: str) -> str | None:
    """A per-level HP change (CON modifier, hp_bonus_per_level) applies to every
    level already held: hp_max moves by delta x level, and damage taken carries
    across (merge_hp). Returns a note, or None when nothing moved. Levels whose
    gain was raised to the 1 HP minimum are not special-cased."""
    levels = creature.get("level")
    if old_per == new_per or not isinstance(levels, int):
        return None
    old_max, old_cur = creature["hp_max"], creature["hp_current"]
    new_max = max(levels, old_max + (new_per - old_per) * levels)
    new_cur, why = merge_hp(old_cur, old_max, new_max)
    creature["hp_max"], creature["hp_current"] = new_max, new_cur
    note = (f"{label}.hp_max: per-level {old_per:+d} -> {new_per:+d} x {levels} levels: "
            f"{old_max} -> {new_max}; hp_current {old_cur} -> {new_cur} ({why})")
    clamp = clamp_hp(creature, label)
    return note + (f"; {clamp}" if clamp else "")


# ---------------------------------------------------------------------------
# effective HP maximum (exhaustion 4+, hp_max_reductions)
# ---------------------------------------------------------------------------
# hp_max is the unreduced maximum and only level-up, import and /sudo move it.
# What caps healing and rest recovery is the effective maximum: halved
# (rounded down, at least 1) at exhaustion 4+, then lowered by every
# hp_max_reductions entry (Life Drain and the like; a long rest clears them).

def hp_max_reduction(creature: dict) -> int:
    return sum(r["amount"] for r in creature.get("hp_max_reductions") or []
               if isinstance(r, dict) and isinstance(r.get("amount"), int)
               and not isinstance(r.get("amount"), bool))


def effective_hp_max(creature: dict) -> int:
    mx = creature.get("hp_max")
    if not isinstance(mx, (int, float)) or isinstance(mx, bool):
        return 0
    mx = int(mx)
    exhaustion = creature.get("exhaustion") or 0
    if isinstance(exhaustion, (int, float)) and exhaustion >= 4:
        mx = max(1, mx // 2)
    return max(0, mx - hp_max_reduction(creature))


def hp_max_text(creature: dict) -> str:
    """'34', or '10 (of 34: exhaustion 4, -7 reduced)' when the max is reduced."""
    eff, mx = effective_hp_max(creature), creature.get("hp_max", "?")
    if eff == mx or not isinstance(mx, (int, float)):
        return str(mx)
    why = []
    if (creature.get("exhaustion") or 0) >= 4:
        why.append(f"exhaustion {creature['exhaustion']}")
    if hp_max_reduction(creature):
        why.append(f"-{hp_max_reduction(creature)} reduced")
    return f"{eff} (of {mx}: {', '.join(why)})"


def clamp_hp(creature: dict, label: str) -> str | None:
    """Lower hp_current to the effective maximum; returns a note when it moved."""
    eff, cur = effective_hp_max(creature), creature.get("hp_current")
    if isinstance(cur, (int, float)) and cur > eff:
        creature["hp_current"] = eff
        return f"{label}: HP {cur}->{eff} (effective max {hp_max_text(creature)})"
    return None


def derive_hp(creature: dict, method: str | None) -> dict:
    """Max HP from Hit Dice, CON and hp_bonus_per_level (2014 PHB / SRD rule:
    level 1 = the first class's die, maximized; each later level = die/2 + 1
    under 'fixed', 1..die under 'rolled'; every level + per-level, minimum 1).
    Returns {'exact': n} for fixed, {'low': a, 'high': b} for rolled, and
    'lines' showing the arithmetic. Temporary max-HP effects are not modeled."""
    per = hp_per_level(creature)
    classes = creature.get("classes")
    if classes:
        dice = [(c.get("hit_die"), c.get("level", 0), str(c.get("class"))) for c in classes]
    else:
        dice = [((creature.get("hit_dice") or {}).get("die"), creature.get("level", 0),
                 str(creature.get("class")))]
    for die, n, cls in dice:
        if die_faces(die) is None or not isinstance(n, int) or n < 1:
            raise ToolError(E_TYPE, f"{cls}: cannot derive HP from hit die {die!r} x level {n!r}")
    text = per_level_text(creature)
    first_die, first_n, first_cls = dice[0]
    faces = die_faces(first_die)
    level1 = max(1, faces + per)
    lines = [f"level 1 ({first_cls}): {first_die} max {faces} {text} = {level1}"]
    low = high = exact = level1
    for i, (die, n, cls) in enumerate(dice):
        later = n - 1 if i == 0 else n
        if later <= 0:
            continue
        faces = die_faces(die)
        fixed = max(1, faces // 2 + 1 + per)
        exact += later * fixed
        low += later * max(1, 1 + per)
        high += later * max(1, faces + per)
        lines.append(f"{later} more {cls} level(s): {later} x ({die}: fixed {faces // 2 + 1}, "
                     f"rolled 1-{faces}) {text}")
    if method == "fixed":
        return {"exact": exact, "lines": lines}
    return {"low": low, "high": high, "lines": lines}


def merge_pool(old: dict | None, new_max: float, label: str) -> tuple[dict, str]:
    """Preserve spent uses when a maximum changes; a brand-new pool starts full."""
    if not isinstance(new_max, (int, float)) or isinstance(new_max, bool) or new_max < 0:
        raise ToolError(E_TYPE, f"{label}: max must be a nonnegative number, got {new_max!r}")
    if not isinstance(old, dict):
        return {"current": new_max, "max": new_max}, f"{label}: new resource, starts full"
    old_cur, old_max = old.get("current", 0), old.get("max", 0)
    spent = max(0, old_max - old_cur)
    merged = dict(old)
    merged["max"] = new_max
    merged["current"] = max(0, min(new_max - spent, new_max))
    return merged, f"{label}: preserved {spent} spent, max {old_max} -> {new_max}"


def merge_pools(actor: dict, field: str, specs: dict, notes: list[str]) -> None:
    """Merge a {key: {max, recharge}} patch block into actor[field]. A brand-new
    pool must declare its recharge tag -- /rest cannot recharge an untagged pool."""
    if not isinstance(specs, dict):
        raise ToolError(E_TYPE, f"patch.{field} must be an object")
    pools = actor.setdefault(field, {})
    for key, spec in specs.items():
        key = str(key)
        new_max = spec.get("max") if isinstance(spec, dict) else spec
        existing = pools.get(key)
        merged, note = merge_pool(existing, new_max, f"{field}.{key}")
        tag = spec.get("recharge") if isinstance(spec, dict) else None
        if tag is not None:
            merged["recharge"] = canonical_recharge(tag)
        elif existing is None:
            if field == "spell_slots":
                merged["recharge"] = "long rest"
                note += " (recharge defaulted to 'long rest'; pass recharge for Pact Magic)"
            else:
                raise ToolError(E_TYPE, f"patch.{field}.{key} is a new pool with no recharge "
                                "tag; state it ('short rest', 'long rest', 'dawn', ...)")
        pools[key] = merged
        notes.append(note)


# ---------------------------------------------------------------------------
# hit dice: one {current, max, die}, or per-die pools for a mixed-die multiclass
# ---------------------------------------------------------------------------

def die_faces(die: Any) -> int | None:
    d = str(die or "").strip().lower()
    return int(d[1:]) if HIT_DIE_RE.fullmatch(d) else None


def hd_pools(hd: Any) -> dict | None:
    """The per-die pools, or None for the single-die form."""
    pools = hd.get("pools") if isinstance(hd, dict) else None
    return pools if isinstance(pools, dict) and pools else None


def sync_hit_dice(creature: dict) -> None:
    """hit_dice.current/max are derived when pools exist. Called by write_atomic,
    so every tool that touches a pool writes consistent totals."""
    hd = creature.get("hit_dice")
    pools = hd_pools(hd)
    if pools is None:
        return
    hd["current"] = sum(p.get("current", 0) for p in pools.values() if isinstance(p, dict))
    hd["max"] = sum(p.get("max", 0) for p in pools.values() if isinstance(p, dict))


def hd_spent_by_die(hd: Any) -> dict[str, float]:
    if not isinstance(hd, dict):
        return {}
    pools = hd_pools(hd)
    if pools is not None:
        return {d: max(0, p.get("max", 0) - p.get("current", 0)) for d, p in pools.items()}
    die = str(hd.get("die", "")).strip().lower()
    return {die: max(0, hd.get("max", 0) - hd.get("current", 0))} if die else {}


def rebuild_hit_dice(creature: dict, notes: list[str]) -> None:
    """Re-derive hit_dice from creature['classes'] (no-op without classes).
    Spent dice carry over per die; dice of a newly added die type start full.
    One distinct die -> {current, max, die}; several -> pools."""
    targets = hit_die_targets(creature.get("classes"))
    if targets is None:
        if "classes" in creature:
            raise ToolError(E_TYPE, "character.classes must be a nonempty list of "
                            "{class, level >= 1, hit_die d6|d8|d10|d12}")
        return
    old = creature.get("hit_dice") if isinstance(creature.get("hit_dice"), dict) else {}
    spent = hd_spent_by_die(old)
    extra = {k: v for k, v in old.items() if k not in ("current", "max", "die", "pools")}
    for die, n in spent.items():
        if n and die not in targets:
            notes.append(f"hit_dice: {n} spent {die} dropped (no class uses {die} now)")
    if len(targets) == 1:
        die, total = next(iter(targets.items()))
        cur = max(0, total - min(spent.get(die, 0), total))
        creature["hit_dice"] = dict(extra, current=cur, max=total, die=die)
        notes.append(f"hit_dice: {cur}/{total} {die}")
        return
    pools = {}
    for die in sorted(targets, key=lambda d: -(die_faces(d) or 0)):
        total = targets[die]
        pools[die] = {"current": max(0, total - min(spent.get(die, 0), total)), "max": total}
    creature["hit_dice"] = dict(extra, pools=pools)
    sync_hit_dice(creature)
    notes.append("hit_dice: " + ", ".join(f"{p['current']}/{p['max']} {d}" for d, p in pools.items())
                 + " (spent dice preserved per die)")


def classes_from_single(creature: dict) -> list[dict]:
    """Seed character.classes from a single-class record (class, subclass,
    level, hit_dice.die) the first time a second class is taken."""
    die = str((creature.get("hit_dice") or {}).get("die", "")).strip().lower()
    if not HIT_DIE_RE.fullmatch(die):
        raise ToolError(E_TYPE, f"hit_dice.die {die!r} is not a die; cannot seed classes. "
                        "Pass the full classes list instead")
    entry = {"class": str(creature.get("class") or "").strip(), "level": creature.get("level"),
             "hit_die": die}
    if not entry["class"]:
        raise ToolError(E_TYPE, "character.class is empty; cannot seed classes")
    if creature.get("subclass"):
        entry["subclass"] = creature["subclass"]
    return [entry]


# ---------------------------------------------------------------------------
# recharge tags
# ---------------------------------------------------------------------------
RECHARGE_SHORT = {"short", "short rest"}
RECHARGE_LONG = {"long", "long rest"}


def normalize_recharge(tag: Any) -> str | None:
    """'short' | 'long' | None (anything else is not rest-driven)."""
    if not isinstance(tag, str):
        return None
    t = tag.strip().lower()
    if t in RECHARGE_SHORT:
        return "short"
    if t in RECHARGE_LONG:
        return "long"
    return None


def canonical_recharge(tag: Any) -> Any:
    norm = normalize_recharge(tag)
    return {"short": "short rest", "long": "long rest"}.get(norm, tag)


# ---------------------------------------------------------------------------
# Timed effects
#
# An entry may link to creature state:
#   who            "character" | "sidekick": the caster / bearer
#   concentration  true -> while active, who.concentration == name; ending
#                  concentration ends the effect and vice versa
#   temp_hp        temp HP the effect granted to `who`; temp_hp_active is true
#                  while that grant is still the creature's temp HP, so expiry
#                  removes what is left of it (and nothing it does not own)
# Entries without `who` (older ledgers, world effects) just expire.
# ---------------------------------------------------------------------------

def effect_label(eff: Any) -> str:
    if not isinstance(eff, dict):
        return str(eff)
    name = eff.get("name") or eff.get("effect") or "effect"
    return f"{name} ({eff['who']})" if eff.get("who") else str(name)


def _unlink_effect(ledger: dict, eff: dict, *, keep_concentration: bool = False) -> list[str]:
    """Clear the creature state an ending effect owns; return report lines."""
    who = eff.get("who")
    c = ledger.get(who) if who in ("character", "sidekick") else None
    if not isinstance(c, dict):
        return []
    lines = []
    if eff.get("concentration") and not keep_concentration:
        conc = c.get("concentration")
        if isinstance(conc, str) and conc.casefold() == str(eff.get("name", "")).casefold():
            c["concentration"] = None
            lines.append(f"  {who}: concentration on {conc!r} ends")
    granted = eff.get("temp_hp") or 0
    temp = c.get("temp_hp") or 0
    if eff.get("temp_hp_active") and 0 < temp <= granted:
        c["temp_hp"] = 0
        lines.append(f"  {who}: temp HP {temp}->0 (granted by {eff.get('name')})")
    eff["temp_hp_active"] = False
    return lines


def end_timed_effects(ledger: dict, match, tag: str, **unlink) -> list[str]:
    """Remove every timed effect for which match(eff) is true, unlinking its
    state. tag prefixes the report line (EXPIRED / ENDED)."""
    kept, lines = [], []
    for eff in ledger.get("timed_effects") or []:
        if isinstance(eff, dict) and match(eff):
            lines.append(f"{tag}: {effect_label(eff)}")
            lines += _unlink_effect(ledger, eff, **unlink)
        else:
            kept.append(eff)
    ledger["timed_effects"] = kept
    return lines


def release_temp_hp_grants(ledger: dict, who: str) -> None:
    """who's temp HP no longer comes from any effect (replaced or depleted)."""
    for eff in ledger.get("timed_effects") or []:
        if isinstance(eff, dict) and eff.get("who") == who:
            eff["temp_hp_active"] = False


def reconcile_timed_effects(ledger: dict) -> list[str]:
    """Bring effect links in line with creature state after any mutation:
    a concentration effect whose caster is no longer concentrating on it ends
    (failed save, new spell, unconscious, death), and a creature with no temp
    HP left owes none to any effect. Idempotent; returns report lines."""
    lines = []
    for who in ("character", "sidekick"):
        c = ledger.get(who)
        if not isinstance(c, dict):
            continue
        conc = c.get("concentration")
        conc = conc.casefold() if isinstance(conc, str) else None

        def lost(e, who=who, conc=conc):
            return (e.get("who") == who and e.get("concentration")
                    and str(e.get("name", "")).casefold() != conc)
        lines += end_timed_effects(ledger, lost, "ENDED (concentration lost)", keep_concentration=True)
        if not c.get("temp_hp"):
            release_temp_hp_grants(ledger, who)
    return lines


def expire_timed_effects(ledger: dict, now_dt: datetime) -> list[str]:
    """Remove timed_effects whose expires_at <= now_dt, clearing the
    concentration and temp HP they own; return report lines."""
    def due(eff):
        exp = parse_ts(eff.get("expires_at"))
        return exp is not None and exp <= now_dt
    return end_timed_effects(ledger, due, "EXPIRED")


# ---------------------------------------------------------------------------
# Campaign Memory Anchor + memory record
# ---------------------------------------------------------------------------

def _npc_line(npc: dict) -> str:
    bits = [str(v) for v in (npc.get("disposition"), npc.get("status"), npc.get("relationship")) if v]
    name = npc.get("name", "unnamed")
    return f"{name} ({', '.join(bits)})" if bits else str(name)


def _creature_line(creature: dict | None, label: str) -> str | None:
    if not creature:
        return None
    return (f"{creature.get('name', label)} Lvl {creature.get('level', '?')} "
            f"HP {creature.get('hp_current', '?')}/{hp_max_text(creature)} "
            f"AC {creature.get('ac', '?')}")


def render_anchor(ledger: dict) -> str:
    char = ledger.get("character") or {}
    sm = ledger.get("save_metadata") or {}
    npcs = "; ".join(_npc_line(n) for n in ledger.get("npcs") or [] if isinstance(n, dict)) or "none recorded"
    currency = ", ".join(f"{v}{k}" for k, v in (char.get("currency") or {}).items() if v) or "none"
    inv = ", ".join(f"{i.get('item', '?')} x{i.get('qty', 1)}"
                    for i in char.get("inventory") or [] if isinstance(i, dict)) or "none"
    threats = "; ".join(f"{t.get('name', '?')}: {t.get('value', t.get('status', '?'))}"
                        for t in ledger.get("clocks_and_threats") or [] if isinstance(t, dict)) or "none"
    snaps = [s for s in (_creature_line(char, "character"),
                         _creature_line(ledger.get("sidekick"), "sidekick")) if s]
    rulings = "; ".join(str(r) for r in ledger.get("unresolved_rulings") or []) or "none"
    overrides = "; ".join(
        f"{o.get('path', '?')}: {o.get('old', '?')}->{o.get('new', '?')} "
        f"({o.get('scope_note') or o.get('reason') or 'no reason given'})"
        for o in (ledger.get("sudo_overrides") or [])[-3:] if isinstance(o, dict)) or "none"
    corrections = "; ".join(
        f"{c.get('path', '?')}: {c.get('old', '?')}->{c.get('new', '?')} ({c.get('reason', 'no reason given')})"
        for c in (ledger.get("state_corrections") or [])[-3:] if isinstance(c, dict)) or "none"
    return "\n".join([
        "=== CAMPAIGN MEMORY ANCHOR ===",
        f"TIMESTAMP: {sm.get('last_state_save', '?')}",
        f"LEDGER REVISION: {ledger.get('ledger_revision', '?')}",
        f"SESSION: {sm.get('session_number', '?')} ({sm.get('session_status', '?')})",
        f"CURRENT LOCATION & TIME: {ledger.get('current_location', '?')} — {ledger.get('in_game_datetime', '?')}",
        f"MAIN OBJECTIVE: {ledger.get('main_objective', '?')}",
        f"KEY NPCS & SIDEKICKS: {npcs}",
        f"INVENTORY / RESOURCES: {currency}; {inv}",
        f"ACTIVE THREATS & CLOCKS: {threats}",
        f"CHARACTER SNAPSHOT: {' | '.join(snaps) if snaps else 'none'}",
        f"OPEN RULINGS: {rulings}",
        f"SUDO OVERRIDES: {overrides}",
        f"STATE CORRECTIONS: {corrections}",
        "==============================",
    ])


RECORD_BEGIN = "=== CAMPAIGN MEMORY RECORD ==="
RECORD_JSON = "--- RECOVERY_SNAPSHOT_JSON ---"
RECORD_END = "=== END CAMPAIGN MEMORY RECORD ==="
ANCHOR_MARK = "--- HUMAN ANCHOR ---"


def render_memory_record(ledger: dict) -> str:
    sm = ledger.get("save_metadata") or {}
    return "\n".join([
        RECORD_BEGIN,
        f"CAMPAIGN_SLUG: {ledger.get('campaign_slug', '?')}",
        f"LEDGER_REVISION: {ledger.get('ledger_revision', '?')}",
        f"LAST_STATE_SAVE: {sm.get('last_state_save', '?')}",
        f"SAVE_TYPE: {sm.get('save_type', '?')}",
        f"CONTENT_HASH: {sm.get('content_hash', '?')}",
        ANCHOR_MARK,
        render_anchor(ledger),
        RECORD_JSON,
        json.dumps(ledger, indent=2, ensure_ascii=False),
        RECORD_END,
    ])


def parse_memory_record(text: str) -> dict:
    """Extract and verify the RECOVERY_SNAPSHOT_JSON from a memory record.
    Header fields must agree with the JSON, and the content hash must match."""
    if RECORD_JSON not in text:
        raise ToolError(E_USAGE, "no RECOVERY_SNAPSHOT_JSON section found; a human anchor alone "
                        "is not a full backup (use overlay-anchor instead)")
    body = text.split(RECORD_JSON, 1)[1]
    body = body.split(RECORD_END, 1)[0] if RECORD_END in body else body
    try:
        ledger = json.loads(body.strip())
    except json.JSONDecodeError as exc:
        raise ToolError(E_USAGE, f"RECOVERY_SNAPSHOT_JSON does not parse ({exc}); the record "
                        "was truncated or altered in storage") from None
    # Header keys come only from above the anchor: anchor text (objectives,
    # NPC notes) can contain lines that look like header keys.
    header_text = text.split(RECORD_JSON, 1)[0].split(ANCHOR_MARK, 1)[0]
    header = {}
    for line in header_text.splitlines():
        if ":" in line and line.split(":", 1)[0].isupper():
            key, value = line.split(":", 1)
            header[key.strip()] = value.strip()
    if header.get("CAMPAIGN_SLUG") not in (None, ledger.get("campaign_slug")):
        raise ToolError(E_USAGE, "record header CAMPAIGN_SLUG disagrees with its JSON")
    if header.get("LEDGER_REVISION") not in (None, str(ledger.get("ledger_revision"))):
        raise ToolError(E_USAGE, "record header LEDGER_REVISION disagrees with its JSON")
    problem = verify_content_hash(ledger)
    if problem:
        raise ToolError(E_USAGE, problem)
    return ledger


def emit_memory_record(ledger: dict, memory_out: str | None) -> None:
    """Print the memory record, or write it to a file and say so."""
    record = render_memory_record(ledger)
    if memory_out:
        Path(memory_out).parent.mkdir(parents=True, exist_ok=True)
        Path(memory_out).write_text(record + "\n", encoding="utf-8")
        print(f"\nMemory record written to {memory_out} (store it verbatim; one per campaign).")
        print("\n" + ANCHOR_MARK)
        print(render_anchor(ledger))
    else:
        print("\n--- Persist this to platform memory verbatim (one record per campaign) ---\n")
        print(record)


# ---------------------------------------------------------------------------
# advancement contract (/levelup and /importcharacter)
# ---------------------------------------------------------------------------
RUNGS_AHEAD = 2  # milestone mode keeps the next two rungs committed at all times


def add_ladder_rungs(adv: dict, entries: Any, above_level: int, notes: list[str]) -> None:
    if adv.get("mode") != "milestone":
        raise ToolError(E_TYPE, "ladder_add only applies in milestone mode")
    if not isinstance(entries, list):
        raise ToolError(E_TYPE, "ladder_add must be a list of {level, trigger}")
    existing = {r.get("level") for r in adv.get("ladder") or [] if isinstance(r, dict)}
    for rung in entries:
        if (not isinstance(rung, dict) or not isinstance(rung.get("level"), int)
                or not above_level < rung["level"] <= 20 or not str(rung.get("trigger", "")).strip()):
            raise ToolError(E_TYPE, f"ladder_add entry {rung!r}: needs level {above_level + 1}..20 "
                            "and a nonempty trigger")
        if rung["level"] in existing:
            raise ToolError(E_TYPE, f"ladder_add: rung {rung['level']} is already committed")
        adv.setdefault("ladder", []).append({"level": rung["level"], "trigger": str(rung["trigger"]),
                                             "reached": False})
        existing.add(rung["level"])
        notes.append(f"advancement.ladder: committed rung {rung['level']} ({rung['trigger']!r})")


def require_rungs_ahead(adv: dict, level: int) -> None:
    """Milestone invariant: rungs level+1 .. level+RUNGS_AHEAD (capped at 20) exist."""
    if adv.get("mode") != "milestone":
        return
    have = {r.get("level") for r in adv.get("ladder") or [] if isinstance(r, dict)}
    missing = [lv for lv in range(level + 1, min(level + RUNGS_AHEAD, 20) + 1) if lv not in have]
    if missing:
        raise ToolError(E_TYPE, f"milestone: commit ladder rung(s) {missing} now (patch.ladder_add). "
                        "A trigger must exist before it can be reached; deciding later is a "
                        "retroactive ruling")


def mark_rung_reached(adv: dict, level: int) -> bool:
    for rung in adv.get("ladder") or []:
        if isinstance(rung, dict) and rung.get("level") == level and not rung.get("reached"):
            rung["reached"] = True
            return True
    return False
