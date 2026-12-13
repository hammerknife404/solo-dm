#!/usr/bin/env python3
"""rest_tool.py - short/long rest resolution (5e / 2014).

  plan   LEDGER --type short|long [--end-time ISO] [--dm-confirms-24h] [--no-sidekick]
  apply  LIVE   --type short|long --end-time ISO [--patch P.json]
                [--dm-confirms-24h] [--no-sidekick]

apply mutates the live file in place (no revision bump). Carries no class
tables: what recharges is read from each pool's `recharge` tag.

Recharge on a SHORT rest: pools tagged short.
Recharge on a LONG rest:  pools tagged short or long; spell slots with no tag
                          count as long. Any other tag ('dawn', 'special', ...)
                          or an untagged class resource is NOT recharged and is
                          listed so the DM handles it explicitly.

Patch keys (all optional; anything else is rejected):
  hit_dice_spent [{die, roll}]   short only; rolls already executed via roll_dice.py.
                                 `die` is required when hit_dice has per-die pools
  hit_dice_regain {die: n}       long only; needed only when a mixed-die multiclass
                                 has more spent dice than it regains across 2+ dice
                                 (the player picks which; must sum to the regain)
  slot_recovery {level: n}       short only (Arcane Recovery etc.; cap is a DM lookup)
  food_and_water bool            long only (exhaustion -1)
  maintain_concentration bool
  prepared_spells [..]           long only, character only
  sidekick {same keys minus prepared_spells}

Exit codes: 0 ok, 4 not eligible, 10 usage, 12 patch conflict, 13 validation.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import ledger_core as core  # noqa: E402

ACTOR_KEYS = {"hit_dice_spent", "hit_dice_regain", "slot_recovery", "food_and_water",
              "maintain_concentration"}
CHAR_KEYS = ACTOR_KEYS | {"prepared_spells", "sidekick"}
SHORT_ONLY = {"hit_dice_spent", "slot_recovery"}
LONG_ONLY = {"food_and_water", "prepared_spells", "hit_dice_regain"}
RAW_MIN_HOURS = {"short": 1.0, "long": 8.0}


def conflict(msg: str) -> core.ToolError:
    return core.ToolError(core.E_TYPE, f"patch conflict: {msg}")


# ---------------------------------------------------------------------------
# eligibility
# ---------------------------------------------------------------------------

def actor_eligibility(actor: dict, label: str, rtype: str, end_time: str | None,
                      confirms_24h: bool) -> tuple[bool, str]:
    hp = actor.get("hp_current")
    if isinstance(hp, (int, float)) and hp <= 0:
        return False, (f"{label}.hp_current is 0: unconscious (stable or not) -- no rest "
                       "benefit and no voluntary Hit Dice")
    if rtype == "short":
        return True, f"{label}: eligible"
    last = (actor.get("rest_state") or {}).get("last_long_rest_end")
    if last is None:
        return True, f"{label}: no prior long rest on record; 24h gate n/a"
    last_dt, end_dt = core.parse_ts(last), core.parse_ts(end_time)
    if last_dt is None or end_dt is None:
        if confirms_24h:
            return True, f"{label}: 24h gate unverifiable; DM confirmed with --dm-confirms-24h"
        return False, (f"{label}: cannot verify the 24h gate (last_long_rest_end={last!r}, "
                       f"--end-time={end_time!r}); confirm in fiction and re-run with --dm-confirms-24h")
    hours = (end_dt - last_dt).total_seconds() / 3600
    if hours < 24:
        return False, (f"{label}: only {hours:.1f}h since the last long rest ended ({last}); "
                       "one long-rest benefit per 24h")
    return True, f"{label}: {hours:.1f}h since last long rest; 24h gate satisfied"


def eligibility(ledger: dict, rtype: str, end_time: str | None, confirms_24h: bool,
                no_sidekick: bool) -> tuple[list[str], bool]:
    """Returns (report lines, sidekick_rests). Raises E_TRIGGER if the
    character cannot rest."""
    if ledger.get("combat_state") is not None:
        raise core.ToolError(core.E_TRIGGER, "NOT ELIGIBLE: combat_state is active -- end or flee "
                             "combat first (`state_tool.py LIVE 'combat end'`)")
    ok, why = actor_eligibility(ledger["character"], "character", rtype, end_time, confirms_24h)
    if not ok:
        raise core.ToolError(core.E_TRIGGER, f"NOT ELIGIBLE: {why}")
    lines = [why]
    sk = ledger.get("sidekick")
    sidekick_rests = False
    if sk and not no_sidekick:
        sk_ok, sk_why = actor_eligibility(sk, "sidekick", rtype, end_time, confirms_24h)
        lines.append(sk_why if sk_ok else f"{sk_why} -- sidekick gains NO benefit this rest")
        sidekick_rests = sk_ok
    elif sk:
        lines.append("sidekick: excluded (--no-sidekick)")
    return lines, sidekick_rests


def clock_check(ledger: dict, rtype: str, end_time: str | None) -> tuple[list[str], bool]:
    """(notes, advance_clock). Refuses an end time before the current clock."""
    cur, end = core.parse_ts(ledger.get("in_game_datetime")), core.parse_ts(end_time)
    if end is None:
        return [], False
    if cur is None:
        return [f"in_game_datetime {ledger.get('in_game_datetime')!r} is not ISO-8601; it was NOT "
                "advanced -- set it with `state_tool.py LIVE 'time set <ISO>'` (switching the "
                "campaign clock to ISO makes every 24h gate machine-checked)"], False
    if end < cur:
        raise core.ToolError(core.E_USAGE, f"--end-time {end_time} is before the current in-game "
                             f"time {ledger['in_game_datetime']}")
    hours = (end - cur).total_seconds() / 3600
    notes = [f"in_game_datetime: {ledger['in_game_datetime']} -> {end_time} (+{hours:.1f}h)"]
    if hours < RAW_MIN_HOURS[rtype]:
        notes.append(f"WARNING: {hours:.1f}h is shorter than the RAW {rtype} rest "
                     f"({RAW_MIN_HOURS[rtype]:.0f}h); only correct under a house-rule variant")
    return notes, True


# ---------------------------------------------------------------------------
# recharge + per-actor application
# ---------------------------------------------------------------------------

def recharges(pool: dict, field: str, rtype: str) -> tuple[bool, str]:
    raw = pool.get("recharge")
    tag = core.normalize_recharge(raw)
    if tag is None and raw is None and field == "spell_slots":
        tag = "long"
    if tag == "short":
        return True, "short"
    if tag == "long":
        return rtype == "long", "long"
    return False, repr(raw)


def plan_recharge(actor: dict, label: str, rtype: str) -> tuple[list[str], list[str]]:
    will, skipped = [], []
    for field in ("spell_slots", "class_resources"):
        for key, pool in (actor.get(field) or {}).items():
            yes, tag = recharges(pool, field, rtype)
            if yes and pool.get("current") != pool.get("max"):
                will.append(f"{label}.{field}[{key}] {pool.get('current')}->{pool.get('max')} (tag {tag})")
            elif not yes and tag not in ("short", "long"):
                skipped.append(f"{label}.{field}[{key}] tag {tag}: not rest-driven, NOT recharged"
                               + (" (untagged: set a recharge tag with /sudo)" if tag == "None" else ""))
    return will, skipped


def apply_recharge(actor: dict, label: str, rtype: str, diffs: list[str]) -> None:
    for field in ("spell_slots", "class_resources"):
        for key, pool in (actor.get(field) or {}).items():
            yes, tag = recharges(pool, field, rtype)
            if yes and pool.get("current") != pool.get("max"):
                diffs.append(f"{label}.{field}[{key}] {pool.get('current')}->{pool.get('max')} (tag {tag})")
                pool["current"] = pool.get("max")


def apply_hit_dice(actor: dict, entries: list, label: str, diffs: list[str]) -> None:
    if not isinstance(entries, list):
        raise conflict(f"{label}.hit_dice_spent must be a list")
    if not entries:
        return
    hd = actor.get("hit_dice")
    if not isinstance(hd, dict):
        raise conflict(f"{label} has no hit_dice to spend")
    pools = core.hd_pools(hd)
    single = str(hd.get("die", "")).strip().lower()
    con_mod = core.ability_mod((actor.get("abilities") or {}).get("con", 10))
    if "con" not in (actor.get("abilities") or {}):
        diffs.append(f"{label}: no abilities.con on record; Constitution modifier taken as +0")
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("roll"), int) or isinstance(entry.get("roll"), bool):
            raise conflict(f"{label}.hit_dice_spent entry {entry!r}: needs an integer 'roll'")
        die = str(entry.get("die", "" if pools else single)).strip().lower()
        if pools is not None:
            if not die:
                raise conflict(f"{label}: mixed Hit Dice ({', '.join(pools)}); each "
                               "hit_dice_spent entry needs its 'die'")
            if die not in pools:
                raise conflict(f"{label}: no {die} Hit Dice (have {', '.join(pools)})")
            pool = pools[die]
        else:
            if die != single:
                raise conflict(f"{label}: die {entry.get('die')!r} does not match hit_dice.die {single!r}")
            pool = hd
        faces = core.die_faces(die)
        if faces is None:
            raise conflict(f"{label}: hit die {die!r} is not a recognized die")
        if not 1 <= entry["roll"] <= faces:
            raise conflict(f"{label}: roll {entry['roll']} is not a legal {die} result")
        if pool.get("current", 0) < 1:
            raise conflict(f"{label}: no {die} Hit Dice remaining")
        gain = max(0, entry["roll"] + con_mod)
        old = actor["hp_current"]
        actor["hp_current"] = min(core.effective_hp_max(actor), old + gain)
        pool["current"] -= 1
        core.sync_hit_dice(actor)
        diffs.append(f"{label}: Hit Die {die} {entry['roll']}{con_mod:+d} = {gain}; hp {old}->"
                     f"{actor['hp_current']}; {die} {pool['current'] + 1}->{pool['current']}")


def regain_hit_dice(actor: dict, choice, label: str, diffs: list[str]) -> None:
    """Long rest: regain spent Hit Dice up to half the total (minimum 1)."""
    hd = actor.get("hit_dice")
    if not isinstance(hd, dict) or not isinstance(hd.get("max"), (int, float)) or hd["max"] <= 0:
        if choice:
            raise conflict(f"{label}.hit_dice_regain: no hit_dice on record")
        return
    regain = max(1, int(hd["max"]) // 2)
    pools = core.hd_pools(hd)
    if pools is None:
        if choice:
            raise conflict(f"{label}.hit_dice_regain: only for per-die pools (single die here)")
        new = min(hd["max"], hd.get("current", 0) + regain)
        if new != hd.get("current"):
            diffs.append(f"{label}: hit_dice {hd.get('current')}->{new} (regain up to {regain})")
            hd["current"] = new
        return
    missing = {d: p["max"] - p["current"] for d, p in pools.items() if p["max"] > p["current"]}
    total_missing = sum(missing.values())
    if total_missing <= regain or len(missing) == 1:
        plan = dict(missing) if total_missing <= regain else {next(iter(missing)): regain}
        if choice:
            diffs.append(f"{label}: hit_dice_regain ignored -- no choice to make")
    else:
        if not choice:
            want = ", ".join(f"{d} {n} spent" for d, n in missing.items())
            raise conflict(f"{label}: regains {regain} of {total_missing} spent Hit Dice ({want}); "
                           f"the player chooses -- pass hit_dice_regain {{die: n}} summing to {regain}")
        if not isinstance(choice, dict):
            raise conflict(f"{label}.hit_dice_regain must be an object {{die: n}}")
        plan = {}
        for die, n in choice.items():
            die = str(die).strip().lower()
            if not isinstance(n, int) or isinstance(n, bool) or n < 0:
                raise conflict(f"{label}.hit_dice_regain.{die}: expected a nonnegative integer")
            if n > missing.get(die, 0):
                raise conflict(f"{label}.hit_dice_regain.{die}: {n} exceeds the {missing.get(die, 0)} spent")
            if n:
                plan[die] = n
        if sum(plan.values()) != regain:
            raise conflict(f"{label}.hit_dice_regain sums to {sum(plan.values())}; must be {regain}")
    for die, n in plan.items():
        pool = pools[die]
        diffs.append(f"{label}: {die} {pool['current']}->{pool['current'] + n}")
        pool["current"] += n
    core.sync_hit_dice(actor)
    if plan:
        diffs.append(f"{label}: hit_dice {hd['current']}/{hd['max']} (regain up to {regain})")


def apply_slot_recovery(actor: dict, spec: dict, label: str, diffs: list[str]) -> None:
    if not isinstance(spec, dict):
        raise conflict(f"{label}.slot_recovery must be an object {{level: amount}}")
    slots = actor.get("spell_slots") or {}
    for level, amount in spec.items():
        if not isinstance(amount, int) or isinstance(amount, bool) or amount < 1:
            raise conflict(f"{label}.slot_recovery[{level}]: amount must be a positive integer")
        slot = slots.get(str(level))
        if slot is None:
            raise conflict(f"{label}.slot_recovery: unknown spell slot level {level!r}")
        old = slot.get("current", 0)
        slot["current"] = min(slot.get("max", old), old + amount)
        clamp = " (clamped at max)" if old + amount > slot["current"] else ""
        diffs.append(f"{label}.spell_slots[{level}] {old}->{slot['current']} (slot_recovery{clamp}; "
                     "the feature's own cap is a DM lookup)")


def apply_long(actor: dict, patch: dict, label: str, diffs: list[str]) -> None:
    # Exhaustion and HP-maximum reductions first: HP is restored to the maximum
    # the creature wakes up with (exhaustion 5 -> 4 still halves it).
    exhaustion = actor.get("exhaustion", 0)
    if exhaustion and patch.get("food_and_water"):
        actor["exhaustion"] = exhaustion - 1
        diffs.append(f"{label}: exhaustion {exhaustion}->{exhaustion - 1} (food and water)")
    elif exhaustion:
        diffs.append(f"{label}: exhaustion stays {exhaustion} (no food_and_water)")
    if actor.get("hp_max_reductions"):
        diffs.append(f"{label}: HP-maximum reduction of {core.hp_max_reduction(actor)} ends")
        actor["hp_max_reductions"] = []
    old, eff = actor["hp_current"], core.effective_hp_max(actor)
    if old != eff:
        actor["hp_current"] = eff
        diffs.append(f"{label}: hp {old}->{core.hp_max_text(actor)}")
    regain_hit_dice(actor, patch.get("hit_dice_regain"), label, diffs)
    if actor.get("temp_hp"):
        diffs.append(f"{label}: temp_hp {actor['temp_hp']}->0")
        actor["temp_hp"] = 0
    ds = actor.get("death_saves") or {}
    if ds.get("successes") or ds.get("failures"):
        actor["death_saves"] = {"successes": 0, "failures": 0}
        diffs.append(f"{label}: death_saves reset")
    if actor.get("concentration") and not patch.get("maintain_concentration"):
        diffs.append(f"{label}: concentration on {actor['concentration']!r} ended (slept)")
        actor["concentration"] = None


def check_patch(patch: dict, rtype: str) -> None:
    if not isinstance(patch, dict):
        raise conflict("patch must be a JSON object")
    for owner, block, allowed in (("character", patch, CHAR_KEYS), ("sidekick", patch.get("sidekick"), ACTOR_KEYS)):
        if block is None:
            continue
        if not isinstance(block, dict):
            raise conflict(f"{owner} block must be an object")
        unknown = set(block) - allowed
        if unknown:
            raise conflict(f"{owner}: unknown key(s) {sorted(unknown)}; allowed {sorted(allowed)}. "
                           "A rest touches HP/HD/pools/conditions only -- other edits go through "
                           "state_tool or /sudo")
        wrong = set(block) & (SHORT_ONLY if rtype == "long" else LONG_ONLY)
        if wrong:
            raise conflict(f"{owner}: {sorted(wrong)} not valid on a {rtype} rest")


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------

def hd_text(actor: dict) -> str:
    hd = actor.get("hit_dice") or {}
    pools = core.hd_pools(hd)
    if pools is None:
        return f"{hd.get('current', '?')}/{hd.get('max', '?')} {hd.get('die', '?')}"
    return (f"{hd.get('current', '?')}/{hd.get('max', '?')} ("
            + ", ".join(f"{d} {p.get('current')}/{p.get('max')}" for d, p in pools.items()) + ")")


def cmd_plan(args) -> int:
    ledger = core.load_ledger(args.ledger)
    print(f"=== REST PLAN ({args.type}) ===")
    try:
        lines, sk_rests = eligibility(ledger, args.type, args.end_time, args.dm_confirms_24h, args.no_sidekick)
    except core.ToolError as exc:
        print(f"ELIGIBLE: False\n  - {exc}")
        return exc.code
    print("ELIGIBLE: True")
    print("\n".join(f"  - {l}" for l in lines))
    actors = [("character", ledger["character"])] + ([("sidekick", ledger["sidekick"])] if sk_rests else [])
    for label, actor in actors:
        print(f"\n{label}: HP {actor['hp_current']}/{core.hp_max_text(actor)}, Hit Dice {hd_text(actor)}")
        will, skipped = plan_recharge(actor, label, args.type)
        print("  will recharge: " + ("; ".join(will) if will else "nothing below max"))
        for s in skipped:
            print(f"  {s}")
    if args.end_time:
        try:
            notes, _ = clock_check(ledger, args.type, args.end_time)
        except core.ToolError as exc:
            print(f"\nCLOCK: {exc}")
            return exc.code
        for n in notes:
            print(f"\n{n}")
    print("\nAsk the player:")
    if args.type == "short":
        print("  - Hit Dice to spend (each rolled via roll_dice.py before apply)?")
        print("  - Any short-rest recovery feature (slot_recovery)?")
    else:
        print("  - Food and water? (exhaustion)  - Prepared-spell changes?")
        for label, actor in actors:
            hd = actor.get("hit_dice") or {}
            pools = core.hd_pools(hd)
            if pools and isinstance(hd.get("max"), (int, float)):
                regain = max(1, int(hd["max"]) // 2)
                missing = {d: p["max"] - p["current"] for d, p in pools.items() if p["max"] > p["current"]}
                if len(missing) > 1 and sum(missing.values()) > regain:
                    print(f"  - {label}: which {regain} Hit Dice to regain? "
                          f"(hit_dice_regain {{die: n}}; spent: "
                          + ", ".join(f"{d} {n}" for d, n in missing.items()) + ")")
    print("World first: run the interruption check (committed threshold, real roll) BEFORE apply.")
    return core.E_OK


def cmd_apply(args) -> int:
    ledger = core.load_ledger(args.ledger)
    live = core.require_live_path(ledger, args.ledger)
    core.require_open_session(ledger, "/rest apply")
    if core.parse_ts(args.end_time) is None:
        raise core.ToolError(core.E_USAGE, "--end-time must be ISO-8601 (the in-game time the rest "
                             "ends); rest_state is machine-checked. With a prose campaign clock, pass "
                             "an ISO equivalent plus --dm-confirms-24h if the gate can't be computed.")
    patch = core.load_json(args.patch) if args.patch else {}
    check_patch(patch, args.type)
    lines, sk_rests = eligibility(ledger, args.type, args.end_time, args.dm_confirms_24h, args.no_sidekick)
    clock_notes, advance = clock_check(ledger, args.type, args.end_time)

    diffs: list[str] = []
    actors = [("character", ledger["character"], patch)]
    if sk_rests:
        actors.append(("sidekick", ledger["sidekick"], patch.get("sidekick") or {}))
    elif patch.get("sidekick"):
        diffs.append("sidekick block ignored: sidekick is not resting (see eligibility)")
    skipped_all: list[str] = []
    for label, actor, block in actors:
        _, skipped = plan_recharge(actor, label, args.type)
        skipped_all += skipped
        apply_recharge(actor, label, args.type, diffs)
        if args.type == "long":
            apply_long(actor, block, label, diffs)
            if label == "character" and block.get("prepared_spells") is not None:
                if not isinstance(block["prepared_spells"], list):
                    raise conflict("prepared_spells must be a list")
                actor["prepared_spells"] = block["prepared_spells"]
                diffs.append("character: prepared_spells replaced")
        else:
            apply_slot_recovery(actor, block.get("slot_recovery") or {}, label, diffs)
            apply_hit_dice(actor, block.get("hit_dice_spent") or [], label, diffs)
        actor.setdefault("rest_state", {})[f"last_{args.type}_rest_end"] = args.end_time
        diffs.append(f"{label}.rest_state.last_{args.type}_rest_end = {args.end_time}")
    if advance:
        ledger["in_game_datetime"] = args.end_time
        end_dt = core.parse_ts(args.end_time)
        if end_dt is not None:
            diffs += core.expire_timed_effects(ledger, end_dt)
    diffs += core.reconcile_timed_effects(ledger)

    core.write_or_raise(ledger, live)
    print(f"=== REST APPLIED ({args.type}) ===")
    print("\n".join(f"  {l}" for l in lines + clock_notes + diffs))
    for s in skipped_all:
        print(f"  {s}")
    print("\nLive file updated; ledger_revision unchanged. Timed effects that ended during the "
          "rest are expired (listed above). Next: tick clocks for the elapsed time, render the "
          "Expanded state display, offer /checkpoint.")
    return core.E_OK


def main() -> int:
    ap = argparse.ArgumentParser(description="Solo DM Engine rest resolution")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "apply"):
        p = sub.add_parser(name)
        p.add_argument("ledger")
        p.add_argument("--type", choices=["short", "long"], required=True)
        p.add_argument("--end-time", required=(name == "apply"))
        p.add_argument("--dm-confirms-24h", action="store_true")
        p.add_argument("--no-sidekick", action="store_true")
        if name == "apply":
            p.add_argument("--patch")
    args = ap.parse_args()
    return cmd_plan(args) if args.cmd == "plan" else cmd_apply(args)


if __name__ == "__main__":
    core.run(main)
