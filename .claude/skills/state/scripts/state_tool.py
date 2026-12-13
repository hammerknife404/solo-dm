#!/usr/bin/env python3
"""state_tool.py - routine in-play mutations of the live file (5e / 2014).

  state_tool.py LIVE 'OP ARGS' ['OP ARGS' ...]   apply ops in order, all-or-nothing
  state_tool.py LEDGER show [--json]              state-display source data

Every op is shell-quoted as one argument. Ops mutate live_<slug>.json in place
(open session required), validate, and write atomically. No ledger_revision
bump and no sudo log: these are ordinary play, not overrides. Anything outside
this list (or past its guards) goes through /sudo.

HP / life                                 (--who character|sidekick, default character)
  damage N [--half] [--double] [--crit]   temp HP first; 0 HP -> unconscious; at 0 HP adds
                                          death-save failures (2 on --crit); massive damage
                                          = instant death; reports the concentration DC
  heal N                                  from 0: conscious, death saves reset
  temp N [--swap]                         temp HP never stacks; keeps the higher pool unless
                                          --swap (the player takes the new, lower one: SRD 5.1)
  death-save success|failure|nat1|nat20   needs 0 HP; 3 successes -> stable; 3 failures -> dead
Resources
  spend POOL [N] | restore POOL [N]       POOL = spell_slots.<lvl> | class_resources.<name>
  item NAME_OR_ID +N|-N                   quantity change; at 0 the entry is removed
  item-add JSON                           {"item":..,"qty":..,...}; id generated if absent
  coin +5gp -3sp ...                      refuses a negative balance (no auto change)
Status
  condition add|remove NAME               exhaustion +N|-N|N (4+ halves the HP maximum)
  max-hp reduce N --source TEXT           HP-maximum reduction until a long rest (Life Drain,
                                          a vampire's bite); 0 effective max = dead
  max-hp clear                            ends it early (greater restoration and the like)
  concentration SPELL | concentration clear   (clearing also ends that caster's concentration effects)
  inspiration on|off
Timed effects                             (--who = caster/bearer, default character)
  effect add NAME --for 1m|10m|1h|8h|1d | --until ISO | --indefinite
             [--concentration] [--temp-hp N [--swap]] [--note TEXT]
                                          --concentration: sets who's concentration; losing it
                                          (failed save, new spell, 0 HP) ends the effect, and the
                                          effect expiring ends the concentration. --temp-hp: grants
                                          temp HP (higher pool kept unless --swap); expiry removes
                                          what is left of it.
                                          Re-adding the same NAME for the same who refreshes it.
  effect end NAME                         dispelled / dismissed early; same cleanup as expiry
Clock / combat
  time +1h30m | time +2d | time set ISO   ISO in_game_datetime only; expires timed_effects
                                          whose expires_at has passed (reports them)
  combat start [--order JSON] | combat round N | combat next | combat end
                                          each round is 6s: 'combat next' (and a forward 'combat
                                          round N') moves the clock and expires effects; a 1-minute
                                          spell cast in round 1 ends as round 11 starts. 'combat
                                          end' reports the elapsed time and prompts /checkpoint
Blind pools
  pool-add ID --scope TEXT --roll ROLL.json [--expires TEXT] [--group K]
  pool-take ID                            consume next value (printed)
  pool-drop ID [--expired]                exhausted pools only, unless scope expired
Advancement / notes
  milestone N                             mark ladder rung N reached (milestone mode)
  xp +N                                   xp mode
  note TEXT                               provisional event note for the next recap

Exit codes: 0 ok, 10 usage, 11 not found, 12 rule/bounds conflict, 13 validation.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import shlex
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import ledger_core as core  # noqa: E402

E_NOTFOUND = core.E_PATH
CONDITIONS_2014 = {"blinded", "charmed", "deafened", "frightened", "grappled", "incapacitated",
                   "invisible", "paralyzed", "petrified", "poisoned", "prone", "restrained",
                   "stunned", "unconscious"}
ENGINE_MARKERS = {"stable", "dead"}
DENOMS = ("pp", "gp", "ep", "sp", "cp")


class OpError(core.ToolError):
    pass


def fail(msg: str, code: int = core.E_TYPE) -> OpError:
    return OpError(code, msg)


class ArgParser(argparse.ArgumentParser):
    def error(self, message):  # never sys.exit mid-batch
        raise fail(f"{self.prog}: {message}", core.E_USAGE)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def actor(ledger: dict, who: str) -> dict:
    creature = ledger.get(who)
    if not isinstance(creature, dict):
        raise fail(f"no {who} on this ledger", E_NOTFOUND)
    return creature


def add_condition(c: dict, name: str) -> bool:
    conds = c.setdefault("conditions", [])
    if any(x.lower() == name.lower() for x in conds):
        return False
    conds.append(name)
    return True


def remove_condition(c: dict, name: str) -> bool:
    conds = c.get("conditions") or []
    keep = [x for x in conds if x.lower() != name.lower()]
    c["conditions"] = keep
    return len(keep) != len(conds)


def is_dead(c: dict) -> bool:
    return any(x.lower() == "dead" for x in c.get("conditions") or [])


def num(text: str, what: str, *, signed: bool = False) -> int:
    pattern = r"[+-]?\d+" if signed else r"\d+"
    if not re.fullmatch(pattern, text):
        raise fail(f"{what}: expected {'a signed ' if signed else 'a '}whole number, got {text!r}", core.E_USAGE)
    return int(text)


def parse_duration(text: str) -> timedelta:
    m = re.fullmatch(r"\+?((?:\d+[dhm])+)", text.strip().lower())
    if not m:
        raise fail(f"duration {text!r}: use forms like +10m, +1h30m, +2d", core.E_USAGE)
    total = timedelta()
    for amount, unit in re.findall(r"(\d+)([dhm])", m.group(1)):
        total += {"d": timedelta(days=int(amount)), "h": timedelta(hours=int(amount)),
                  "m": timedelta(minutes=int(amount))}[unit]
    return total


def clock_text(ledger: dict, dt: datetime) -> str:
    """Format dt the way the campaign clock is written (naive stays naive)."""
    original = str(ledger.get("in_game_datetime") or "").strip().replace("Z", "+00:00")
    naive = datetime.fromisoformat(original).tzinfo is None
    dt = dt.replace(tzinfo=None) if naive else dt
    return dt.isoformat(timespec="seconds" if dt.second else "minutes")


ROUND = timedelta(seconds=6)


def set_clock(ledger: dict, new: datetime, out: list, label: str = "time") -> None:
    """Move in_game_datetime to new and expire what ran out on the way."""
    text = clock_text(ledger, new)
    out.append(f"{label}: {ledger.get('in_game_datetime')} -> {text}")
    ledger["in_game_datetime"] = text
    out += core.expire_timed_effects(ledger, new)


def advance_rounds(ledger: dict, n: int, out: list) -> None:
    """Each combat round is 6 seconds of in-game time (prose clocks: skipped)."""
    cur = core.parse_ts(ledger.get("in_game_datetime"))
    if cur is None or n <= 0:
        return
    set_clock(ledger, cur + n * ROUND, out, label=f"clock (+{n} round{'s' if n > 1 else ''})")


def find_item(inv: list, key: str) -> int:
    k = key.casefold()
    exact = [i for i, it in enumerate(inv) if isinstance(it, dict)
             and (str(it.get("id", "")).casefold() == k or str(it.get("item", "")).casefold() == k)]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise fail(f"item {key!r} is ambiguous ({len(exact)} entries); use its id", E_NOTFOUND)
    names = ", ".join(f"{it.get('item')} [{it.get('id')}]" for it in inv if isinstance(it, dict))
    raise fail(f"no inventory item {key!r}. Inventory: {names or 'empty'}", E_NOTFOUND)


def pool_ref(c: dict, spec: str) -> tuple[dict, str]:
    field, _, key = spec.partition(".")
    if field not in ("spell_slots", "class_resources") or not key:
        raise fail(f"pool {spec!r}: use spell_slots.<level> or class_resources.<name>", core.E_USAGE)
    pools = c.get(field) or {}
    match = [k for k in pools if k.casefold() == key.casefold()]
    if not match:
        raise fail(f"no {field} entry {key!r}. Have: {', '.join(pools) or 'none'}", E_NOTFOUND)
    return pools[match[0]], f"{field}.{match[0]}"


def find_pool(ledger: dict, pid: str) -> tuple[int, dict]:
    for i, p in enumerate(ledger.get("blind_pools") or []):
        if isinstance(p, dict) and p.get("pool_id") == pid:
            return i, p
    ids = [p.get("pool_id") for p in ledger.get("blind_pools") or [] if isinstance(p, dict)]
    raise fail(f"no blind pool {pid!r}. Pools: {ids or 'none'}", E_NOTFOUND)


# ---------------------------------------------------------------------------
# ops (each returns report lines; raises OpError on refusal)
# ---------------------------------------------------------------------------

def op_damage(ledger, a, out):
    c = actor(ledger, a.who)
    if is_dead(c):
        raise fail(f"{a.who} is dead")
    raw = num(a.amount, "damage")
    amount = raw // 2 if a.half else raw * 2 if a.double else raw
    note = f" ({raw} {'halved' if a.half else 'doubled'})" if (a.half or a.double) else ""
    temp = c.get("temp_hp", 0)
    absorbed = min(temp, amount)
    c["temp_hp"] = temp - absorbed
    rest = amount - absorbed
    hp = c["hp_current"]
    mx = core.effective_hp_max(c)  # massive damage compares with the (reduced) maximum
    out.append(f"{a.who}: {amount} damage{note}" + (f"; temp HP absorbs {absorbed} ({temp}->{c['temp_hp']})" if absorbed else ""))
    if hp > 0 and amount > 0 and c.get("concentration") and rest < hp:
        out.append(f"{a.who}: CONCENTRATION CHECK on {c['concentration']!r}: CON save DC "
                   f"{max(10, amount // 2)} (roll via roll_dice.py; on failure 'concentration clear')")
    if rest <= 0:
        return
    if hp > 0:
        overflow = rest - hp
        c["hp_current"] = max(0, hp - rest)
        out.append(f"{a.who}: HP {hp}->{c['hp_current']}/{core.hp_max_text(c)}")
        if c["hp_current"] == 0:
            if overflow >= mx:
                _die(c, a.who, out, f"massive damage: {overflow} beyond 0 >= HP max {mx}")
                return
            add_condition(c, "unconscious")
            remove_condition(c, "stable")
            c["death_saves"] = {"successes": 0, "failures": 0}
            out.append(f"{a.who}: drops to 0 HP -> unconscious; death saves begin")
            if c.get("concentration"):
                out.append(f"{a.who}: concentration on {c['concentration']!r} ends (unconscious)")
                c["concentration"] = None
        return
    if rest >= mx:
        _die(c, a.who, out, f"massive damage at 0 HP: {rest} >= HP max {mx}")
        return
    fails = 2 if a.crit else 1
    remove_condition(c, "stable")
    _death_fail(c, a.who, fails, out, "damage at 0 HP" + (" (critical)" if a.crit else ""))


def _die(c, who, out, why):
    c["hp_current"] = 0
    c["death_saves"] = {"successes": 0, "failures": 3}
    remove_condition(c, "stable")
    add_condition(c, "unconscious")
    add_condition(c, "dead")
    c["concentration"] = None
    out.append(f"{who}: DEAD ({why})")


def _death_fail(c, who, n, out, why):
    ds = c.setdefault("death_saves", {"successes": 0, "failures": 0})
    ds["failures"] = min(3, ds.get("failures", 0) + n)
    out.append(f"{who}: death-save failures +{n} ({why}) -> {ds['successes']}S/{ds['failures']}F")
    if ds["failures"] >= 3:
        _die(c, who, out, "three death-save failures")


def op_heal(ledger, a, out):
    c = actor(ledger, a.who)
    if is_dead(c):
        raise fail(f"{a.who} is dead; healing does not apply (revival is a /sudo-level event)")
    n = num(a.amount, "heal")
    hp = c["hp_current"]
    c["hp_current"] = min(core.effective_hp_max(c), hp + n)
    out.append(f"{a.who}: healed {n}; HP {hp}->{c['hp_current']}/{core.hp_max_text(c)}")
    if hp == 0 and c["hp_current"] > 0:
        remove_condition(c, "unconscious")
        remove_condition(c, "stable")
        c["death_saves"] = {"successes": 0, "failures": 0}
        out.append(f"{a.who}: conscious; death saves reset")


def op_temp(ledger, a, out):
    c = actor(ledger, a.who)
    n = num(a.amount, "temp")
    old = c.get("temp_hp", 0)
    take = n > old or (a.swap and n != old)
    if take:
        core.release_temp_hp_grants(ledger, a.who)
        c["temp_hp"] = n
    if n < old and a.swap:
        why = " (player keeps the new pool; temp HP never stacks)"
    elif n < old:
        why = " (kept higher; temp HP never stacks; --swap if the player wants the new one)"
    else:
        why = ""
    out.append(f"{a.who}: temp HP {old}->{c['temp_hp']}{why}")


def op_death_save(ledger, a, out):
    c = actor(ledger, a.who)
    if c["hp_current"] != 0 or is_dead(c):
        raise fail(f"{a.who} is not dying (HP {c['hp_current']}{', dead' if is_dead(c) else ''})")
    if any(x.lower() == "stable" for x in c.get("conditions") or []):
        raise fail(f"{a.who} is stable; no death saves until damaged again")
    ds = c.setdefault("death_saves", {"successes": 0, "failures": 0})
    if a.result == "nat20":
        c["hp_current"] = 1
        c["death_saves"] = {"successes": 0, "failures": 0}
        remove_condition(c, "unconscious")
        out.append(f"{a.who}: natural 20 -> regains 1 HP, conscious")
    elif a.result in ("failure", "nat1"):
        _death_fail(c, a.who, 2 if a.result == "nat1" else 1, out, a.result)
    else:
        ds["successes"] += 1
        out.append(f"{a.who}: death-save success -> {ds['successes']}S/{ds['failures']}F")
        if ds["successes"] >= 3:
            c["death_saves"] = {"successes": 0, "failures": 0}
            add_condition(c, "stable")
            out.append(f"{a.who}: STABLE (0 HP, unconscious; regains 1 HP after 1d4 hours)")


def op_spend(ledger, a, out, restore=False):
    c = actor(ledger, a.who)
    pool, label = pool_ref(c, a.pool)
    n = num(a.n, "amount")
    cur = pool.get("current", 0)
    if restore:
        pool["current"] = min(pool.get("max", cur), cur + n)
        clamp = " (clamped at max)" if cur + n > pool["current"] else ""
        out.append(f"{a.who}.{label}: {cur}->{pool['current']}/{pool.get('max')}{clamp}")
    else:
        if cur < n:
            raise fail(f"{a.who}.{label}: only {cur} left, cannot spend {n}")
        pool["current"] = cur - n
        out.append(f"{a.who}.{label}: {cur}->{pool['current']}/{pool.get('max')}")


def op_item(ledger, a, out):
    c = actor(ledger, a.who)
    inv = c.setdefault("inventory", [])
    i = find_item(inv, a.name)
    delta = num(a.delta, "quantity change", signed=True)
    it = inv[i]
    new = it.get("qty", 0) + delta
    if new < 0:
        raise fail(f"{it.get('item')}: have {it.get('qty')}, cannot remove {-delta}")
    if new == 0:
        inv.pop(i)
        out.append(f"{a.who}: {it.get('item')} {it.get('qty')}->0 (entry removed)")
        if it.get("attuned"):
            att = c.get("attunement") or {}
            if isinstance(att, dict) and it.get("id") in (att.get("item_ids") or []):
                att["item_ids"].remove(it["id"])
                att["current"] = len(att["item_ids"])
                out.append(f"{a.who}: attunement to {it.get('item')} ends")
    else:
        it["qty"] = new
        out.append(f"{a.who}: {it.get('item')} {new - delta}->{new}")


def op_item_add(ledger, a, out):
    c = actor(ledger, a.who)
    try:
        item = json.loads(a.json)
    except json.JSONDecodeError as exc:
        raise fail(f"item-add: invalid JSON ({exc})", core.E_USAGE) from None
    if not isinstance(item, dict) or not item.get("item") or not isinstance(item.get("qty"), (int, float)):
        raise fail("item-add needs {\"item\": NAME, \"qty\": N, ...}", core.E_USAGE)
    inv = c.setdefault("inventory", [])
    ids = {it.get("id") for it in inv if isinstance(it, dict)}
    if not item.get("id"):
        base = re.sub(r"[^a-z0-9]+", "-", item["item"].lower()).strip("-") or "item"
        cand, k = base, 2
        while cand in ids:
            cand, k = f"{base}-{k}", k + 1
        item["id"] = cand
    elif item["id"] in ids:
        raise fail(f"item id {item['id']!r} already exists; use 'item {item['id']} +N'")
    inv.append(item)
    out.append(f"{a.who}: added {item['item']} x{item['qty']} [{item['id']}]")


def op_coin(ledger, a, out):
    c = actor(ledger, a.who)
    purse = c.setdefault("currency", {})
    staged = dict(purse)
    for token in a.amounts:
        m = re.fullmatch(r"([+-]\d+)(pp|gp|ep|sp|cp)", token.lower())
        if not m:
            raise fail(f"coin {token!r}: use signed amounts like +5gp -3sp", core.E_USAGE)
        staged[m.group(2)] = staged.get(m.group(2), 0) + int(m.group(1))
    neg = {k: v for k, v in staged.items() if v < 0}
    if neg:
        raise fail(f"coin: would go negative {neg}; make change explicitly (e.g. -1gp +10sp)")
    before = ", ".join(f"{purse.get(d, 0)}{d}" for d in DENOMS)
    purse.update(staged)
    out.append(f"{a.who}: coin {before} -> " + ", ".join(f"{purse.get(d, 0)}{d}" for d in DENOMS))


def op_condition(ledger, a, out):
    c = actor(ledger, a.who)
    name = a.name.strip()
    if name.lower() in ENGINE_MARKERS or name.lower() == "unconscious" and a.action == "remove" and c["hp_current"] == 0:
        raise fail(f"{name!r} is managed by damage/heal/death-save, not set by hand")
    if a.action == "add":
        if name.lower() not in CONDITIONS_2014:
            out.append(f"note: {name!r} is not a 2014 SRD condition; recorded as written")
        changed = add_condition(c, name.lower() if name.lower() in CONDITIONS_2014 else name)
        out.append(f"{a.who}: condition {name} " + ("added" if changed else "already present"))
    else:
        if not remove_condition(c, name):
            raise fail(f"{a.who} does not have condition {name!r}: {c.get('conditions')}", E_NOTFOUND)
        out.append(f"{a.who}: condition {name} removed")


def op_exhaustion(ledger, a, out):
    c = actor(ledger, a.who)
    old = c.get("exhaustion", 0)
    v = a.value
    new = old + num(v, "exhaustion", signed=True) if v[:1] in "+-" else num(v, "exhaustion")
    if not 0 <= new <= 6:
        raise fail(f"exhaustion {new} is outside 0..6")
    c["exhaustion"] = new
    out.append(f"{a.who}: exhaustion {old}->{new}")
    if new == 6:
        _die(c, a.who, out, "exhaustion level 6")
        return
    if old < 4 <= new:
        out.append(f"{a.who}: exhaustion 4+ halves the HP maximum -> {core.hp_max_text(c)}")
        clamp = core.clamp_hp(c, a.who)
        if clamp:
            out.append(clamp)
    elif new < 4 <= old:
        out.append(f"{a.who}: HP maximum back to {core.hp_max_text(c)} (healing does not come with it)")


def op_max_hp(ledger, a, out):
    """HP-maximum reduction until a long rest (Life Drain, a vampire's bite...)."""
    c = actor(ledger, a.who)
    if is_dead(c):
        raise fail(f"{a.who} is dead")
    reductions = c.setdefault("hp_max_reductions", [])
    if a.action == "clear":  # greater restoration and the like end it early
        if not reductions:
            raise fail(f"{a.who} has no HP-maximum reduction to clear", E_NOTFOUND)
        total = core.hp_max_reduction(c)
        c["hp_max_reductions"] = []
        out.append(f"{a.who}: HP-maximum reduction of {total} cleared -> max {core.hp_max_text(c)} "
                   "(healing does not come with it)")
        return
    if a.amount is None:
        raise fail("max-hp reduce needs an amount, e.g. 'max-hp reduce 7 --source Life Drain'", core.E_USAGE)
    n = num(a.amount, "max-hp reduce")
    if n < 1:
        raise fail("max-hp reduce: amount must be at least 1", core.E_USAGE)
    source = " ".join(a.source or []).strip() or "unspecified"
    reductions.append({"amount": n, "source": source})
    out.append(f"{a.who}: HP maximum reduced by {n} ({source}) until a long rest -> {core.hp_max_text(c)}")
    if core.effective_hp_max(c) == 0:
        _die(c, a.who, out, "HP maximum reduced to 0")
        return
    clamp = core.clamp_hp(c, a.who)
    if clamp:
        out.append(clamp)


def op_concentration(ledger, a, out):
    c = actor(ledger, a.who)
    old = c.get("concentration")
    spell = " ".join(a.spell).strip()
    if spell.lower() == "clear":
        c["concentration"] = None
        out.append(f"{a.who}: concentration on {old!r} ended" if old else f"{a.who}: no concentration to clear")
        return
    c["concentration"] = spell
    out.append(f"{a.who}: concentrating on {spell!r}" + (f" (ends {old!r})" if old else ""))


def op_inspiration(ledger, a, out):
    c = actor(ledger, "character")
    c["inspiration"] = a.state == "on"
    out.append(f"character: inspiration {'gained' if c['inspiration'] else 'spent'}")


def op_time(ledger, a, out):
    cur = core.parse_ts(ledger.get("in_game_datetime"))
    if a.first == "set":
        if not a.rest:
            raise fail("time set needs an ISO-8601 datetime", core.E_USAGE)
        new = core.parse_ts(a.rest[0])
        if new is None:
            raise fail(f"{a.rest[0]!r} is not ISO-8601", core.E_USAGE)
        if cur is not None and new < cur:
            raise fail("time cannot run backwards here; that is a Class 2 /sudo retcon")
        text = a.rest[0]
    else:
        if cur is None:
            raise fail(f"in_game_datetime {ledger.get('in_game_datetime')!r} is not ISO-8601; "
                       "'time set <ISO>' once to put the campaign on a machine clock")
        new = cur + parse_duration(a.first)
        text = clock_text(ledger, new)
    out.append(f"time: {ledger.get('in_game_datetime')} -> {text}")
    ledger["in_game_datetime"] = text
    out += core.expire_timed_effects(ledger, new)
    if ledger.get("combat_state"):
        out.append("note: combat is active; 'combat next' already moves the clock 6 seconds per round")


def op_effect(ledger, a, out):
    name = " ".join(a.name).strip()
    if not name:
        raise fail("effect needs a NAME", core.E_USAGE)
    effects = ledger.setdefault("timed_effects", [])
    mine = lambda e: (isinstance(e, dict) and e.get("who") == a.who  # noqa: E731
                      and str(e.get("name", "")).casefold() == name.casefold())
    if a.action == "end":
        mine = lambda e: (isinstance(e, dict) and e.get("who") in (a.who, None)  # noqa: E731
                          and str(e.get("name") or e.get("effect") or "").casefold() == name.casefold())
        if not any(mine(e) for e in effects):
            have = ", ".join(core.effect_label(e) for e in effects) or "none"
            raise fail(f"no timed effect {name!r} on {a.who}. Active: {have}", E_NOTFOUND)
        out += core.end_timed_effects(ledger, mine, "ENDED")
        return
    c = actor(ledger, a.who)
    if is_dead(c):
        raise fail(f"{a.who} is dead")
    picked = [x for x in (a.for_, a.until, a.indefinite or None) if x]
    if len(picked) != 1:
        raise fail("effect add needs exactly one of --for DURATION, --until ISO, --indefinite", core.E_USAGE)
    now = core.parse_ts(ledger.get("in_game_datetime"))
    if a.indefinite:
        expires = None
    else:
        if now is None:
            raise fail(f"in_game_datetime {ledger.get('in_game_datetime')!r} is not ISO-8601; "
                       "'time set <ISO>' first, or use --indefinite", core.E_USAGE)
        if a.for_:
            end = now + parse_duration(a.for_)
        else:
            end = core.parse_ts(a.until)
            if end is None:
                raise fail(f"--until {a.until!r} is not ISO-8601", core.E_USAGE)
        if end <= now:
            raise fail(f"effect would expire at or before now ({ledger['in_game_datetime']})")
        expires = clock_text(ledger, end)
    if a.concentration and c["hp_current"] == 0:
        raise fail(f"{a.who} is at 0 HP and cannot concentrate")
    temp = num(a.temp_hp, "temp-hp") if a.temp_hp is not None else 0

    if any(mine(e) for e in effects):  # recast: replace, freeing what the old one held
        out += core.end_timed_effects(ledger, mine, "REFRESHED", keep_concentration=a.concentration)
    eff = {"name": name, "who": a.who, "started_at": ledger.get("in_game_datetime"), "expires_at": expires}
    if a.concentration:
        old = c.get("concentration")
        c["concentration"] = name
        eff["concentration"] = True
        if old and old.casefold() != name.casefold():
            out.append(f"{a.who}: concentration moves from {old!r} to {name!r}")
        else:
            out.append(f"{a.who}: concentrating on {name!r}")
    if temp:
        cur = c.get("temp_hp", 0)
        eff["temp_hp"] = temp
        if temp >= cur or a.swap:
            core.release_temp_hp_grants(ledger, a.who)
            c["temp_hp"] = temp
            eff["temp_hp_active"] = True
            out.append(f"{a.who}: temp HP {cur}->{temp} (from {name}"
                       + ("; player keeps the new pool)" if temp < cur else ")"))
        else:
            eff["temp_hp_active"] = False
            out.append(f"{a.who}: temp HP stays {cur} (higher than {name}'s {temp}; temp HP never "
                       "stacks; --swap if the player wants the new one)")
    if a.note:
        eff["note"] = " ".join(a.note)
    ledger["timed_effects"].append(eff)
    out.append(f"effect: {core.effect_label(eff)} until {expires or 'ended by hand (effect end)'}")


def _json_list(text):
    if not text:
        return []
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise fail(f"initiative order: invalid JSON ({exc})", core.E_USAGE) from None
    if not isinstance(value, list) or not all(isinstance(e, dict) for e in value):
        raise fail('initiative order must be a JSON list of objects, e.g. [{"name":"Ash","init":17}]',
                   core.E_USAGE)
    return value


def op_combat(ledger, a, out):
    cs = ledger.get("combat_state")
    if a.action == "start":
        if cs:
            raise fail("combat is already active (started_at %s)" % cs.get("started_at"))
        order = _json_list(a.order)
        ledger["combat_state"] = {"started_at": core.now_iso(), "round": 1, "initiative_order": order,
                                  "clock_at_start": ledger.get("in_game_datetime")}
        out.append(f"combat: started round 1 (started_at {ledger['combat_state']['started_at']}; "
                   "retcon horizon now protects this encounter)")
        return
    if not cs:
        raise fail("no active combat")
    if a.action == "end":
        ledger["combat_state"] = None
        rounds = cs.get("round") or 1
        out.append(f"combat: ended after round {rounds} (about {rounds * 6}s in-game; "
                   f"clock {ledger.get('in_game_datetime')})")
        out.append("NEXT: /checkpoint (combat is over); then 'time +Nm' for looting, first aid, catching breath")
    elif a.action == "next":
        cs["round"] = (cs.get("round") or 0) + 1
        out.append(f"combat: round {cs['round']}")
        advance_rounds(ledger, 1, out)
    elif a.action == "round":
        new = num(a.value or "", "round")
        old = cs.get("round") or 0
        if new < old:
            raise fail(f"round {new} is before round {old}: time cannot run backwards here "
                       "(a Class 2 /sudo retcon)")
        cs["round"] = new
        out.append(f"combat: round set to {new}")
        advance_rounds(ledger, new - old, out)
    elif a.action == "order":
        cs["initiative_order"] = _json_list(a.value)
        out.append(f"combat: initiative order set ({len(cs['initiative_order'])} entries)")


def op_pool_add(ledger, a, out):
    roll = core.load_json(a.roll)
    groups = [g for g in (roll.get("groups") or []) if isinstance(g, dict) and g.get("kind") == "pool"] \
        if isinstance(roll, dict) else []
    if not groups or not roll.get("roll_id"):
        raise fail(f"{a.roll} holds no roll_dice.py pool group", core.E_USAGE)
    if a.group >= len(groups):
        raise fail(f"--group {a.group}: file has {len(groups)} pool group(s)", core.E_USAGE)
    pools = ledger.setdefault("blind_pools", [])
    if any(p.get("pool_id") == a.id for p in pools if isinstance(p, dict)):
        raise fail(f"pool id {a.id!r} already exists")
    if any(p.get("source_roll_id") == roll["roll_id"] and p.get("source_group") == a.group
           for p in pools if isinstance(p, dict)):
        raise fail(f"roll {roll['roll_id']} group {a.group} was already loaded; a roll is used once")
    values = groups[a.group]["values"]
    if not values or not all(isinstance(v, int) and 1 <= v <= 20 for v in values):
        raise fail("pool values must be d20 results")
    pools.append({"pool_id": a.id, "scope": " ".join(a.scope), "values": values, "next_index": 0,
                  "created_at": core.now_iso(), "expires_when": " ".join(a.expires) or None,
                  "source_roll_id": roll["roll_id"], "source_group": a.group})
    out.append(f"blind pool {a.id}: {len(values)} values loaded from {roll['roll_id']} (not shown)")


def op_pool_take(ledger, a, out):
    _, p = find_pool(ledger, a.id)
    if p["next_index"] >= len(p["values"]):
        raise fail(f"pool {a.id} is exhausted; 'pool-drop {a.id}' and roll a new pool")
    v = p["values"][p["next_index"]]
    p["next_index"] += 1
    out.append(f"pool {a.id}: value #{p['next_index']} = {v} ({len(p['values']) - p['next_index']} left)")


def op_pool_drop(ledger, a, out):
    i, p = find_pool(ledger, a.id)
    left = len(p["values"]) - p["next_index"]
    if left and not a.expired:
        raise fail(f"pool {a.id} has {left} unused value(s); drop it only when its scope "
                   f"({p.get('expires_when') or p.get('scope')}) has expired: add --expired")
    ledger["blind_pools"].pop(i)
    out.append(f"pool {a.id}: removed ({'scope expired' if left else 'exhausted'})")


def op_milestone(ledger, a, out):
    adv = actor(ledger, "character").get("advancement") or {}
    if adv.get("mode") != "milestone":
        raise fail("advancement.mode is not milestone")
    lv = num(a.level, "level")
    rung = next((r for r in adv.get("ladder") or [] if isinstance(r, dict) and r.get("level") == lv), None)
    if rung is None:
        raise fail(f"no committed rung for level {lv}", E_NOTFOUND)
    if rung.get("reached"):
        raise fail(f"rung {lv} is already reached")
    rung["reached"] = True
    out.append(f"milestone: rung {lv} ({rung.get('trigger')!r}) reached -> /levelup --to "
               f"{ledger['character']['level'] + 1} is now available" if lv == ledger["character"]["level"] + 1
               else f"milestone: rung {lv} reached")


def op_xp(ledger, a, out):
    adv = actor(ledger, "character").get("advancement") or {}
    if adv.get("mode") != "xp":
        raise fail("advancement.mode is not xp")
    n = num(a.amount, "xp", signed=True)
    old = adv.get("xp_current", 0)
    if old + n < 0:
        raise fail("xp cannot go below 0")
    adv["xp_current"] = old + n
    out.append(f"xp: {old}->{adv['xp_current']} / next {adv.get('xp_next')}"
               + ("  ** threshold reached: /levelup **" if adv["xp_current"] >= adv.get("xp_next", 1 << 30) else ""))


def op_note(ledger, a, out):
    ps = ledger.get("pending_session")
    text = " ".join(a.text).strip()
    if not text:
        raise fail("note needs text", core.E_USAGE)
    ps.setdefault("unsaved_event_notes", []).append(text)
    out.append(f"note recorded ({len(ps['unsaved_event_notes'])} since last save)")


# ---------------------------------------------------------------------------
# op parser
# ---------------------------------------------------------------------------

def build_parser() -> ArgParser:
    ap = ArgParser(prog="op", add_help=False)
    sub = ap.add_subparsers(dest="op", required=True, parser_class=ArgParser)

    def p(name, fn, *args, who=True):
        sp = sub.add_parser(name, add_help=False)
        if who:
            sp.add_argument("--who", choices=["character", "sidekick"], default="character")
        for a in args:
            sp.add_argument(*a[0], **a[1])
        sp.set_defaults(fn=fn)
        return sp

    A = lambda *n, **k: (n, k)  # noqa: E731
    p("damage", op_damage, A("amount"), A("--half", action="store_true"),
      A("--double", action="store_true"), A("--crit", action="store_true"))
    p("heal", op_heal, A("amount"))
    p("temp", op_temp, A("amount"), A("--swap", action="store_true"))
    p("death-save", op_death_save, A("result", choices=["success", "failure", "nat1", "nat20"]))
    p("spend", op_spend, A("pool"), A("n", nargs="?", default="1"))
    p("restore", lambda l, a, o: op_spend(l, a, o, restore=True), A("pool"), A("n", nargs="?", default="1"))
    p("item", op_item, A("name"), A("delta"))
    p("item-add", op_item_add, A("json"))
    p("coin", op_coin, A("amounts", nargs="+"))
    p("condition", op_condition, A("action", choices=["add", "remove"]), A("name"))
    p("exhaustion", op_exhaustion, A("value"))
    p("max-hp", op_max_hp, A("action", choices=["reduce", "clear"]), A("amount", nargs="?"),
      A("--source", nargs="+"))
    p("concentration", op_concentration, A("spell", nargs="+"))
    p("effect", op_effect, A("action", choices=["add", "end"]), A("name", nargs="+"),
      A("--for", dest="for_"), A("--until"), A("--indefinite", action="store_true"),
      A("--concentration", action="store_true"), A("--temp-hp", dest="temp_hp"),
      A("--swap", action="store_true"), A("--note", nargs="+"))
    p("inspiration", op_inspiration, A("state", choices=["on", "off"]), who=False)
    p("time", op_time, A("first"), A("rest", nargs="*"), who=False)
    p("combat", op_combat, A("action", choices=["start", "end", "next", "round", "order"]),
      A("value", nargs="?"), A("--order"), who=False)
    p("pool-add", op_pool_add, A("id"), A("--scope", nargs="+", required=True), A("--roll", required=True),
      A("--expires", nargs="+", default=[]), A("--group", type=int, default=0), who=False)
    p("pool-take", op_pool_take, A("id"), who=False)
    p("pool-drop", op_pool_drop, A("id"), A("--expired", action="store_true"), who=False)
    p("milestone", op_milestone, A("level"), who=False)
    p("xp", op_xp, A("amount"), who=False)
    p("note", op_note, A("text", nargs="+"), who=False)
    return ap


# ---------------------------------------------------------------------------
# show
# ---------------------------------------------------------------------------

def creature_block(c: dict, label: str) -> list[str]:
    pools = []
    for field in ("spell_slots", "class_resources"):
        for k, v in (c.get(field) or {}).items():
            pools.append(f"{'Slot ' + k if field == 'spell_slots' else k} {v.get('current')}/{v.get('max')}")
    hd = c.get("hit_dice") or {}
    ds = c.get("death_saves") or {}
    pools_hd = core.hd_pools(hd)
    hd_text = (" + ".join(f"{p.get('current')}/{p.get('max')}{d}" for d, p in pools_hd.items())
               if pools_hd else f"{hd.get('current', '-')}/{hd.get('max', '-')}")
    classes = c.get("classes")
    cls_text = (" / ".join(f"{e.get('class')} {e.get('level')}" for e in classes if isinstance(e, dict))
                if isinstance(classes, list) and len(classes) > 1 else (c.get("class") or ""))
    lines = [f"{label}: {c.get('name')} (Lvl {c.get('level')} {cls_text}) "
             f"HP {c.get('hp_current')}/{core.hp_max_text(c)}" + (f" +{c['temp_hp']} temp" if c.get("temp_hp") else "")
             + f" | AC {c.get('ac')} | HD {hd_text}"
             + f" | Exhaustion {c.get('exhaustion', 0)}"]
    lines.append(f"  Conditions: {', '.join(c.get('conditions') or []) or 'none'}"
                 + (f" | Death saves {ds.get('successes', 0)}S/{ds.get('failures', 0)}F" if c.get("hp_current") == 0 else "")
                 + (f" | Concentrating: {c['concentration']}" if c.get("concentration") else "")
                 + (f" | Inspiration: {'yes' if c.get('inspiration') else 'no'}" if label == "PC" else ""))
    if pools:
        lines.append(f"  Resources: {'; '.join(pools)}")
    return lines


def cmd_show(ledger: dict, as_json: bool) -> int:
    if as_json:
        keys = ("in_game_datetime", "current_location", "main_objective", "environment",
                "light_and_visibility", "character", "sidekick", "combat_state", "timed_effects",
                "clocks_and_threats")
        print(json.dumps({k: ledger.get(k) for k in keys}, indent=2, ensure_ascii=False))
        return core.E_OK
    sm = ledger.get("save_metadata") or {}
    char = ledger["character"]
    lines = ["=== STATE (Expanded) ===",
             f"Where/when: {ledger.get('current_location')} -- {ledger.get('in_game_datetime')}",
             f"Objective: {ledger.get('main_objective')}"]
    env, light = ledger.get("environment"), ledger.get("light_and_visibility")
    if env or light:
        lines.append(f"Environment: {json.dumps(env, ensure_ascii=False) if env else '-'} | "
                     f"Light: {json.dumps(light, ensure_ascii=False) if light else '-'}")
    lines += creature_block(char, "PC")
    purse = char.get("currency") or {}
    lines.append("  Coin: " + (", ".join(f"{purse[d]}{d}" for d in DENOMS if purse.get(d)) or "none"))
    if ledger.get("sidekick"):
        lines += creature_block(ledger["sidekick"], "Sidekick")
    cs = ledger.get("combat_state")
    if cs:
        order = ", ".join(str(e.get("name", e)) for e in cs.get("initiative_order") or [])
        lines.append(f"COMBAT: round {cs.get('round')} | order: {order or '-'}")
    for eff in ledger.get("timed_effects") or []:
        if not isinstance(eff, dict):
            continue
        tags = [t for t, on in (("concentration", eff.get("concentration")),
                                (f"{eff.get('temp_hp')} temp HP", eff.get("temp_hp_active"))) if on]
        lines.append(f"Timed: {core.effect_label(eff)} (until "
                     f"{eff.get('expires_at') or eff.get('duration') or 'ended by hand'})"
                     + (f" [{', '.join(tags)}]" if tags else ""))
    for clk in ledger.get("clocks_and_threats") or []:
        lines.append(f"Clock: {clk.get('name')} {clk.get('value', clk.get('status', ''))}"
                     + (f"/{clk['max']}" if clk.get("max") else ""))
    pools = [f"{p['pool_id']} {len(p['values']) - p['next_index']} left" for p in ledger.get("blind_pools") or []]
    if pools:
        lines.append("Blind pools: " + "; ".join(pools))
    if ledger.get("sudo_overrides"):
        o = ledger["sudo_overrides"][-1]
        lines.append(f"Recent Override: {o.get('path')} {o.get('old')!r}->{o.get('new')!r}")
    if ledger.get("state_corrections"):
        c = ledger["state_corrections"][-1]
        lines.append(f"Recent Correction: {c.get('path')} {c.get('old')!r}->{c.get('new')!r}")
    lines.append(f"[session {sm.get('session_number')} {sm.get('session_status')} | revision "
                 f"{ledger.get('ledger_revision')} | last save {sm.get('save_type')} {sm.get('last_state_save')}]")
    print("\n".join(lines))
    return core.E_OK


def main() -> int:
    if len(sys.argv) < 3 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return core.E_USAGE if len(sys.argv) < 2 else core.E_OK
    path, ops = sys.argv[1], sys.argv[2:]
    ledger = core.load_ledger(path)
    if ops[0] == "show":
        return cmd_show(ledger, "--json" in ops[1:])
    live = core.require_live_path(ledger, path)
    core.require_open_session(ledger, "state_tool")
    work = copy.deepcopy(ledger)
    parser = build_parser()
    report: list[str] = []
    for raw in ops:
        try:
            try:
                tokens = shlex.split(raw)
            except ValueError:  # an apostrophe in free text ("Hunter's Mark"): plain split
                tokens = raw.split()
            if tokens[:1] == ["coin"]:  # "-3sp" must not be read as an option flag
                who = tokens[1:3] if tokens[1:2] == ["--who"] else []
                tokens = ["coin", *who, "--", *tokens[1 + len(who):]]
            args = parser.parse_args(tokens)
        except ValueError as exc:
            raise fail(f"cannot parse op {raw!r}: {exc}", core.E_USAGE) from None
        try:
            args.fn(work, args, report)
            report += core.reconcile_timed_effects(work)
        except OpError as exc:
            raise OpError(exc.code, f"op {raw!r} refused: {exc}\nNOTHING WRITTEN (ops are all-or-nothing).") from None
    core.write_or_raise(work, live)
    print("=== STATE UPDATED ===")
    print("\n".join(f"  {r}" for r in report))
    return core.E_OK


if __name__ == "__main__":
    core.run(main)
