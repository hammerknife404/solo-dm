#!/usr/bin/env python3
"""importcharacter_tool.py - first import and re-import merge (5e / 2014).

Sheet extraction and field mapping stay with the model; this tool owns the
arithmetic and the write.

  new    --character C.json --setup S.json --advancement A.json
         --slug SLUG --name NAME --out ledger_<slug>.json [--now ISO]
         New campaign (sheet import, or "New Campaign Setup" with a hand-built
         character and sheet_source.origin "manual"). Writes revision 1,
         save_type initial, session_status inactive, session_number 0. Refuses
         to overwrite an existing file. Next step: startsession resume.

  merge  LEDGER --patch P.json --out ledger_<slug>.json [--now ISO]
         Re-import onto an existing campaign: replace build fields, preserve
         campaign state, damage/spent-preserving merges, revision +1,
         save_type import. LEDGER should be the live file when one exists; the
         live file is synced to the result.

Exit codes: 0 ok, 4 level increase without a fired trigger, 10 usage,
12 patch conflict, 13 validation.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import ledger_core as core  # noqa: E402

VALID_MODES = {"milestone", "xp", "player_tracked"}
REPLACE_FROM_SHEET = (
    "subclass", "abilities", "proficiency_bonus", "saving_throws", "skills", "expertise",
    "proficiencies", "features", "feats", "attacks", "spellcasting", "known_spells",
    "prepared_spells", "passive_perception", "passive_investigation", "passive_insight",
    "initiative", "speed", "ac", "size", "senses", "languages", "resistances", "immunities",
    "vulnerabilities", "sheet_source", "species", "background", "backstory_notes",
)
MERGE_KEYS = ("level", "hp_max", "hit_dice", "classes", "spell_slots", "class_resources",
              "inventory_additions", "remove_spell_slots", "xp_current", "xp_next", "ladder_add")
PRESERVED = (
    "conditions", "exhaustion", "death_saves", "concentration", "temp_hp", "inspiration",
    "currency", "inventory", "hp_current", "rest_state", "advancement", "xp_mode", "encumbrance",
    "attunement", "class", "name", "rules_edition",
)


def conflict(msg: str) -> core.ToolError:
    return core.ToolError(core.E_TYPE, f"patch conflict: {msg}")


# ---------------------------------------------------------------------------
# new
# ---------------------------------------------------------------------------

def check_contract(adv: dict, level: int) -> None:
    if not isinstance(adv, dict):
        raise conflict("--advancement must be a JSON object")
    mode = adv.get("mode")
    if mode not in VALID_MODES:
        raise conflict(f"advancement.mode must be one of {sorted(VALID_MODES)} (asked, never defaulted)")
    if adv.get("hp_method") not in {"rolled", "fixed"}:
        raise conflict("advancement.hp_method must be 'rolled' or 'fixed' (asked once, at setup)")
    if mode == "milestone":
        for rung in adv.get("ladder") or []:
            if not isinstance(rung, dict) or not isinstance(rung.get("level"), int) or not rung.get("trigger"):
                raise conflict(f"ladder rung {rung!r} needs an integer level and a trigger")
            if rung["level"] <= level:
                raise conflict(f"ladder rung {rung['level']} is not above the starting level {level}")
            rung.setdefault("reached", False)
        core.require_rungs_ahead(adv, level)
    if mode == "xp":
        cur, nxt = adv.get("xp_current"), adv.get("xp_next")
        if not isinstance(cur, int) or not isinstance(nxt, int) or nxt <= cur:
            raise conflict("xp mode needs integer xp_current < xp_next")
    if mode == "player_tracked":
        for banned in ("ladder", "xp_current", "xp_next"):
            if adv.get(banned) not in (None, [], {}):
                raise conflict(f"player_tracked stores no {banned}; keep only advancement.log")
    adv.setdefault("log", [])


def normalize_pools(char: dict, notes: list[str]) -> None:
    for field in ("spell_slots", "class_resources"):
        for key, pool in (char.get(field) or {}).items():
            if not isinstance(pool, dict):
                raise conflict(f"character.{field}.{key} must be an object with max (and recharge)")
            pool.setdefault("current", pool.get("max"))
            if pool.get("recharge") is None:
                if field == "spell_slots":
                    pool["recharge"] = "long rest"
                else:
                    raise conflict(f"class_resources.{key} has no recharge tag; state it "
                                   "('short rest', 'long rest', 'dawn', ...) -- /rest reads it")
            pool["recharge"] = core.canonical_recharge(pool["recharge"])


def cmd_new(args) -> int:
    out = Path(args.out)
    if out.name != core.save_name(args.slug):
        raise core.ToolError(core.E_USAGE, f"--out must be named {core.save_name(args.slug)}")
    if out.exists():
        raise core.ToolError(core.E_USAGE, f"{out} already exists. `new` never overwrites a campaign; "
                             "use `merge` to re-import, or pick a different slug")
    character = core.load_json(args.character)
    setup = core.load_json(args.setup) if args.setup else {}
    adv = core.load_json(args.advancement)
    if not isinstance(character, dict) or not isinstance(setup, dict):
        raise core.ToolError(core.E_USAGE, "--character and --setup must be JSON objects")
    for dead in ("heroic_inspiration", "weapon_masteries"):
        if dead in character:
            raise conflict(f"character.{dead} is 2024-only; resolve it with the player first")
    stamp = core.now_iso(args.now)
    notes: list[str] = []
    char = copy.deepcopy(character)
    check_contract(adv, char.get("level", 1))
    char["rules_edition"] = "2014"
    char["advancement"] = adv
    char.pop("xp_mode", None)
    char.setdefault("hp_current", char.get("hp_max"))
    char.setdefault("temp_hp", 0)
    char.setdefault("conditions", [])
    char.setdefault("exhaustion", 0)
    char.setdefault("inspiration", False)
    char.setdefault("death_saves", {"successes": 0, "failures": 0})
    char.setdefault("spell_slots", {})
    char.setdefault("class_resources", {})
    char.setdefault("inventory", [])
    hd = char.get("hit_dice") or {}
    hd.setdefault("current", hd.get("max"))
    char["hit_dice"] = hd
    if "classes" in char:
        if core.hd_pools(hd):
            for pool in hd["pools"].values():
                if isinstance(pool, dict):
                    pool.setdefault("current", pool.get("max"))
        else:
            core.rebuild_hit_dice(char, notes)  # per-die pools when the classes' dice differ
    normalize_pools(char, notes)
    sheet = char.setdefault("sheet_source", {})
    if isinstance(sheet, dict):
        sheet.setdefault("origin", "manual")
        sheet.setdefault("imported", stamp)

    ledger = {
        "schema_version": "2.1.0", "engine_version": "5",
        "campaign_slug": args.slug, "campaign_name": args.name, "ledger_revision": 1,
        "save_metadata": {
            "save_id": core.make_save_id(stamp, 1), "save_type": "initial",
            "saved_at": stamp, "last_state_save": stamp, "last_checkpoint": None,
            "last_session_start": None, "last_session_end": None,
            "session_status": "inactive", "session_number": 0,
            "source_revision": 0, "recovery_note": None, "pending_recovery_save": False,
        },
        "in_game_datetime": setup.get("in_game_datetime"),
        "current_location": setup.get("current_location"),
        "main_objective": setup.get("main_objective"),
        "environment": setup.get("environment"),
        "light_and_visibility": setup.get("light_and_visibility"),
        "campaign_configuration": setup.get("campaign_configuration", {}),
        "house_rules": setup.get("house_rules", []),
        "content_boundaries": setup.get("content_boundaries",
                                        {"fade_to_black": [], "prohibited": [], "ask_first": []}),
        "narrative_preferences": setup.get("narrative_preferences", {}),
        "character": char, "sidekick": setup.get("sidekick"),
        "npcs": setup.get("npcs", []), "factions": setup.get("factions", []),
        "quests": setup.get("quests", []), "known_locations": setup.get("known_locations", []),
        "clocks_and_threats": setup.get("clocks_and_threats", []), "timed_effects": [],
        "combat_state": None, "blind_pools": [], "pending_session": None,
        "unresolved_rulings": [], "session_summaries": [], "sudo_overrides": [],
        "state_corrections": [],
    }
    unknown_setup = set(setup) - set(ledger)
    if unknown_setup:
        raise core.ToolError(core.E_USAGE, f"--setup has unrecognized keys {sorted(unknown_setup)}")
    if core.parse_ts(ledger["in_game_datetime"]) is None:
        notes.append("WARNING: in_game_datetime is not ISO-8601; rests and time advances cannot be "
                     "machine-checked. An ISO clock (e.g. 1492-03-01T08:00:00) is strongly recommended.")
    core.write_or_raise(ledger, out)
    print("=== NEW CAMPAIGN CREATED ===")
    print(f"  {args.slug}: {char.get('name')}, level {char.get('level')} {char.get('class')}")
    print("  revision 1, save_type initial, session_status inactive, session_number 0")
    print(f"  advancement: {adv['mode']} / hp {adv['hp_method']}")
    for n in notes:
        print(f"  {n}")
    print(f"\nWritten to {out}.\nNext: startsession_tool.py resume {out} --live "
          f"{out.parent / core.live_name(args.slug)}  (opens session 1)")
    return core.E_OK


# ---------------------------------------------------------------------------
# merge
# ---------------------------------------------------------------------------

def level_trigger(char: dict, old: int, new: int, patch: dict) -> str:
    adv = char.get("advancement") or {}
    mode = adv.get("mode")
    if mode == "player_tracked":
        return "player_tracked: the sheet's level is the declaration"
    if mode == "milestone":
        unreached = [lv for lv in range(old + 1, new + 1)
                     if not any(isinstance(r, dict) and r.get("level") == lv and r.get("reached")
                                for r in adv.get("ladder") or [])]
        if unreached:
            raise core.ToolError(core.E_TRIGGER, f"sheet is level {new} but milestone rung(s) {unreached} "
                                 "are not marked reached; mark them (state_tool 'milestone N') only if "
                                 "the fiction met them")
        return f"milestone rungs {old + 1}..{new} reached"
    if mode == "xp":
        cur = patch.get("xp_current", adv.get("xp_current"))
        if not isinstance(cur, int) or cur < adv.get("xp_next", 0):
            raise core.ToolError(core.E_TRIGGER, f"sheet is level {new} but XP {cur} has not reached "
                                 f"{adv.get('xp_next')}")
        if not isinstance(patch.get("xp_next"), int) or patch["xp_next"] <= cur:
            raise conflict("xp mode level increase: pass xp_next (threshold for the next level) > xp_current")
        return f"xp {cur} >= {adv.get('xp_next')}"
    raise core.ToolError(core.E_TRIGGER, "no advancement.mode committed")


def apply_merge(ledger: dict, patch: dict) -> list[str]:
    if not isinstance(patch, dict):
        raise conflict("patch must be a JSON object")
    bad = [k for k in patch if k in PRESERVED]
    if bad:
        raise conflict(f"{bad} are campaign state (or identity); a re-import never rewrites them. "
                       "Use state_tool, /sudo, or a state correction")
    unknown = [k for k in patch if k not in REPLACE_FROM_SHEET and k not in MERGE_KEYS]
    if unknown:
        raise conflict(f"unknown key(s) {unknown}; allowed {sorted(REPLACE_FROM_SHEET + MERGE_KEYS)}")
    char = ledger["character"]
    adv = char.setdefault("advancement", {})
    notes: list[str] = []
    old_level = char["level"]
    new_level = patch.get("level", old_level)
    if not isinstance(new_level, int) or isinstance(new_level, bool) or not 1 <= new_level <= 20:
        raise conflict("level must be an integer 1..20")
    if new_level < old_level:
        raise conflict(f"level {new_level} is below the ledger's {old_level}; a level loss is a "
                       "Class 2 /sudo-level decision, not an import")
    multi = "classes" in patch or "classes" in char
    if multi and "hit_dice" in patch:
        raise conflict("hit_dice is derived from classes in a multiclass record; pass classes "
                       "(per-class level and hit_die) instead")
    if new_level > old_level:
        notes.append(f"level: {old_level} -> {new_level} ({level_trigger(char, old_level, new_level, patch)})")
        if multi and "classes" not in patch:
            raise conflict("multiclass record: a level increase must carry classes "
                           "(the sheet's per-class levels) so the new Hit Die lands on the right die")
        if not multi and "hit_dice" not in patch:
            patch = dict(patch, hit_dice={"max": new_level})

    old_max, old_cur = char["hp_max"], char["hp_current"]
    if "hp_max" in patch:
        new_cur, why = core.merge_hp(old_cur, old_max, patch["hp_max"])
        char["hp_max"], char["hp_current"] = patch["hp_max"], new_cur
        notes.append(f"hp: {old_cur}/{old_max} -> {new_cur}/{patch['hp_max']} ({why})")
        clamp = core.clamp_hp(char, "hp")
        if clamp:
            notes.append(clamp)
    elif new_level > old_level:
        raise conflict("a level increase must carry the sheet's hp_max")
    if "classes" in patch:
        old_classes = char.get("classes")
        char["classes"] = copy.deepcopy(patch["classes"])
        if old_classes != char["classes"]:
            notes.append(f"classes: {json.dumps(old_classes)} -> {json.dumps(char['classes'])}")
        core.rebuild_hit_dice(char, notes)
    if "hit_dice" in patch:
        hdp = patch["hit_dice"] or {}
        merged, note = core.merge_pool(char.get("hit_dice"), hdp.get("max", char["hit_dice"]["max"]), "hit_dice")
        merged["die"] = hdp.get("die", char["hit_dice"].get("die"))
        char["hit_dice"] = merged
        notes.append(note)
    for field in ("spell_slots", "class_resources"):
        if field in patch:
            core.merge_pools(char, field, patch[field], notes)
    for lvl in patch.get("remove_spell_slots") or []:
        if str(lvl) not in (char.get("spell_slots") or {}):
            raise conflict(f"remove_spell_slots: no slot level {lvl!r}")
        del char["spell_slots"][str(lvl)]
        notes.append(f"spell_slots.{lvl}: removed (player confirmed)")
    for key in REPLACE_FROM_SHEET:
        if key in patch and char.get(key) != patch[key]:
            notes.append(f"{key}: {json.dumps(char.get(key))} -> {json.dumps(patch[key])}")
        if key in patch:
            char[key] = copy.deepcopy(patch[key])

    inv = char.setdefault("inventory", [])
    for item in patch.get("inventory_additions") or []:
        if not isinstance(item, dict) or not item.get("id") or not item.get("item"):
            raise conflict(f"inventory_additions entry {item!r} needs a stable id and an item name")
        if any(isinstance(i, dict) and i.get("id") == item["id"] for i in inv):
            notes.append(f"inventory: {item['id']!r} already present, not re-added (a stale sheet never "
                         "restores spent or lost items)")
            continue
        inv.append(copy.deepcopy(item))
        notes.append(f"inventory: added {item['item']!r} ({item['id']})")

    if "xp_current" in patch or "xp_next" in patch:
        if adv.get("mode") != "xp":
            raise conflict("xp_current / xp_next only apply in xp mode")
        for key in ("xp_current", "xp_next"):
            if key in patch:
                notes.append(f"advancement.{key}: {adv.get(key)} -> {patch[key]}")
                adv[key] = patch[key]
    for lv in range(old_level + 1, new_level + 1):
        core.mark_rung_reached(adv, lv)
        adv.setdefault("log", []).append({"level": lv, "in_game_date": ledger.get("in_game_datetime"),
                                          "session": core.current_session(ledger), "via": "import"})
    if "ladder_add" in patch:
        core.add_ladder_rungs(adv, patch["ladder_add"], new_level, notes)
    char["level"] = new_level
    if new_level > old_level:
        core.require_rungs_ahead(adv, new_level)
    return notes


def cmd_merge(args) -> int:
    ledger = core.load_ledger(args.ledger)
    in_path = Path(args.ledger)
    save_path = core.require_save_path(ledger, args.out)
    slug = ledger["campaign_slug"]
    if in_path.name == core.live_name(slug):
        live_path = in_path
    else:
        sibling = in_path.parent / core.live_name(slug)
        if sibling.exists():
            live = core.load_ledger(sibling)
            if core.session_is_open(live) and live.get("ledger_revision", -1) >= ledger.get("ledger_revision", -1):
                raise core.ToolError(core.E_USAGE, f"{sibling} holds an open session; merge into the live "
                                     "file instead, or its in-play changes would be orphaned")
        live_path = sibling if sibling.exists() else None
    if core.session_is_open(ledger) and live_path is None:
        raise core.ToolError(core.E_USAGE, "ledger has an open session but no live file; run resume first")
    notes = apply_merge(ledger, core.load_json(args.patch))
    notes += core.begin_save(ledger, core.now_iso(args.now), "import", consume_recovery=False)
    notes += core.write_save_and_live(ledger, save_path, live_path)
    print("=== CHARACTER RE-IMPORT MERGED ===")
    print("\n".join(f"  {n}" for n in notes))
    core.emit_memory_record(ledger, args.memory_out)
    return core.E_OK


def main() -> int:
    ap = argparse.ArgumentParser(description="Solo DM Engine character import")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("new")
    for flag in ("--character", "--advancement", "--slug", "--name", "--out"):
        p.add_argument(flag, required=True)
    p.add_argument("--setup"); p.add_argument("--now")
    p = sub.add_parser("merge"); p.add_argument("ledger")
    p.add_argument("--patch", required=True); p.add_argument("--out", required=True)
    p.add_argument("--memory-out"); p.add_argument("--now")
    args = ap.parse_args()
    return cmd_new(args) if args.cmd == "new" else cmd_merge(args)


if __name__ == "__main__":
    core.run(main)
