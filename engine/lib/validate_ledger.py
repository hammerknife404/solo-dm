#!/usr/bin/env python3
"""Validate a D&D Solo DM Engine ledger with no mandatory third-party package.

Single source of truth: engine/lib/validate_ledger.py. Skill folders reach it
through a symlink (repo) or a packaged copy (.skill upload) -- never edit a copy.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
REQUIRED_TOP = {
    "schema_version", "engine_version", "campaign_slug", "campaign_name",
    "ledger_revision", "save_metadata", "in_game_datetime", "current_location",
    "main_objective", "campaign_configuration", "content_boundaries",
    "narrative_preferences", "character", "npcs", "factions", "quests",
    "clocks_and_threats", "unresolved_rulings", "session_summaries",
    "sudo_overrides", "state_corrections",
}
# Optional root keys. Kept in sync with ledger-schema.json's root `properties`.
OPTIONAL_TOP = {
    "sidekick", "environment", "light_and_visibility", "house_rules",
    "known_locations", "timed_effects", "combat_state", "blind_pools",
    "pending_session", "legacy_extra", "extensions",
}
KNOWN_TOP_LEVEL_KEYS = REQUIRED_TOP | OPTIONAL_TOP

# Kept in sync with ledger-schema.json's creatureCharacter `properties`.
KNOWN_CHARACTER_KEYS = {
    "name", "backstory_notes", "sheet_source", "rules_edition", "class", "subclass", "species",
    "background", "level", "advancement", "xp_mode", "hp_current", "hp_max", "hp_bonus_per_level",
    "hp_max_reductions",
    "temp_hp", "ac", "conditions", "exhaustion", "inspiration", "concentration",
    "death_saves", "abilities", "proficiency_bonus", "saving_throws", "skills",
    "proficiencies", "expertise", "feats", "features", "passive_perception",
    "passive_investigation", "passive_insight", "initiative", "speed", "size",
    "senses", "languages", "resistances", "immunities", "vulnerabilities",
    "attacks", "spellcasting", "hit_dice", "spell_slots", "prepared_spells",
    "known_spells", "class_resources", "inventory", "currency", "encumbrance",
    "attunement", "rest_state", "classes",
}

OPEN_STATUSES = {"active", "interrupted", "recovery"}

HIT_DIE_RE = re.compile(r"^d(4|6|8|10|12)$")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def proficiency_for_level(level: int) -> int:
    """2014 proficiency bonus by total level. Universal across classes and
    sidekick classes, so it is a formula here, not a class table."""
    return 2 + (level - 1) // 4


def parse_datetime(value: Any, path: str, errors: list[str], nullable: bool = False) -> None:
    if value is None and nullable:
        return
    if not isinstance(value, str):
        errors.append(f"{path}: expected ISO-8601 string")
        return
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        errors.append(f"{path}: invalid ISO-8601 timestamp {value!r}")


def require_keys(obj: Any, keys: set[str], path: str, errors: list[str]) -> None:
    if not isinstance(obj, dict):
        errors.append(f"{path}: expected object")
        return
    for key in sorted(keys - set(obj)):
        errors.append(f"{path}.{key}: missing required field")


def check_resource(obj: Any, path: str, errors: list[str]) -> None:
    if not isinstance(obj, dict):
        errors.append(f"{path}: expected resource object")
        return
    for key in ("current", "max"):
        if not _is_num(obj.get(key)):
            errors.append(f"{path}.{key}: expected number")
    current, maximum = obj.get("current"), obj.get("max")
    if _is_num(current) and _is_num(maximum):
        if current < 0 or maximum < 0 or current > maximum:
            errors.append(f"{path}: require 0 <= current <= max")


def _check_hp_and_death(creature: dict, label: str, errors: list[str]) -> None:
    cur, mx = creature.get("hp_current"), creature.get("hp_max")
    if (not _is_num(cur) or not _is_num(mx)
            or mx <= 0 or cur < 0 or cur > mx):
        errors.append(f"$.{label}: require 0 <= hp_current <= hp_max and hp_max > 0")
    temp = creature.get("temp_hp")
    if temp is not None and (not _is_num(temp) or temp < 0):
        errors.append(f"$.{label}.temp_hp: expected >= 0")
    bonus = creature.get("hp_bonus_per_level")
    if bonus is not None and (not _is_int(bonus) or bonus < 0):
        errors.append(f"$.{label}.hp_bonus_per_level: expected integer >= 0")
    death = creature.get("death_saves")
    require_keys(death, {"successes", "failures"}, f"$.{label}.death_saves", errors)
    if isinstance(death, dict):
        for key in ("successes", "failures"):
            value = death.get(key)
            if not _is_int(value) or not 0 <= value <= 3:
                errors.append(f"$.{label}.death_saves.{key}: expected integer 0..3")
    exhaustion = creature.get("exhaustion")
    if exhaustion is not None and (not _is_num(exhaustion) or not 0 <= exhaustion <= 6):
        errors.append(f"$.{label}.exhaustion: expected 0..6 (2014 exhaustion track)")
    reductions = creature.get("hp_max_reductions")
    if reductions is not None:
        if not isinstance(reductions, list):
            errors.append(f"$.{label}.hp_max_reductions: expected array")
        else:
            for i, entry in enumerate(reductions):
                if (not isinstance(entry, dict) or not _is_int(entry.get("amount"))
                        or entry["amount"] < 1 or not isinstance(entry.get("source"), str)):
                    errors.append(f"$.{label}.hp_max_reductions[{i}]: expected "
                                  "{\"amount\": integer >= 1, \"source\": text}")
    _check_attunement(creature, label, errors)


MAX_ATTUNED = 3  # SRD 5.1: no more than three magic items at a time


def _check_attunement(creature: dict, label: str, errors: list[str]) -> None:
    inventory = creature.get("inventory")
    attuned = [str(it.get("item") or it.get("id")) for it in inventory or []
               if isinstance(it, dict) and it.get("attuned") is True] if isinstance(inventory, list) else []
    if len(attuned) > MAX_ATTUNED:
        errors.append(f"$.{label}.inventory: {len(attuned)} attuned items ({', '.join(attuned)}); "
                      f"a creature can be attuned to at most {MAX_ATTUNED} (SRD 5.1). End one first.")
    att = creature.get("attunement")
    ids = att.get("item_ids") if isinstance(att, dict) else None
    if isinstance(ids, list) and len(ids) > MAX_ATTUNED:
        errors.append(f"$.{label}.attunement.item_ids: {len(ids)} entries; at most {MAX_ATTUNED} (SRD 5.1)")


def hit_die_targets(classes: Any) -> dict[str, int] | None:
    """{die: levels} summed over character.classes, or None when the list is
    absent or malformed (the malformed case is reported by _check_classes)."""
    if not isinstance(classes, list) or not classes:
        return None
    targets: dict[str, int] = {}
    for entry in classes:
        if not isinstance(entry, dict):
            return None
        die, lvl = entry.get("hit_die"), entry.get("level")
        if (not isinstance(die, str) or not HIT_DIE_RE.fullmatch(die)
                or not isinstance(lvl, int) or isinstance(lvl, bool) or lvl < 1):
            return None
        targets[die] = targets.get(die, 0) + lvl
    return targets


def _check_classes(classes: Any, level: int | None, errors: list[str]) -> None:
    path = "$.character.classes"
    if not isinstance(classes, list) or not classes:
        errors.append(f"{path}: expected a nonempty array of {{class, level, hit_die}}")
        return
    seen: set[str] = set()
    total = 0
    for i, entry in enumerate(classes):
        where = f"{path}[{i}]"
        if not isinstance(entry, dict):
            errors.append(f"{where}: expected object")
            continue
        name = entry.get("class")
        if not isinstance(name, str) or not name.strip():
            errors.append(f"{where}.class: expected nonempty string")
        elif name.strip().casefold() in seen:
            errors.append(f"{where}.class: {name!r} listed twice; one entry per class")
        else:
            seen.add(name.strip().casefold())
        lvl = entry.get("level")
        if not isinstance(lvl, int) or isinstance(lvl, bool) or not 1 <= lvl <= 20:
            errors.append(f"{where}.level: expected integer 1..20")
        else:
            total += lvl
        die = entry.get("hit_die")
        if not isinstance(die, str) or not HIT_DIE_RE.fullmatch(die):
            errors.append(f"{where}.hit_die: expected d6, d8, d10 or d12, got {die!r}")
    if level is not None and total and total != level:
        errors.append(f"{path}: class levels sum to {total}, character.level is {level}")


def _check_hit_dice(character: dict, level: int | None, errors: list[str]) -> None:
    """Total Hit Dice == total level. Multiclass with mixed dice keeps one pool
    per die in hit_dice.pools; hit_dice.current/max are then derived totals."""
    path = "$.character.hit_dice"
    hd = character.get("hit_dice")
    check_resource(hd, path, errors)
    if not isinstance(hd, dict):
        return
    total_max = hd.get("max")
    if level is not None and _is_int(total_max) and total_max != level:
        errors.append(f"{path}.max: {total_max} does not match level {level}; "
                      "total Hit Dice always equal total level")
    classes = character.get("classes")
    targets = hit_die_targets(classes) if classes is not None else None
    pools = hd.get("pools")
    if pools is None:
        if targets and len(targets) > 1:
            errors.append(f"{path}.pools: classes use {', '.join(sorted(targets, key=_faces))}; "
                          "mixed Hit Dice need one pool per die (re-import or /levelup builds them)")
        elif targets and str(hd.get("die", "")).lower() not in targets:
            errors.append(f"{path}.die: {hd.get('die')!r} does not match the classes' "
                          f"hit_die {next(iter(targets))}")
        return
    if not isinstance(pools, dict) or not pools:
        errors.append(f"{path}.pools: expected a nonempty object {{die: {{current, max}}}}")
        return
    if "die" in hd:
        errors.append(f"{path}.die: omit when pools are present (each pool is keyed by its die)")
    sums = {"current": 0, "max": 0}
    for die, pool in pools.items():
        if not HIT_DIE_RE.fullmatch(str(die)):
            errors.append(f"{path}.pools.{die}: key must be a die (d6, d8, d10, d12)")
        check_resource(pool, f"{path}.pools.{die}", errors)
        if isinstance(pool, dict):
            for key in sums:
                if _is_num(pool.get(key)):
                    sums[key] += pool[key]
    for key, value in sums.items():
        if hd.get(key) != value:
            errors.append(f"{path}.{key}: {hd.get(key)!r} is not the sum of the pools ({value}); "
                          "the total is derived -- edit hit_dice.pools.<die>")
    if classes is None:
        errors.append(f"{path}.pools: per-die pools need character.classes "
                      "(class, level, hit_die per class) to check them against")
        return
    if targets is None:
        return
    if len(targets) == 1:
        errors.append(f"{path}.pools: every class uses {next(iter(targets))}; use the single "
                      "{current, max, die} form")
    for die in sorted(set(targets) | set(pools), key=_faces):
        want = targets.get(die, 0)
        pool = pools.get(die)
        have = pool.get("max") if isinstance(pool, dict) else 0
        if have != want:
            errors.append(f"{path}.pools.{die}.max: {have} but classes give {want} level(s) of {die}")


def _faces(die: str) -> int:
    try:
        return int(str(die)[1:])
    except ValueError:
        return 0


def validate(data: Any) -> list[str]:
    errors: list[str] = []
    require_keys(data, REQUIRED_TOP, "$", errors)
    if not isinstance(data, dict):
        return errors
    for key in sorted(set(data) - KNOWN_TOP_LEVEL_KEYS):
        errors.append(f"$.{key}: unrecognized top-level field. Use "
                      "extensions.<publisher-or-module-id> for custom data "
                      "rather than an invented root field.")

    version = data.get("schema_version")
    if version == "2.0.0":
        errors.append(
            "$.schema_version: this ledger is 2.0.0, which carried the 2024-derived "
            "'heroic_inspiration' and 'weapon_masteries' fields. Run "
            "`startsession_tool.py migrate` -- do not hand-edit the version."
        )
    elif version != "2.1.0":
        errors.append("$.schema_version: expected '2.1.0'")
    if str(data.get("engine_version")) != "5":
        errors.append("$.engine_version: expected '5'")

    slug = data.get("campaign_slug")
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        errors.append("$.campaign_slug: expected lowercase hyphenated slug")
    if not isinstance(data.get("campaign_name"), str) or not data.get("campaign_name"):
        errors.append("$.campaign_name: expected nonempty string")
    rev = data.get("ledger_revision")
    if not isinstance(rev, int) or isinstance(rev, bool) or rev < 0:
        errors.append("$.ledger_revision: expected nonnegative integer")
    for key in ("in_game_datetime", "current_location", "main_objective"):
        if key in data and not isinstance(data.get(key), str):
            errors.append(f"$.{key}: expected string")

    save = data.get("save_metadata")
    status = None
    require_keys(save, {"save_id", "save_type", "saved_at", "last_state_save", "session_status", "session_number"}, "$.save_metadata", errors)
    if isinstance(save, dict):
        status = save.get("session_status")
        if save.get("save_type") not in {"initial", "import", "checkpoint", "session_end", "recovery"}:
            errors.append("$.save_metadata.save_type: invalid value")
        if status not in {"inactive"} | OPEN_STATUSES:
            errors.append("$.save_metadata.session_status: invalid value")
        num = save.get("session_number")
        if not isinstance(num, int) or isinstance(num, bool) or num < 0:
            errors.append("$.save_metadata.session_number: expected nonnegative integer")
        parse_datetime(save.get("saved_at"), "$.save_metadata.saved_at", errors)
        parse_datetime(save.get("last_state_save"), "$.save_metadata.last_state_save", errors)
        parse_datetime(save.get("last_checkpoint"), "$.save_metadata.last_checkpoint", errors, True)
        parse_datetime(save.get("last_session_start"), "$.save_metadata.last_session_start", errors, True)
        parse_datetime(save.get("last_session_end"), "$.save_metadata.last_session_end", errors, True)
        stamp = save.get("last_state_save")
        if save.get("save_type") == "checkpoint" and save.get("last_checkpoint") != stamp:
            errors.append("$.save_metadata: checkpoint must set last_checkpoint equal to last_state_save")
        if save.get("save_type") == "session_end" and save.get("last_session_end") != stamp:
            errors.append("$.save_metadata: session_end must set last_session_end equal to last_state_save")
        # A `recovery` write is a checkpoint or a session-end wearing a different
        # save_type, so it must still satisfy one of the two shapes above.
        if save.get("save_type") == "recovery" and stamp is not None:
            if save.get("last_checkpoint") != stamp and save.get("last_session_end") != stamp:
                errors.append(
                    "$.save_metadata: recovery must set last_checkpoint or last_session_end "
                    "equal to last_state_save (it is written by /checkpoint or /endsession)"
                )
        if "pending_recovery_save" in save and not isinstance(save.get("pending_recovery_save"), bool):
            errors.append("$.save_metadata.pending_recovery_save: expected boolean")

    # Session status <-> pending_session must agree: one open-session record,
    # present exactly while a session is open.
    pending = data.get("pending_session")
    if status == "inactive" and pending is not None:
        errors.append("$.pending_session: must be null while session_status is "
                      "'inactive' (/endsession folds it into session_summaries)")
    if status in OPEN_STATUSES and not isinstance(pending, dict):
        errors.append(f"$.pending_session: required while session_status is {status!r}")

    # This engine is SRD 5.1 / 2014 only. 2024 artifacts are a migration bug, not a
    # style choice, so they fail loudly rather than sitting inert in the ledger.
    for creature_key in ("character", "sidekick"):
        creature = data.get(creature_key)
        if not isinstance(creature, dict):
            continue
        for dead in ("heroic_inspiration", "weapon_masteries"):
            if dead in creature:
                errors.append(
                    f"$.{creature_key}.{dead}: 2024-only field present. This engine is "
                    "2014 / SRD 5.1. Migrate via `startsession_tool.py migrate`."
                )
        edition = creature.get("rules_edition")
        if edition is not None and edition != "2014":
            errors.append(
                f"$.{creature_key}.rules_edition: expected '2014' or null, got {edition!r}"
            )

    # Advancement contract. `character.advancement.mode` is canonical;
    # `character.xp_mode` is a legacy mirror that must agree while present.
    valid_modes = {"milestone", "xp", "player_tracked"}
    for creature_key in ("character", "sidekick"):
        creature = data.get(creature_key)
        if not isinstance(creature, dict):
            continue
        adv = creature.get("advancement")
        legacy = creature.get("xp_mode")
        mode = adv.get("mode") if isinstance(adv, dict) else None

        if mode is not None and mode not in valid_modes:
            errors.append(f"$.{creature_key}.advancement.mode: expected one of "
                          f"{sorted(valid_modes)}, got {mode!r}")
        if legacy is not None and legacy not in valid_modes:
            errors.append(f"$.{creature_key}.xp_mode: expected one of {sorted(valid_modes)}, "
                          f"got {legacy!r}")
        if mode is not None and legacy is not None and mode != legacy:
            errors.append(
                f"$.{creature_key}: advancement.mode ({mode!r}) and the legacy "
                f"xp_mode ({legacy!r}) disagree. advancement.mode is canonical; "
                "correct or remove xp_mode."
            )
        if isinstance(adv, dict):
            hp_method = adv.get("hp_method")
            if hp_method is not None and hp_method not in {"rolled", "fixed"}:
                errors.append(f"$.{creature_key}.advancement.hp_method: expected 'rolled' or "
                              f"'fixed', got {hp_method!r}")
            if mode == "player_tracked":
                for banned in ("ladder", "xp_current", "xp_next"):
                    if adv.get(banned) not in (None, [], {}):
                        errors.append(
                            f"$.{creature_key}.advancement.{banned}: player_tracked "
                            "stores no advancement progress; keep only level-up "
                            "events in advancement.log")
            if mode == "xp":
                for key in ("xp_current", "xp_next"):
                    if not _is_int(adv.get(key)):
                        errors.append(f"$.{creature_key}.advancement.{key}: xp mode requires an integer")

    # Rest state: absent = valid, present = exactly these keys, written by /rest.
    for creature_key in ("character", "sidekick"):
        creature = data.get(creature_key)
        if not isinstance(creature, dict):
            continue
        rest_state = creature.get("rest_state")
        if rest_state is None:
            continue
        if not isinstance(rest_state, dict):
            errors.append(f"$.{creature_key}.rest_state: expected an object")
            continue
        for extra in sorted(set(rest_state) - {"last_long_rest_end", "last_short_rest_end"}):
            errors.append(f"$.{creature_key}.rest_state.{extra}: unknown key; only "
                          "last_long_rest_end and last_short_rest_end are declared")
        for key in ("last_long_rest_end", "last_short_rest_end"):
            value = rest_state.get(key)
            if value is not None and not isinstance(value, str):
                errors.append(f"$.{creature_key}.rest_state.{key}: expected an in-game "
                              "datetime string or null")

    sources = (data.get("campaign_configuration") or {}).get("approved_sources")
    if isinstance(sources, list):
        for i, src in enumerate(sources):
            if isinstance(src, str) and re.search(r"2024|5\.2|5\.5", src):
                errors.append(f"$.campaign_configuration.approved_sources[{i}]: {src!r} looks like "
                              "2024-era material. This engine is 2014 / SRD 5.1 only.")

    prefs = data.get("narrative_preferences")
    require_keys(prefs, {"detail_level", "exploration_granularity", "travel_compression", "grid_preference", "roll_mode"}, "$.narrative_preferences", errors)
    if isinstance(prefs, dict) and prefs.get("roll_mode") not in {"engine", "player"}:
        errors.append("$.narrative_preferences.roll_mode: expected engine or player")

    character = data.get("character")
    char_required = {
        "name", "class", "level", "hp_current", "hp_max", "temp_hp", "ac",
        "conditions", "exhaustion", "inspiration", "death_saves", "abilities",
        "proficiency_bonus", "saving_throws", "skills", "passive_perception",
        "initiative", "speed", "hit_dice", "spell_slots", "class_resources",
        "inventory", "currency",
    }
    require_keys(character, char_required, "$.character", errors)
    if isinstance(character, dict):
        for key in sorted(set(character) - KNOWN_CHARACTER_KEYS):
            errors.append(f"$.character.{key}: unrecognized field")
        level = character.get("level")
        if not isinstance(level, int) or isinstance(level, bool) or not 1 <= level <= 20:
            errors.append("$.character.level: expected integer 1..20")
            level = None
        pb = character.get("proficiency_bonus")
        if not isinstance(pb, int) or isinstance(pb, bool) or not 2 <= pb <= 6:
            errors.append("$.character.proficiency_bonus: expected integer 2..6, "
                          f"got {pb!r} (this field stores a raw bonus, not a modifier)")
        elif level is not None and pb != proficiency_for_level(level):
            errors.append(f"$.character.proficiency_bonus: {pb} does not match level {level} "
                          f"(expected {proficiency_for_level(level)}). A level write without "
                          "the rest of the level-up procedure produces exactly this; use /levelup.")
        _check_hp_and_death(character, "character", errors)
        abilities = character.get("abilities")
        require_keys(abilities, {"str", "dex", "con", "int", "wis", "cha"}, "$.character.abilities", errors)
        if isinstance(abilities, dict):
            for key in ("str", "dex", "con", "int", "wis", "cha"):
                value = abilities.get(key)
                if value is not None and (not _is_num(value) or not 1 <= value <= 30):
                    errors.append(f"$.character.abilities.{key}: expected a raw ability score "
                                  f"1..30, got {value} (this field stores scores, not modifiers)")
        if "classes" in character:
            _check_classes(character["classes"], level, errors)
        _check_hit_dice(character, level, errors)
        for key, resource in (character.get("spell_slots") or {}).items():
            check_resource(resource, f"$.character.spell_slots.{key}", errors)
        for key, resource in (character.get("class_resources") or {}).items():
            check_resource(resource, f"$.character.class_resources.{key}", errors)

    sidekick = data.get("sidekick")
    if sidekick is not None:
        require_keys(sidekick, {"name", "level", "hp_current", "hp_max", "temp_hp", "ac", "conditions", "exhaustion", "death_saves", "inventory"}, "$.sidekick", errors)
        if isinstance(sidekick, dict):
            _check_hp_and_death(sidekick, "sidekick", errors)
            sk_level, sk_pb = sidekick.get("level"), sidekick.get("proficiency_bonus")
            if (_is_int(sk_level) and _is_int(sk_pb)
                    and 1 <= sk_level <= 20 and sk_pb != proficiency_for_level(sk_level)):
                errors.append(f"$.sidekick.proficiency_bonus: {sk_pb} does not match level "
                              f"{sk_level} (expected {proficiency_for_level(sk_level)})")
            if isinstance(sidekick.get("hit_dice"), dict):
                check_resource(sidekick["hit_dice"], "$.sidekick.hit_dice", errors)
            for key, resource in (sidekick.get("class_resources") or {}).items():
                check_resource(resource, f"$.sidekick.class_resources.{key}", errors)
            for key, resource in (sidekick.get("spell_slots") or {}).items():
                check_resource(resource, f"$.sidekick.spell_slots.{key}", errors)

    for key in ("npcs", "factions", "quests", "clocks_and_threats", "unresolved_rulings", "session_summaries", "sudo_overrides", "state_corrections"):
        if not isinstance(data.get(key), list):
            errors.append(f"$.{key}: expected array")

    for i, override in enumerate(data.get("sudo_overrides") or []):
        path = f"$.sudo_overrides[{i}]"
        require_keys(override, {"timestamp", "session", "instruction"}, path, errors)
        if isinstance(override, dict):
            if override.get("timestamp") is not None:
                parse_datetime(override.get("timestamp"), f"{path}.timestamp", errors)
            if "session" in override and (not _is_int(override["session"]) or override["session"] < 0):
                errors.append(f"{path}.session: expected integer >= 0 (0 = outside any session)")
            if "tier" in override:
                tier_val = override.get("tier")
                if not isinstance(tier_val, int) or isinstance(tier_val, bool) or not 0 <= tier_val <= 3:
                    errors.append(f"{path}.tier: expected an override class integer 0-3")

    for i, correction in enumerate(data.get("state_corrections") or []):
        path = f"$.state_corrections[{i}]"
        require_keys(correction, {"timestamp", "session", "path", "old", "new", "reason"}, path, errors)
        if isinstance(correction, dict):
            if correction.get("timestamp") is not None:
                parse_datetime(correction.get("timestamp"), f"{path}.timestamp", errors)
            if "session" in correction and (not _is_int(correction["session"]) or correction["session"] < 0):
                errors.append(f"{path}.session: expected integer >= 0")

    for i, summary in enumerate(data.get("session_summaries") or []):
        if isinstance(summary, dict):
            require_keys(summary, {"session", "date", "summary"}, f"$.session_summaries[{i}]", errors)

    pools = data.get("blind_pools", [])
    if not isinstance(pools, list):
        errors.append("$.blind_pools: expected array")
    else:
        seen_ids: set[str] = set()
        for i, pool in enumerate(pools):
            path = f"$.blind_pools[{i}]"
            require_keys(pool, {"pool_id", "scope", "values", "next_index", "created_at"}, path, errors)
            if isinstance(pool, dict):
                pid = pool.get("pool_id")
                if pid in seen_ids:
                    errors.append(f"{path}.pool_id: duplicate {pid!r}")
                seen_ids.add(pid)
                values = pool.get("values")
                next_index = pool.get("next_index")
                if not isinstance(values, list) or any(not _is_int(v) or not 1 <= v <= 20 for v in values):
                    errors.append(f"{path}.values: expected d20 results")
                if not _is_int(next_index) or next_index < 0 or (isinstance(values, list) and next_index > len(values)):
                    errors.append(f"{path}.next_index: outside pool range")
                parse_datetime(pool.get("created_at"), f"{path}.created_at", errors)

    effects = data.get("timed_effects", [])
    if not isinstance(effects, list):
        errors.append("$.timed_effects: expected array")
    else:
        concentrating: dict[str, str] = {}
        for i, eff in enumerate(effects):
            path = f"$.timed_effects[{i}]"
            if not isinstance(eff, dict) or "who" not in eff:
                continue  # free-form / pre-link entries: expiry only
            who = eff.get("who")
            if who not in ("character", "sidekick") or not isinstance(data.get(who), dict):
                errors.append(f"{path}.who: expected 'character' or 'sidekick' present on this ledger")
                continue
            if not isinstance(eff.get("name"), str) or not eff.get("name"):
                errors.append(f"{path}.name: expected nonempty string")
            parse_datetime(eff.get("expires_at"), f"{path}.expires_at", errors, True)
            for key in ("concentration", "temp_hp_active"):
                if key in eff and not isinstance(eff[key], bool):
                    errors.append(f"{path}.{key}: expected boolean")
            if "temp_hp" in eff and (not _is_int(eff["temp_hp"]) or eff["temp_hp"] < 0):
                errors.append(f"{path}.temp_hp: expected integer >= 0")
            if eff.get("concentration") is True:
                if who in concentrating:
                    errors.append(f"{path}: {who} already concentrates on {concentrating[who]!r} "
                                  "(one concentration effect per creature)")
                concentrating[who] = eff.get("name")

    combat = data.get("combat_state")
    if isinstance(combat, dict):
        if "started_at" not in combat:
            errors.append("$.combat_state.started_at: missing; the retcon horizon uses it to protect "
                          "an in-flight encounter. Open combat with `state_tool.py ... 'combat start'`.")
        else:
            parse_datetime(combat.get("started_at"), "$.combat_state.started_at", errors)

    if pending is not None:
        require_keys(pending, {"started_at", "recap_segments"}, "$.pending_session", errors)
        if isinstance(pending, dict):
            parse_datetime(pending.get("started_at"), "$.pending_session.started_at", errors)
            parse_datetime(pending.get("last_checkpoint_at"), "$.pending_session.last_checkpoint_at", errors, True)
            if not isinstance(pending.get("recap_segments"), list):
                errors.append("$.pending_session.recap_segments: expected array")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("ledger", type=Path)
    parser.add_argument("--schema", type=Path, default=None, help="Optional JSON Schema for jsonschema validation")
    args = parser.parse_args()

    try:
        data = json.loads(args.ledger.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"INVALID: cannot parse JSON: {exc}")
        return 1

    errors = validate(data)

    if args.schema:
        try:
            import jsonschema  # type: ignore
            schema = json.loads(args.schema.read_text(encoding="utf-8"))
            for err in jsonschema.Draft202012Validator(schema).iter_errors(data):
                errors.append(f"JSON Schema: {'/'.join(map(str, err.absolute_path)) or '$'}: {err.message}")
        except ModuleNotFoundError:
            print("NOTE: jsonschema not installed; JSON Schema layer skipped, "
                  "sanity checks still applied.", file=sys.stderr)

    if errors:
        print("INVALID")
        for error in errors:
            print(f"- {error}")
        return 1

    print("VALID")
    print(f"campaign={data['campaign_slug']} revision={data['ledger_revision']} save_type={data['save_metadata']['save_type']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
