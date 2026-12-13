#!/usr/bin/env python3
"""levelup_tool.py - auditable single-level advancement (5e / 2014).

  trigger LEDGER --to N [--actor character|sidekick]
  plan    LEDGER --to N [--actor character|sidekick]
  apply   LIVE   --to N --patch P.json [--actor character|sidekick]
  diff    OLD NEW
  hp      LEDGER   read-only: derive the character's max HP and compare

The ONLY writer of character.level and sidekick.level. Mutates the live file
in place; ledger_revision is untouched (run /checkpoint right after). Carries
no class tables: derived values come from the rules source via --patch.

Triggers
  character  milestone: ladder rung N marked reached | xp: xp_current >= xp_next |
             player_tracked: declaration is the trigger. Always N == level + 1.
  sidekick   N == sidekick.level + 1 and N <= character.level (advances in step,
             never ahead of the character).

Invariants enforced on apply
  proficiency_bonus == 2 + (N-1)//4      total hit_dice.max == N
  HP gain >= 1 per level                 new pools must carry a recharge tag
  HP gain = die + CON + hp_bonus_per_level; a CON or bonus change applies to
  every level already held (delta x old level)
  xp mode: patch.xp_next > old xp_next   milestone: rungs N+1, N+2 committed
  unknown patch keys rejected            campaign-state keys rejected

Multiclass (character only)
  patch.class_taken names the class that gains this level; required once
  character.classes has 2+ entries. A class not yet held also needs
  patch.hit_die (d6|d8|d10|d12) and starts at level 1. Hit dice are then
  re-derived from classes (spent dice kept per die; mixed dice -> per-die
  pools), the HP gain uses that class's die, and patch.subclass lands on that
  class. patch.hit_dice is refused once classes exist (it is derived).

Sidekick classes are not SRD: the values come from the player's own copy of
the book (see engine/references/sidekicks.md); this tool checks the
invariants above, not the class table.

hp: fixed method -> the exact expected max; rolled -> the possible range.
Exit 0 consistent (or not derivable, explained), 12 hp_max outside it.

Exit codes: 0 ok, 4 trigger not fired, 10 usage, 12 patch conflict, 13 validation.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import ledger_core as core  # noqa: E402

PB_LEVELS = (5, 9, 13, 17)
REPLACE_KEYS = (
    "proficiency_bonus", "subclass", "ac", "initiative", "speed", "saving_throws", "skills",
    "expertise", "proficiencies", "features", "feats", "abilities", "senses", "languages",
    "attacks", "spellcasting", "known_spells", "prepared_spells", "passive_perception",
    "passive_investigation", "passive_insight", "resistances", "immunities", "vulnerabilities",
    "hp_bonus_per_level",
)
SPECIAL_KEYS = ("hp_max", "hp_gain_roll", "hit_dice", "spell_slots", "class_resources",
                "xp_next", "ladder_add", "class_taken", "hit_die")
CAMPAIGN_STATE = ("inventory", "currency", "conditions", "exhaustion", "death_saves",
                  "temp_hp", "concentration", "hp_current", "level", "rest_state")
MANDATORY = {"character": ("proficiency_bonus", "features", "saving_throws", "skills"),
             "sidekick": ("proficiency_bonus", "features")}


def conflict(msg: str) -> core.ToolError:
    return core.ToolError(core.E_TYPE, f"patch conflict: {msg}")


# ---------------------------------------------------------------------------
# trigger
# ---------------------------------------------------------------------------

def check_trigger(ledger: dict, to: int, actor: str) -> tuple[bool, str]:
    char = ledger.get("character") or {}
    if actor == "sidekick":
        sk = ledger.get("sidekick")
        if not isinstance(sk, dict):
            return False, "no sidekick on this ledger"
        if to != sk.get("level", 0) + 1:
            return False, f"sidekick is level {sk.get('level')}; level one at a time (--to {sk.get('level', 0) + 1})"
        if to > char.get("level", 0):
            return False, (f"sidekick level {to} would exceed the character's level {char.get('level')}; "
                           "a sidekick advances in step, never ahead")
        return True, f"sidekick {sk.get('level')} -> {to}; character is level {char.get('level')}"

    adv = char.get("advancement") or {}
    mode = adv.get("mode") or char.get("xp_mode")
    if adv.get("mode") and char.get("xp_mode") and adv["mode"] != char["xp_mode"]:
        return False, "advancement.mode and legacy xp_mode disagree; fix xp_mode first"
    if not mode:
        return False, ("no advancement.mode committed ('milestone' | 'xp' | 'player_tracked'); "
                       "it is never defaulted")
    current = char.get("level")
    if to != (current or 0) + 1:
        return False, (f"character is level {current}; level one at a time (--to {(current or 0) + 1}). "
                       "Multi-level awards run apply once per level, in order.")
    if to > 20:
        return False, "level 20 is the cap"
    if mode == "player_tracked":
        return True, "player_tracked: the player's declaration is the trigger"
    if mode == "xp":
        cur, nxt = adv.get("xp_current"), adv.get("xp_next")
        if not isinstance(cur, int) or not isinstance(nxt, int):
            return False, "xp mode: xp_current / xp_next missing or non-integer"
        return (cur >= nxt, f"xp mode: {cur}/{nxt} XP; " + ("threshold crossed" if cur >= nxt else "not reached"))
    for rung in adv.get("ladder") or []:
        if isinstance(rung, dict) and rung.get("level") == to:
            if rung.get("reached"):
                return True, f"milestone: rung {to} ({rung.get('trigger')!r}) is marked reached"
            return False, (f"milestone: rung {to} ({rung.get('trigger')!r}) is not marked reached. "
                           f"When the fiction meets it: `state_tool.py LIVE 'milestone {to}'`.")
    return False, (f"milestone: no committed rung for level {to}. Deciding now is a retroactive "
                   "ruling; commit the ladder first")


# ---------------------------------------------------------------------------
# HP
# ---------------------------------------------------------------------------

def hp_gain(method: str | None, die: str, creature: dict, patch: dict) -> tuple[int, str]:
    faces = core.die_faces(die)
    if faces is None:
        raise conflict(f"unrecognized hit die {die!r}")
    per, text = core.hp_per_level(creature), core.per_level_text(creature)
    if method == "fixed":
        base = faces // 2 + 1
        gain, how = base + per, f"fixed {base} {text}"
    elif method == "rolled":
        roll = patch.get("hp_gain_roll")
        if not isinstance(roll, int) or isinstance(roll, bool) or not 1 <= roll <= faces:
            raise conflict(f"hp_method is 'rolled': pass the executed roll_dice.py result (1-{faces}) "
                           "as patch.hp_gain_roll; final, no reroll")
        gain, how = roll + per, f"rolled {die}={roll} {text}"
    else:
        raise conflict("character.advancement.hp_method must be committed as 'fixed' or 'rolled'")
    if gain < 1:
        return 1, how + f" = {gain}, raised to the 1 HP minimum"
    return gain, how


# ---------------------------------------------------------------------------
# apply
# ---------------------------------------------------------------------------

def check_patch(patch: dict, actor: str, to: int, creature: dict) -> None:
    if not isinstance(patch, dict):
        raise conflict("patch must be a JSON object")
    bad = [k for k in patch if k in CAMPAIGN_STATE]
    if bad:
        raise conflict(f"{bad}: a level-up never writes campaign state or the level integer "
                       "(the tool sets level itself); use state_tool or /sudo")
    unknown = [k for k in patch if k not in REPLACE_KEYS and k not in SPECIAL_KEYS]
    if unknown:
        raise conflict(f"unknown key(s) {unknown}; allowed: {sorted(REPLACE_KEYS + SPECIAL_KEYS)}")
    missing = [k for k in MANDATORY[actor] if k not in patch]
    if actor == "sidekick" and to in PB_LEVELS and "attacks" not in patch:
        missing.append("attacks (proficiency bonus rises: restate every attack bonus and DC)")
    if missing:
        raise conflict(f"missing {missing}. Restate a value explicitly if this level leaves it unchanged")
    pb = core.proficiency_for_level(to)
    if patch["proficiency_bonus"] != pb:
        raise conflict(f"proficiency_bonus {patch['proficiency_bonus']} is wrong for level {to} (expected {pb})")
    hd = patch.get("hit_dice")
    if hd is not None and (not isinstance(hd, dict) or hd.get("max", to) != to):
        raise conflict(f"hit_dice.max must be {to} (total Hit Dice == total level)")
    if actor == "sidekick" and ("class_taken" in patch or "hit_die" in patch):
        raise conflict("class_taken / hit_die are for a multiclassing character; sidekicks keep one class")
    if hd is not None and ("classes" in creature or "class_taken" in patch):
        raise conflict("hit_dice is derived from character.classes in a multiclass record; "
                       "pass class_taken (+ hit_die for a new class) instead")
    if actor == "sidekick" and "con" not in (patch.get("abilities") or creature.get("abilities") or {}):
        raise conflict("sidekick has no abilities.con; add its ability scores (patch.abilities) so the "
                       "HP gain is computed, not guessed")


def take_class_level(creature: dict, patch: dict, to: int, notes: list[str]) -> dict | None:
    """Advance one entry of character.classes. Returns that entry, or None on
    the plain single-class path (no classes list, no multiclass)."""
    taken = patch.get("class_taken")
    classes = creature.get("classes")
    if taken is not None and (not isinstance(taken, str) or not taken.strip()):
        raise conflict("class_taken must be a class name")
    if "hit_die" in patch and taken is None:
        raise conflict("hit_die goes with class_taken (the new class's die)")
    if classes is None:
        if taken is None or taken.strip().casefold() == str(creature.get("class", "")).strip().casefold():
            return None
        classes = core.classes_from_single(creature)
        notes.append(f"classes: seeded from single class {classes[0]['class']} {classes[0]['level']}")
    if not isinstance(classes, list) or not all(isinstance(c, dict) for c in classes):
        raise conflict("character.classes is malformed; fix it with /sudo or re-import")
    held = sum(c.get("level", 0) for c in classes)
    if held != to - 1:
        raise conflict(f"classes sum to {held} but character.level is {to - 1}; fix classes first")
    if taken is None:
        if len(classes) > 1:
            raise conflict("multiclassed: pass class_taken (one of "
                           + ", ".join(c.get("class", "?") for c in classes) + ")")
        taken = classes[0].get("class", "")
    match = [c for c in classes if str(c.get("class", "")).strip().casefold() == taken.strip().casefold()]
    die = patch.get("hit_die")
    if match:
        entry = match[0]
        if die is not None and str(die).lower() != entry.get("hit_die"):
            raise conflict(f"hit_die {die!r}: {entry['class']} already uses {entry.get('hit_die')}")
        entry["level"] = entry.get("level", 0) + 1
        notes.append(f"classes: {entry['class']} {entry['level'] - 1} -> {entry['level']}")
    else:
        if not isinstance(die, str) or core.die_faces(die) is None:
            raise conflict(f"{taken} is a new class: pass hit_die (d6, d8, d10 or d12)")
        entry = {"class": taken.strip(), "level": 1, "hit_die": die.lower()}
        classes.append(entry)
        notes.append(f"classes: + {entry['class']} 1 ({entry['hit_die']}); multiclass "
                     "prerequisites are the DM's check (2014: 13+ in each class's primary ability)")
    if "subclass" in patch:
        entry["subclass"] = patch["subclass"]
    creature["classes"] = classes
    return entry


def apply_levelup(ledger: dict, to: int, patch: dict, actor: str) -> list[str]:
    creature = ledger[actor]
    check_patch(patch, actor, to, creature)
    patch = dict(patch)
    taken: dict | None = None
    class_notes: list[str] = []
    if actor == "character":
        taken = take_class_level(creature, patch, to, class_notes)
        if taken is not None and "subclass" in patch:
            if taken is not creature["classes"][0]:
                patch.pop("subclass")  # a secondary class's subclass lives on its classes entry
    char_adv = (ledger["character"].get("advancement") or {})
    adv = creature.setdefault("advancement", {}) if actor == "character" else creature.get("advancement")
    notes: list[str] = []
    old_level = creature.get("level")

    notes += class_notes
    hp_bonus = patch.get("hp_bonus_per_level", 0)
    if not isinstance(hp_bonus, int) or isinstance(hp_bonus, bool) or hp_bonus < 0:
        raise conflict("hp_bonus_per_level must be an integer >= 0 (Dwarven Toughness 1, Tough 2)")
    old_per = core.hp_per_level(creature)
    for key in REPLACE_KEYS:
        if key in patch and creature.get(key) != patch[key]:
            notes.append(f"{key}: {json.dumps(creature.get(key))} -> {json.dumps(patch[key])}")
        if key in patch:
            creature[key] = copy.deepcopy(patch[key])
    new_per = core.hp_per_level(creature)

    # HP: damage taken carries across the new maximum; 0 stays 0.
    orig_cur = creature["hp_current"]
    old_max, cur = creature["hp_max"], orig_cur
    if "hp_max" in patch:
        new_max = patch["hp_max"]
        notes.append(f"hp_max: {old_max} -> {new_max} (supplied by sheet)")
    else:
        if new_per != old_per and isinstance(old_level, int):
            retro = old_max + (new_per - old_per) * old_level
            cur, _ = core.merge_hp(cur, old_max, retro)
            notes.append(f"hp_max: retroactive per-level HP {old_per:+d} -> {new_per:+d} (CON, "
                         f"hp_bonus_per_level) x {old_level} levels: {old_max} -> {retro}")
            old_max = retro
        die = (taken or {}).get("hit_die") or (patch.get("hit_dice") or {}).get("die") \
            or (creature.get("hit_dice") or {}).get("die")
        gain, how = hp_gain(char_adv.get("hp_method"), die, creature, patch)
        new_max = old_max + gain
        notes.append(f"hp_max: {old_max} -> {new_max} (+{gain}; {how})")
    new_cur, why = core.merge_hp(cur, old_max, new_max)
    creature["hp_max"], creature["hp_current"] = new_max, new_cur
    notes.append(f"hp_current: {orig_cur} -> {new_cur} ({why})")
    clamp = core.clamp_hp(creature, "hp_current")
    if clamp:
        notes.append(clamp)

    if taken is not None:
        core.rebuild_hit_dice(creature, notes)
    elif isinstance(creature.get("hit_dice"), dict) or "hit_dice" in patch:
        merged, note = core.merge_pool(creature.get("hit_dice"), to, "hit_dice")
        merged["die"] = (patch.get("hit_dice") or {}).get("die") or (creature.get("hit_dice") or {}).get("die")
        creature["hit_dice"] = merged
        notes.append(note)
    for field in ("spell_slots", "class_resources"):
        if field in patch:
            core.merge_pools(creature, field, patch[field], notes)

    creature["level"] = to
    notes.append(f"level: {old_level} -> {to}")
    if adv is None:
        adv = creature["advancement"] = {}
    adv.setdefault("log", []).append({"level": to, "in_game_date": ledger.get("in_game_datetime"),
                                      "session": core.current_session(ledger)})
    if actor == "character":
        _advance_contract(adv, to, patch, notes)
    elif "xp_next" in patch or "ladder_add" in patch:
        raise conflict("xp_next / ladder_add apply to the character's advancement, not the sidekick")
    return notes


def _advance_contract(adv: dict, to: int, patch: dict, notes: list[str]) -> None:
    mode = adv.get("mode")
    if core.mark_rung_reached(adv, to):
        notes.append(f"advancement.ladder[{to}].reached -> true")
    if mode == "xp" and to < 20:
        nxt = patch.get("xp_next")
        if not isinstance(nxt, int) or isinstance(nxt, bool) or nxt <= adv.get("xp_next", 0):
            raise conflict(f"xp mode: pass patch.xp_next (the XP threshold for level {to + 1}), greater "
                           f"than the old {adv.get('xp_next')}; otherwise the trigger keeps firing")
        notes.append(f"advancement.xp_next: {adv['xp_next']} -> {nxt}")
        adv["xp_next"] = nxt
    elif "xp_next" in patch:
        raise conflict("xp_next only applies in xp mode")
    if "ladder_add" in patch:
        core.add_ladder_rungs(adv, patch["ladder_add"], to, notes)
    core.require_rungs_ahead(adv, to)


def build_diff(old: dict, new: dict, actor: str) -> list[str]:
    a, b = old.get(actor) or {}, new.get(actor) or {}
    return [f"  {k:<24} {json.dumps(a.get(k))}  ->  {json.dumps(b.get(k))}"
            for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]


def cmd_hp(ledger: dict) -> int:
    """Read-only: does character.hp_max match its Hit Dice, CON and bonus?"""
    char = ledger.get("character") or {}
    method = ((char.get("advancement") or {}).get("hp_method"))
    if method not in ("fixed", "rolled"):
        print("hp_method is not committed ('fixed' | 'rolled'); nothing to derive against")
        return core.E_OK
    d = core.derive_hp(char, method)
    have = char.get("hp_max")
    print(f"character: {char.get('name')} level {char.get('level')}, hp_method {method}, "
          f"hp_bonus_per_level {char.get('hp_bonus_per_level', 0)}")
    print("\n".join(f"  {line}" for line in d["lines"]))
    if method == "fixed":
        want, ok = d["exact"], have == d["exact"]
        print(f"expected hp_max: {want}   ledger: {have}   -> " + ("OK" if ok else f"OFF BY {have - want:+d}"))
    else:
        ok = d["low"] <= have <= d["high"]
        print(f"possible hp_max (rolled): {d['low']}..{d['high']}   ledger: {have}   -> "
              + ("OK (rolls are not stored; only the range is checkable)" if ok else "OUTSIDE THE RANGE"))
    if not ok:
        print("Likely causes: a CON change applied by hand; a per-level bonus not recorded "
              "(Dwarven Toughness, Tough, Draconic Resilience -> hp_bonus_per_level); a temporary "
              "max-HP effect (Aid, Heroes' Feast) or a max-HP reduction in play.\n"
              "Fix a recording error with `/sudo correct character.hp_max --value N --reason ...`, "
              "or a missing bonus with `/sudo set character.hp_bonus_per_level --value N --create "
              "--hp keep|recompute`.")
        return core.E_TYPE
    return core.E_OK


def main() -> int:
    ap = argparse.ArgumentParser(description="Solo DM Engine level-up")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("trigger", "plan", "apply"):
        p = sub.add_parser(name)
        p.add_argument("ledger")
        p.add_argument("--to", type=int, required=True)
        p.add_argument("--actor", choices=["character", "sidekick"], default="character")
        if name == "apply":
            p.add_argument("--patch", required=True)
    p = sub.add_parser("diff"); p.add_argument("old"); p.add_argument("new")
    p.add_argument("--actor", choices=["character", "sidekick"], default="character")
    p = sub.add_parser("hp"); p.add_argument("ledger")
    args = ap.parse_args()

    if args.cmd == "hp":
        return cmd_hp(core.load_ledger(args.ledger))

    if args.cmd == "diff":
        rows = build_diff(core.load_ledger(args.old), core.load_ledger(args.new), args.actor)
        print("=== BUILD DIFF ===\n" + ("\n".join(rows) or "  (no changes)"))
        return core.E_OK

    ledger = core.load_ledger(args.ledger)
    fired, why = check_trigger(ledger, args.to, args.actor)
    if args.cmd == "trigger":
        print(f"trigger: {'FIRED' if fired else 'NOT FIRED'}\nreason:  {why}")
        return core.E_OK if fired else core.E_TRIGGER

    if args.cmd == "plan":
        creature = ledger.get(args.actor) or {}
        adv = (ledger.get("character") or {}).get("advancement") or {}
        print(f"{args.actor}: level {creature.get('level')} -> {args.to}")
        print(f"trigger: {'FIRED' if fired else 'NOT FIRED'} -- {why}")
        print(f"hp_method: {adv.get('hp_method')}  (campaign-level, committed at setup)")
        print(f"proficiency_bonus at {args.to}: {core.proficiency_for_level(args.to)}"
              + ("  ** rises this level **" if args.to in PB_LEVELS else ""))
        if args.actor == "sidekick":
            print(f"\nsidekick class: {creature.get('class')}. Ask the player (their authority) whatever "
                  "that class table offers at this level: ASI, expertise, skills, spells.")
        else:
            print("\nAsk the player (their authority; never pick for them): subclass if due; ASI/feat at "
                  "4/8/12/16/19 (+Fighter 6/14, Rogue 10); fighting style; expertise; spells.")
        source = ("the sidekick class table (Tasha's: rules-local/sidekicks.md, or sidekicks.md in "
                  "Project knowledge; never from memory -- if absent, stop and say so)"
                  if args.actor == "sidekick" else "the SRD class table")
        print(f"Recompute from {source} and put in the patch: " + ", ".join(MANDATORY[args.actor])
              + ", spell_slots, class_resources (new pools need a recharge tag)"
              + (", attacks" if args.actor == "sidekick" else ""))
        if adv.get("mode") == "xp" and args.actor == "character":
            print(f"xp mode: patch.xp_next = XP threshold for level {args.to + 1} (required)")
        if adv.get("mode") == "milestone" and args.actor == "character" and args.to < 20:
            print(f"milestone: rungs {args.to + 1}..{min(args.to + 2, 20)} must be committed after this level "
                  "(patch.ladder_add for any missing)")
        if args.actor == "character" and adv.get("hp_method") in ("fixed", "rolled"):
            try:
                d = core.derive_hp(creature, adv["hp_method"])
                have = creature.get("hp_max")
                ok = have == d["exact"] if "exact" in d else d["low"] <= have <= d["high"]
                print(f"hp check: hp_max {have} " + ("consistent with Hit Dice, CON and "
                      f"hp_bonus_per_level ({creature.get('hp_bonus_per_level', 0)})" if ok else
                      "does NOT match its derivation; run `levelup_tool.py hp LEDGER` and settle it first"))
            except core.ToolError as exc:
                print(f"hp check: not derivable ({exc})")
        if args.actor == "character":
            classes = creature.get("classes")
            if classes:
                print("classes: " + ", ".join(f"{c.get('class')} {c.get('level')} ({c.get('hit_die')})"
                                               for c in classes))
            if classes and len(classes) > 1:
                print("Which class takes this level? patch.class_taken (required: multiclassed); a class "
                      "not yet held also needs patch.hit_die. Feature levels (ASI, subclass, Extra "
                      "Attack) follow CLASS level, not total level.")
            else:
                print("Same class: nothing extra. Multiclassing into a new class: patch.class_taken + "
                      "patch.hit_die (prerequisites: 13+ in the primary abilities of old and new class).")
        if adv.get("hp_method") == "rolled":
            die = (creature.get("hit_dice") or {}).get("die") or "<the taken class's hit die>"
            print(f"rolled HP: run roll_dice.py \"1{die}\" first; pass it as patch.hp_gain_roll (final)")
        return core.E_OK if fired else core.E_TRIGGER

    live = core.require_live_path(ledger, args.ledger)
    core.require_open_session(ledger, "/levelup apply")
    if not fired:
        raise core.ToolError(core.E_TRIGGER, f"refusing: {why}")
    before = copy.deepcopy(ledger)
    patch = core.load_json(args.patch)
    notes = apply_levelup(ledger, args.to, patch, args.actor)
    core.write_or_raise(ledger, live)
    print(f"=== LEVEL-UP MERGE ({args.actor}) ===")
    print("\n".join(f"  {n}" for n in notes))
    print("\n=== BUILD DIFF ===\n" + "\n".join(build_diff(before, ledger, args.actor)))
    print("\nLive file updated; ledger_revision unchanged -- run /checkpoint now.")
    if args.actor == "character" and ledger.get("sidekick") and ledger["sidekick"].get("level", 0) < args.to:
        print(f"Sidekick is level {ledger['sidekick'].get('level')}: if it advances in step, run "
              f"`levelup_tool.py apply LIVE --actor sidekick --to {ledger['sidekick'].get('level', 0) + 1} ...`")
    return core.E_OK


if __name__ == "__main__":
    core.run(main)
