"""End-to-end tests: every tool is driven through its CLI, exactly as the
skills tell the model to run it.  Run:  python3 -m pytest -q tests/
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / ".claude" / "skills"
FIX = Path(__file__).parent / "fixtures"
sys.path.insert(0, str(ROOT / "engine" / "lib"))
import ledger_core as core  # noqa: E402
from validate_ledger import validate  # noqa: E402


def tool(skill: str, script: str, *args, ok: bool | int = True) -> subprocess.CompletedProcess:
    proc = subprocess.run([sys.executable, str(SKILLS / skill / "scripts" / script), *map(str, args)],
                          capture_output=True, text=True)
    if ok is True:
        assert proc.returncode == 0, proc.stdout + proc.stderr
    elif isinstance(ok, int) and ok is not False:
        assert proc.returncode == ok, f"expected exit {ok}, got {proc.returncode}\n{proc.stdout}{proc.stderr}"
    return proc


def state(live, *ops, ok=True):
    return tool("state", "state_tool.py", live, *ops, ok=ok)


def load(p: Path) -> dict:
    return json.loads(p.read_text())


@pytest.fixture
def camp(tmp_path):
    """A fresh campaign with session 1 open. Returns (save, live)."""
    save, live = tmp_path / "ledger_greywater.json", tmp_path / "live_greywater.json"
    tool("importcharacter", "importcharacter_tool.py", "new", "--character", FIX / "character.json",
         "--setup", FIX / "setup.json", "--advancement", FIX / "advancement.json",
         "--slug", "greywater", "--name", "Greywater", "--out", save)
    tool("startsession", "startsession_tool.py", "resume", save, "--live", live)
    return save, live


def checkpoint(save, live, recap="Things happened.", ok=True):
    return tool("checkpoint", "checkpoint_tool.py", "apply", live, "--out", save, "--recap", recap, ok=ok)


# ---------------------------------------------------------------------------
# lifecycle
# ---------------------------------------------------------------------------

def test_new_campaign_is_inactive_session_zero(tmp_path):
    save = tmp_path / "ledger_greywater.json"
    tool("importcharacter", "importcharacter_tool.py", "new", "--character", FIX / "character.json",
         "--setup", FIX / "setup.json", "--advancement", FIX / "advancement.json",
         "--slug", "greywater", "--name", "Greywater", "--out", save)
    led = load(save)
    sm = led["save_metadata"]
    assert (sm["session_status"], sm["session_number"], led["pending_session"]) == ("inactive", 0, None)
    assert led["character"]["class_resources"]["Primeval Awareness"]["recharge"] == "long rest"
    assert led["character"]["hp_current"] == 34
    # never overwrites
    tool("importcharacter", "importcharacter_tool.py", "new", "--character", FIX / "character.json",
         "--setup", FIX / "setup.json", "--advancement", FIX / "advancement.json",
         "--slug", "greywater", "--name", "Greywater", "--out", save, ok=10)


def test_full_session_lifecycle(camp):
    save, live = camp
    assert load(live)["save_metadata"]["session_number"] == 1
    first_id = load(save)["save_metadata"]["save_id"]
    state(live, "damage 9", "spend spell_slots.1", "note found wagon tracks")
    out = checkpoint(save, live, "Found the tracks.").stdout
    s, l = load(save), load(live)
    assert s == l, "checkpoint must sync the live file to the save"
    assert s["ledger_revision"] == 2 and s["save_metadata"]["save_id"] != first_id
    assert s["save_metadata"]["save_type"] == "checkpoint"
    assert s["pending_session"]["unsaved_event_notes"] == []
    assert "found wagon tracks" in out
    assert "RECOVERY_SNAPSHOT_JSON" in out

    tool("endsession", "endsession_tool.py", "apply", live, "--out", save, "--summary", "Session one.")
    s = load(save)
    assert s["save_metadata"]["session_status"] == "inactive"
    assert s["save_metadata"]["session_number"] == 1
    assert s["session_summaries"][-1]["session"] == 1 and s["pending_session"] is None
    # double endsession cannot append a second summary
    tool("endsession", "endsession_tool.py", "apply", live, "--out", save, "--summary", "again", ok=10)
    # checkpoint and in-play tools refuse while no session is open
    checkpoint(save, live, ok=10)
    state(live, "damage 1", ok=10)
    tool("startsession", "startsession_tool.py", "resume", save, "--live", live)
    assert load(live)["save_metadata"]["session_number"] == 2
    assert load(live)["save_metadata"]["session_status"] == "active"


def test_resume_keeps_uncheckpointed_live_changes(camp):
    save, live = camp
    checkpoint(save, live)
    state(live, "damage 5")  # chat dies here, no checkpoint
    out = tool("startsession", "startsession_tool.py", "resume", save, "--live", live).stdout
    led = load(live)
    assert "LIVE FILE" in out
    assert led["character"]["hp_current"] == 29
    assert led["save_metadata"]["session_status"] == "interrupted"
    assert led["save_metadata"]["session_number"] == 1
    checkpoint(save, live)
    assert load(save)["save_metadata"]["session_status"] == "active"
    # --discard-live drops them
    state(live, "damage 5")
    tool("startsession", "startsession_tool.py", "resume", save, "--live", live, "--discard-live")
    assert load(live)["character"]["hp_current"] == 29


def test_save_and_live_names_are_enforced(camp, tmp_path):
    save, live = camp
    tool("checkpoint", "checkpoint_tool.py", "apply", live, "--out", tmp_path / "ledger_other.json",
         "--recap", "x", ok=10)
    tool("checkpoint", "checkpoint_tool.py", "apply", save, "--out", save, "--recap", "x", ok=10)
    state(save, "damage 1", ok=10)


# ---------------------------------------------------------------------------
# state tool
# ---------------------------------------------------------------------------

def test_state_ops_rules(camp):
    save, live = camp
    out = state(live, "combat start", "concentration Hunter's Mark", "temp 5", "damage 8",
                "coin -2gp +5cp", "item arrows -6", "time +10m").stdout
    led = load(live)
    c = led["character"]
    assert c["temp_hp"] == 0 and c["hp_current"] == 31  # 5 absorbed, 3 through
    assert "CON save DC 10" in out
    assert c["currency"]["gp"] == 40 and c["currency"]["cp"] == 5
    assert next(i for i in c["inventory"] if i["id"] == "arrows")["qty"] == 14
    assert led["in_game_datetime"] == "1492-03-01T08:10"
    assert led["combat_state"]["round"] == 1 and led["combat_state"]["started_at"]
    # all-or-nothing: second op fails, first is not applied
    state(live, "heal 3", "coin -500gp", ok=12)
    assert load(live)["character"]["hp_current"] == 31
    # dying sidekick
    state(live, "damage 30 --who sidekick", "death-save success --who sidekick",
          "death-save nat1 --who sidekick")
    sk = load(live)["sidekick"]
    assert sk["hp_current"] == 0 and sk["death_saves"] == {"successes": 1, "failures": 2}
    assert "unconscious" in sk["conditions"]
    state(live, "damage 3 --who sidekick --crit")
    assert "dead" in load(live)["sidekick"]["conditions"]
    state(live, "heal 5 --who sidekick", ok=12)
    # massive damage
    state(live, "damage 100")
    assert "dead" in load(live)["character"]["conditions"]


def test_state_time_requires_iso_and_expires_effects(camp):
    save, live = camp
    led = load(live)
    led["timed_effects"] = [{"name": "Bless", "expires_at": "1492-03-01T08:01"},
                            {"name": "Longstrider", "expires_at": "1492-03-01T09:00"}]
    core.write_atomic(led, live)
    out = state(live, "time +5m").stdout
    assert "EXPIRED: Bless" in out
    assert [e["name"] for e in load(live)["timed_effects"]] == ["Longstrider"]
    state(live, "time set 1492-02-01T00:00", ok=12)  # backwards


def effects(live):
    return {e["name"]: e for e in load(live)["timed_effects"]}


def test_effect_add_links_concentration_and_temp_hp(camp):
    save, live = camp
    state(live, "effect add False Life --for 1h --temp-hp 6", "effect add Bless --for 1m --concentration")
    led = load(live)
    assert led["character"]["temp_hp"] == 6 and led["character"]["concentration"] == "Bless"
    assert effects(live)["Bless"]["expires_at"] == "1492-03-01T08:01"
    assert effects(live)["False Life"]["temp_hp_active"] is True
    state(live, "damage 5")
    out = state(live, "time +1h").stdout
    assert "EXPIRED: Bless (character)" in out and "EXPIRED: False Life (character)" in out
    led = load(live)
    assert led["character"]["concentration"] is None
    assert led["character"]["temp_hp"] == 0 and led["timed_effects"] == []


def test_effect_expiry_keeps_temp_hp_it_does_not_own(camp):
    save, live = camp
    state(live, "effect add False Life --for 1h --temp-hp 4", "temp 9")  # replaced by a bigger grant
    assert effects(live)["False Life"]["temp_hp_active"] is False
    state(live, "time +1h")
    assert load(live)["character"]["temp_hp"] == 9
    # a smaller grant never takes over
    state(live, "effect add False Life --for 1h --temp-hp 5")
    assert load(live)["character"]["temp_hp"] == 9 and effects(live)["False Life"]["temp_hp_active"] is False
    # depleted temp HP releases the grant: a later 'temp' survives expiry
    state(live, "effect end False Life", "effect add False Life --for 1h --temp-hp 12", "damage 12", "temp 3")
    state(live, "time +1h")
    assert load(live)["character"]["temp_hp"] == 3


def test_temp_hp_swap_lets_player_take_lower_pool(camp):
    """SRD 5.1: with temp HP already up, the player chooses which pool to keep."""
    save, live = camp
    state(live, "temp 9", "temp 4")
    assert load(live)["character"]["temp_hp"] == 9  # default keeps the higher pool
    state(live, "temp 4 --swap")
    assert load(live)["character"]["temp_hp"] == 4
    # a lower, longer-lasting effect grant can be taken too, and owns the pool
    state(live, "temp 9", "effect add False Life --for 1h --temp-hp 5 --swap")
    assert load(live)["character"]["temp_hp"] == 5
    assert effects(live)["False Life"]["temp_hp_active"] is True
    state(live, "time +1h")
    assert load(live)["character"]["temp_hp"] == 0


def test_losing_concentration_ends_the_effect(camp):
    save, live = camp
    state(live, "effect add Bless --for 1m --concentration", "effect add Mage Armor --for 8h")
    out = state(live, "concentration clear").stdout
    assert "ENDED (concentration lost): Bless (character)" in out
    assert list(effects(live)) == ["Mage Armor"]
    # a new concentration spell ends the old one
    state(live, "effect add Bless --for 1m --concentration")
    out = state(live, "effect add Hunter's Mark --for 1h --concentration").stdout
    assert "ENDED (concentration lost): Bless" in out
    assert load(live)["character"]["concentration"] == "Hunter's Mark"
    # dropping to 0 HP ends it; non-concentration effects stay
    state(live, "damage 40")
    assert list(effects(live)) == ["Mage Armor"] and load(live)["character"]["concentration"] is None
    state(live, "effect add Bless --for 1m --concentration", ok=12)  # at 0 HP


def test_effect_end_refresh_and_guards(camp):
    save, live = camp
    state(live, "effect add Bless --for 1m --concentration")
    state(live, "time +1m", "effect add Bless --for 1m --concentration")  # Bless expired, recast is new
    out = state(live, "effect add Bless --for 1m --concentration").stdout
    assert "REFRESHED: Bless" in out and load(live)["character"]["concentration"] == "Bless"
    assert len(load(live)["timed_effects"]) == 1
    out = state(live, "effect end Bless").stdout
    assert "ENDED: Bless" in out and load(live)["character"]["concentration"] is None
    state(live, "effect end Bless", ok=11)
    state(live, "effect add Bless", ok=10)  # no duration given
    state(live, "effect add Bless --for 1m --indefinite", ok=10)
    state(live, "effect add Bless --until 1492-03-01T07:00", ok=12)  # already over
    state(live, "effect add Bless --for 1m --who sidekick --concentration")
    assert load(live)["sidekick"]["concentration"] == "Bless"
    state(live, "effect add Alarm --indefinite --note warded door")
    assert effects(live)["Alarm"]["expires_at"] is None
    state(live, "time +2d")
    assert "Alarm" in effects(live)
    # legacy entries without 'who' can still be ended by name
    led = load(live)
    led["timed_effects"].append({"name": "Old Ward", "duration": "until dawn"})
    core.write_atomic(led, live)
    state(live, "effect end Old Ward")


def test_long_rest_releases_effect_temp_hp(camp):
    save, live = camp
    state(live, "effect add Long Ward --for 1d --temp-hp 5", "time set 1492-03-01T20:00")
    rest(live, "long", "1492-03-02T04:00")
    assert effects(live)["Long Ward"]["temp_hp_active"] is False  # rest zeroed it
    state(live, "temp 2", "time +4h")  # Long Ward expires; the new 2 is not its to take
    assert load(live)["character"]["temp_hp"] == 2 and "Long Ward" not in effects(live)


def test_validator_checks_linked_effects(camp):
    save, live = camp
    led = load(live)
    led["timed_effects"] = [{"name": "Bless", "who": "character", "concentration": True},
                            {"name": "Bane", "who": "character", "concentration": True},
                            {"name": "X", "who": "familiar"},
                            {"name": "Y", "who": "character", "temp_hp": -1, "expires_at": "soon"},
                            {"name": "free-form, no who", "expires_at": "dawn"}]
    errors = validate(led)
    assert any("one concentration effect" in e for e in errors)
    assert any("timed_effects[2].who" in e for e in errors)
    assert any("timed_effects[3].temp_hp" in e for e in errors)
    assert any("timed_effects[3].expires_at" in e for e in errors)
    assert not any("timed_effects[4]" in e for e in errors)


def test_combat_rounds_move_the_clock_and_expire_effects(camp):
    save, live = camp
    state(live, "combat start", "effect add Bless --for 1m --concentration")
    assert load(live)["combat_state"]["clock_at_start"] == "1492-03-01T08:00"
    out = state(live, "combat next").stdout
    assert "1492-03-01T08:00 -> 1492-03-01T08:00:06" in out
    state(live, *["combat next"] * 8)  # round 10: Bless still up
    assert load(live)["in_game_datetime"] == "1492-03-01T08:00:54" and "Bless" in effects(live)
    out = state(live, "combat next").stdout  # round 11 starts: 1 minute is over
    assert "EXPIRED: Bless (character)" in out
    assert load(live)["character"]["concentration"] is None
    state(live, "combat round 9", ok=12)  # backwards
    state(live, "combat round 13")
    assert load(live)["in_game_datetime"] == "1492-03-01T08:01:12"
    out = state(live, "combat end").stdout
    assert "ended after round 13 (about 78s in-game" in out and "NEXT: /checkpoint" in out
    state(live, "time +10m")
    assert load(live)["in_game_datetime"] == "1492-03-01T08:11:12"
    checkpoint(save, live)  # a seconds-precision clock saves and validates


def test_effect_cast_mid_combat_expires_by_round(camp):
    save, live = camp
    state(live, "combat start", "combat round 4", "effect add Shield of Faith --for 1m --concentration")
    assert effects(live)["Shield of Faith"]["expires_at"] == "1492-03-01T08:01:18"
    state(live, *["combat next"] * 9)  # round 13: cast in round 4, 10 rounds = rounds 4-13
    assert "Shield of Faith" in effects(live)
    state(live, "combat next")
    assert "Shield of Faith" not in effects(live)


def test_blind_pool_values_come_from_a_roll_file(camp, tmp_path):
    save, live = camp
    roll = tmp_path / "pool.json"
    out = tool("diceroll", "roll_dice.py", "pool 3d20", "--commit", "ambush pool", "--secret",
               "--out", roll).stdout
    assert "<withheld>" in out
    state(live, f"pool-add ambush --scope ford ambush --roll {roll}", "pool-take ambush")
    pool = load(live)["blind_pools"][0]
    assert pool["next_index"] == 1 and pool["values"] == load(roll)["groups"][0]["values"]
    state(live, f"pool-add again --scope x --roll {roll}", ok=12)  # a roll is used once
    state(live, "pool-drop ambush", ok=12)  # unused values left
    state(live, "pool-take ambush", "pool-take ambush", "pool-take ambush", ok=12)  # exhausted


# ---------------------------------------------------------------------------
# sudo
# ---------------------------------------------------------------------------

def sudo(*args, ok=True):
    return tool("sudo", "sudo_tool.py", *args, ok=ok)


def test_sudo_classes_and_guards(camp):
    save, live = camp
    out = sudo("set", live, "character.hp_current", "--value", "20", "--reason", "missed potion").stdout
    assert "OVERRIDE CLASS: 1" in out and load(live)["character"]["hp_current"] == 20
    assert load(live)["sudo_overrides"][-1]["session"] == 1
    sudo("set", live, "current_location", "--value", "Elsewhere", ok=14)  # class 2 needs --yes
    sudo("set", live, "current_location", "--value", "Elsewhere", "--yes")
    sudo("set", live, "character.level", "--value", "5", "--yes", ok=14)  # procedure-owned
    sudo("set", live, "ledger_revision", "--value", "9", "--yes", ok=14)  # class 3
    sudo("set", live, "sudo_overrides", "--value", "[]", ok=14)  # history cannot shrink
    sudo("set", live, "character.hp_curent", "--value", "1", ok=11)  # typo guard
    sudo("set", live, "character.conditions", "--op", "append", "--value", "prone")
    sudo("set", live, "character.conditions[prone]", "--op", "remove")
    sudo("set", live, "character.currency.gp", "--op", "sub", "--value", "2")
    assert load(live)["character"]["currency"]["gp"] == 40
    # shorthand advancement.* -> character.advancement.* (class 2)
    out = sudo("classify", live, "advancement.hp_method", ok=2).stdout
    assert "character.advancement.hp_method" in out
    # writes only touch the live file
    sudo("set", save, "character.hp_current", "--value", "1", ok=10)


def test_sudo_revert_checks_staleness(camp):
    save, live = camp
    sudo("set", live, "character.hp_current", "--value", "20")
    state(live, "damage 2")
    sudo("revert", live, ok=14)  # value moved since the override
    state(live, "heal 2")
    sudo("revert", live)
    assert load(live)["character"]["hp_current"] == 34
    assert load(live)["sudo_overrides"][-1]["reverts"]

    # log-only entries are not revertible
    sudo("log", live, "--path", "character.hp_current", "--old", "10", "--new", "34", "--reason", "note")
    sudo("revert", live, ok=10)
    assert load(live)["character"]["hp_current"] == 34


def test_sudo_correct_writes_state_corrections(camp):
    save, live = camp
    sudo("correct", live, "character.abilities.str", "--value", "14", ok=10)  # needs --reason
    sudo("correct", live, "character.abilities.str", "--value", "14", "--reason", "PDF misread")
    led = load(live)
    assert led["state_corrections"][-1]["path"] == "character.abilities.str"
    assert led["sudo_overrides"] == []


def test_sudo_blind_pool_cannot_be_rewritten(camp, tmp_path):
    save, live = camp
    roll = tmp_path / "pool.json"
    tool("diceroll", "roll_dice.py", "pool 2d20", "--commit", "p", "--out", roll)
    state(live, f"pool-add p1 --scope s --roll {roll}", "pool-take p1")
    sudo("set", live, "blind_pools[p1].next_index", "--value", "0", "--yes", ok=14)
    led = load(live)
    forged = [dict(led["blind_pools"][0], next_index=0)]
    sudo("set", live, "blind_pools", "--value", json.dumps(forged), "--yes", ok=14)
    # the skill's order: classify first. Plain path = replacing a pool (Class 3);
    # with --op remove it is Class 2, and set agrees.
    assert sudo("classify", live, "blind_pools[p1]", ok=3).returncode == 3
    assert sudo("classify", live, "blind_pools[p1]", "--op", "remove", ok=2).returncode == 2
    sudo("set", live, "blind_pools[p1].next_index", "--value", "0", "--yes", ok=14)  # still frozen
    sudo("set", live, "blind_pools[p1]", "--op", "remove", ok=14)  # Class 2 needs --yes
    sudo("set", live, "blind_pools[p1]", "--op", "remove", "--yes")
    assert load(live)["blind_pools"] == []
    sudo("set", live, "blind_pools", "--value", "[]", "--yes")  # dropping a whole pool is allowed


# ---------------------------------------------------------------------------
# rest
# ---------------------------------------------------------------------------

def rest(live, rtype, end, *extra, ok=True):
    return tool("rest", "rest_tool.py", "apply", live, "--type", rtype, "--end-time", end, *extra, ok=ok)


def test_rest_recharges_by_tag_and_rests_sidekick(camp, tmp_path):
    save, live = camp
    state(live, "spend class_resources.Lucky\\ Charm", "spend class_resources.Primeval\\ Awareness",
          "spend spell_slots.1", "damage 10", "damage 6 --who sidekick", "spend class_resources.Second\\ Wind --who sidekick")
    patch = tmp_path / "short.json"
    patch.write_text(json.dumps({"hit_dice_spent": [{"die": "d10", "roll": 6}],
                                 "sidekick": {"hit_dice_spent": [{"die": "d8", "roll": 3}]}}))
    rest(live, "short", "1492-03-01T09:00", "--patch", patch)
    led = load(live)
    c, sk = led["character"], led["sidekick"]
    assert c["hp_current"] == 24 + 8 and c["hit_dice"]["current"] == 3
    assert c["spell_slots"]["1"]["current"] == 2  # long-rest slot untouched on a short rest
    assert sk["class_resources"]["Second Wind"]["current"] == 1  # short tag recharged
    assert sk["hp_current"] == 16 + 5 and sk["rest_state"]["last_short_rest_end"] == "1492-03-01T09:00"
    assert led["in_game_datetime"] == "1492-03-01T09:00"

    out = rest(live, "long", "1492-03-01T17:00").stdout
    c = load(live)["character"]
    assert c["class_resources"]["Primeval Awareness"]["current"] == 2
    assert c["class_resources"]["Lucky Charm"]["current"] == 0  # 'dawn' is not a rest tag
    assert "Lucky Charm" in out and "NOT recharged" in out
    assert c["hp_current"] == 34 and c["spell_slots"]["1"]["current"] == 3
    rest(live, "long", "1492-03-02T01:00", ok=4)  # 24h gate
    rest(live, "short", "1492-03-01T10:00", ok=10)  # end time before the clock


def test_exhaustion_4_halves_the_hp_maximum(camp, tmp_path):
    save, live = camp
    state(live, "damage 4")
    out = state(live, "exhaustion 4").stdout
    assert "halves the HP maximum" in out and load(live)["character"]["hp_current"] == 17  # 30 clamped
    state(live, "heal 10")
    c = load(live)["character"]
    assert c["hp_current"] == 17 and c["hp_max"] == 34  # hp_max itself is untouched
    assert "HP 17/17 (of 34: exhaustion 4)" in state(live, "show").stdout
    state(live, "exhaustion +1", "damage 5")
    food = tmp_path / "food.json"
    food.write_text(json.dumps({"food_and_water": True}))
    rest(live, "long", "1492-03-01T17:00", "--patch", food)  # 5 -> 4: still halved
    c = load(live)["character"]
    assert c["exhaustion"] == 4 and c["hp_current"] == 17
    rest(live, "long", "1492-03-02T17:00", "--patch", food)  # 4 -> 3: full maximum again
    c = load(live)["character"]
    assert c["exhaustion"] == 3 and c["hp_current"] == 34
    out = state(live, "exhaustion 5", "exhaustion 2").stdout
    assert "back to 34" in out and load(live)["character"]["hp_current"] == 17  # no free healing


def test_hp_max_reduction_until_long_rest(camp, tmp_path):
    save, live = camp
    out = state(live, "max-hp reduce 7 --source Life Drain").stdout
    c = load(live)["character"]
    assert c["hp_current"] == 27 and c["hp_max"] == 34
    assert c["hp_max_reductions"] == [{"amount": 7, "source": "Life Drain"}] and "until a long rest" in out
    state(live, "heal 20")
    assert load(live)["character"]["hp_current"] == 27
    # composes with exhaustion: halve first, then subtract
    state(live, "exhaustion 4", "max-hp reduce 3 --source bite")
    assert load(live)["character"]["hp_current"] == 17 - 10
    state(live, "exhaustion 0", "damage 2")
    patch = tmp_path / "short.json"
    patch.write_text(json.dumps({"hit_dice_spent": [{"die": "d10", "roll": 10}, {"die": "d10", "roll": 10}]}))
    rest(live, "short", "1492-03-01T09:00", "--patch", patch)  # 5 + 2 x 12, capped at 34 - 10
    assert load(live)["character"]["hp_current"] == 24
    out = rest(live, "long", "1492-03-01T17:00").stdout
    c = load(live)["character"]
    assert c["hp_max_reductions"] == [] and c["hp_current"] == 34 and "reduction of 10 ends" in out
    # clear ends it early; nothing to clear is refused
    state(live, "max-hp reduce 5 --source wraith", "max-hp clear")
    c = load(live)["character"]
    assert c["hp_max_reductions"] == [] and c["hp_current"] == 29  # healing does not come back
    state(live, "max-hp clear", ok=11)
    state(live, "max-hp reduce", ok=10)
    # sidekick has its own; an effective maximum of 0 kills
    state(live, "max-hp reduce 22 --who sidekick --source Life Drain")
    assert "dead" in load(live)["sidekick"]["conditions"]
    # the validator rejects malformed entries
    led = load(live)
    led["character"]["hp_max_reductions"] = [{"amount": 0, "source": "x"}]
    assert any("hp_max_reductions[0]" in e for e in validate(led))


def test_attunement_limit_is_three(camp):
    save, live = camp
    for name in ("Ring of Protection", "Cloak of Protection", "Wand of Magic Missiles"):
        state(live, f'item-add \'{{"item": "{name}", "qty": 1, "attuned": true}}\'')
    out = state(live, 'item-add \'{"item": "Amulet of Health", "qty": 1, "attuned": true}\'', ok=13)
    assert "at most 3" in out.stdout + out.stderr and "Ring of Protection" in out.stdout + out.stderr
    inv = load(live)["character"]["inventory"]
    assert sum(1 for it in inv if it.get("attuned")) == 3 and not any(it["item"] == "Amulet of Health" for it in inv)
    state(live, 'item-add \'{"item": "Amulet of Health", "qty": 1}\'')  # carried, not attuned: fine
    for name in ("Boots of Elvenkind", "Gloves of Thievery", "Cape of the Mountebank"):  # sidekick's own 3
        state(live, f'item-add --who sidekick \'{{"item": "{name}", "qty": 1, "attuned": true}}\'')


def test_rest_rejects_unknown_patch_keys_and_combat(camp, tmp_path):
    save, live = camp
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"hit_dice_spend": [{"roll": 3}]}))
    rest(live, "short", "1492-03-01T09:00", "--patch", bad, ok=12)
    state(live, "combat start")
    rest(live, "short", "1492-03-01T09:00", ok=4)


def test_rest_expires_timed_effects(camp):
    save, live = camp
    led = load(live)
    led["timed_effects"] = [
        {"name": "Bless", "expires_at": "1492-03-01T08:05"},
        {"name": "Mage Armor", "expires_at": "1492-03-01T16:00"},
    ]
    core.write_atomic(led, live)
    out = rest(live, "short", "1492-03-01T09:00").stdout
    assert "EXPIRED: Bless" in out
    assert [e["name"] for e in load(live)["timed_effects"]] == ["Mage Armor"]


# ---------------------------------------------------------------------------
# levelup
# ---------------------------------------------------------------------------

LEVEL5 = {
    "proficiency_bonus": 3,
    "features": ["Favored Enemy", "Natural Explorer", "Fighting Style: Archery",
                 "Hunter's Prey: Colossus Slayer", "Extra Attack"],
    "saving_throws": {"str": 4, "dex": 6, "con": 2, "int": 0, "wis": 2, "cha": -1},
    "skills": {"perception": 5, "stealth": 6, "survival": 5},
    "spell_slots": {"1": {"max": 4}, "2": {"max": 2}},
}


def test_levelup_milestone(camp, tmp_path):
    save, live = camp
    patch = tmp_path / "l5.json"
    patch.write_text(json.dumps(LEVEL5))
    tool("levelup", "levelup_tool.py", "apply", live, "--to", "5", "--patch", patch, ok=4)  # rung not reached
    state(live, "milestone 5", "damage 10", "spend spell_slots.1")
    tool("levelup", "levelup_tool.py", "apply", live, "--to", "5", "--patch", patch, ok=12)  # rung 7 missing
    patch.write_text(json.dumps(dict(LEVEL5, ladder_add=[{"level": 7, "trigger": "Toll-keeper's rival exposed"}])))
    tool("levelup", "levelup_tool.py", "apply", live, "--to", "5", "--patch", patch)
    c = load(live)["character"]
    assert c["level"] == 5 and c["hp_max"] == 34 + 8 and c["hp_current"] == 32  # 10 damage carried
    assert c["hit_dice"] == {"current": 5, "max": 5, "die": "d10"}
    assert c["spell_slots"]["1"] == {"current": 3, "max": 4, "recharge": "long rest"}
    assert c["spell_slots"]["2"]["current"] == 2
    assert c["advancement"]["log"][-1]["session"] == 1
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(dict(LEVEL5, proficiency_bonus=2)))
    state(live, "milestone 6")
    tool("levelup", "levelup_tool.py", "apply", live, "--to", "6", "--patch", bad, ok=12)


def test_levelup_xp_requires_new_threshold(tmp_path):
    save, live = tmp_path / "ledger_xpc.json", tmp_path / "live_xpc.json"
    adv = tmp_path / "adv.json"
    adv.write_text(json.dumps({"mode": "xp", "hp_method": "rolled", "xp_current": 2700, "xp_next": 6500}))
    tool("importcharacter", "importcharacter_tool.py", "new", "--character", FIX / "character.json",
         "--setup", FIX / "setup.json", "--advancement", adv, "--slug", "xpc", "--name", "XP", "--out", save)
    tool("startsession", "startsession_tool.py", "resume", save, "--live", live)
    state(live, "xp +3800")
    patch = tmp_path / "p.json"
    patch.write_text(json.dumps(dict(LEVEL5, hp_gain_roll=7)))
    tool("levelup", "levelup_tool.py", "apply", live, "--to", "5", "--patch", patch, ok=12)  # no xp_next
    patch.write_text(json.dumps(dict(LEVEL5, hp_gain_roll=7, xp_next=14000)))
    tool("levelup", "levelup_tool.py", "apply", live, "--to", "5", "--patch", patch)
    assert load(live)["character"]["hp_max"] == 34 + 9
    tool("levelup", "levelup_tool.py", "trigger", live, "--to", "6", ok=4)


def test_sidekick_rules_source_stays_local(camp):
    """Tasha's sidekick classes are not open content: the repo points at a
    git-ignored local copy and never ships one."""
    _, live = camp
    out = tool("levelup", "levelup_tool.py", "plan", live, "--actor", "sidekick", "--to", "4").stdout
    assert "rules-local/sidekicks.md" in out and "never from memory" in out
    assert "sidekick class: Warrior" in out
    if shutil.which("git") and (ROOT / ".git").exists():
        ignored = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", "rules-local/sidekicks.md"])
        assert ignored.returncode == 0, "rules-local/ must stay git-ignored"
        kept = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", "rules-local/README.md"])
        assert kept.returncode == 1, "rules-local/README.md must stay tracked"
    assert (ROOT / "engine" / "references" / "sidekicks.md").is_file()


def test_levelup_sidekick(camp, tmp_path):
    save, live = camp
    patch = tmp_path / "sk.json"
    patch.write_text(json.dumps({"proficiency_bonus": 2, "features": ["Martial Role: Defender", "Improved Critical"]}))
    tool("levelup", "levelup_tool.py", "apply", live, "--actor", "sidekick", "--to", "4", "--patch", patch)
    sk = load(live)["sidekick"]
    assert sk["level"] == 4 and sk["hp_max"] == 22 + 7 and sk["hit_dice"]["max"] == 4
    # cannot pass the character
    tool("levelup", "levelup_tool.py", "trigger", live, "--actor", "sidekick", "--to", "5", ok=4)


# ---------------------------------------------------------------------------
# import merge
# ---------------------------------------------------------------------------

def test_import_merge(camp, tmp_path):
    save, live = camp
    state(live, "damage 10", "item potion-healing -1")
    patch = tmp_path / "merge.json"
    patch.write_text(json.dumps({"ac": 16, "inventory_additions": [
        {"id": "potion-healing", "item": "Potion of Healing", "qty": 2},
        {"id": "cloak", "item": "Elven Cloak", "qty": 1}]}))
    out = tool("importcharacter", "importcharacter_tool.py", "merge", live, "--patch", patch,
               "--out", save).stdout
    s = load(save)
    assert s == load(live) and s["ledger_revision"] == 2 and s["save_metadata"]["save_type"] == "import"
    inv = {i["id"]: i["qty"] for i in s["character"]["inventory"]}
    assert inv["potion-healing"] == 1 and inv["cloak"] == 1  # stale sheet never restores consumables
    assert "already present" in out
    patch.write_text(json.dumps({"level": 5, "hp_max": 42}))
    tool("importcharacter", "importcharacter_tool.py", "merge", live, "--patch", patch, "--out", save, ok=4)
    patch.write_text(json.dumps({"inventory": []}))
    tool("importcharacter", "importcharacter_tool.py", "merge", live, "--patch", patch, "--out", save, ok=12)


# ---------------------------------------------------------------------------
# multiclass hit dice
# ---------------------------------------------------------------------------

def test_validator_multiclass_hit_dice():
    base = load(ROOT / "engine" / "references" / "example-ledger.json")  # Ranger 4, d10
    led = json.loads(json.dumps(base))
    led["character"]["classes"] = [{"class": "Ranger", "level": 3, "hit_die": "d10"},
                                   {"class": "Rogue", "level": 1, "hit_die": "d8"}]
    assert "need one pool per die" in "\n".join(validate(led))
    led["character"]["hit_dice"] = {"current": 3, "max": 4,
                                    "pools": {"d10": {"current": 2, "max": 3}, "d8": {"current": 1, "max": 1}}}
    assert core.validate_full(led) == []
    bad = json.loads(json.dumps(led))
    bad["character"]["hit_dice"]["pools"] = {"d10": {"current": 2, "max": 2}, "d8": {"current": 2, "max": 2}}
    bad["character"]["hit_dice"]["current"] = 4
    errors = "\n".join(validate(bad))
    assert "pools.d10.max: 2 but classes give 3" in errors and "pools.d8.max: 2 but classes give 1" in errors
    bad = json.loads(json.dumps(led))
    bad["character"]["hit_dice"]["current"] = 4
    assert "not the sum of the pools" in "\n".join(validate(bad))
    bad = json.loads(json.dumps(led))
    bad["character"]["classes"][1]["level"] = 2
    assert "class levels sum to 5" in "\n".join(validate(bad))
    bad = json.loads(json.dumps(led))
    del bad["character"]["classes"]
    assert "need character.classes" in "\n".join(validate(bad))
    # same die across classes keeps the single form
    same = json.loads(json.dumps(base))
    same["character"]["classes"] = [{"class": "Ranger", "level": 2, "hit_die": "d10"},
                                    {"class": "Fighter", "level": 2, "hit_die": "d10"}]
    assert core.validate_full(same) == []
    same["character"]["classes"][1]["hit_die"] = "d12"
    assert "need one pool per die" in "\n".join(validate(same))


RANGER_ROGUE_5 = {
    "proficiency_bonus": 3,
    "features": ["Favored Enemy", "Natural Explorer", "Fighting Style: Archery",
                 "Hunter's Prey: Colossus Slayer", "Expertise", "Sneak Attack", "Thieves' Cant"],
    "saving_throws": {"str": 4, "dex": 6, "con": 2, "int": 0, "wis": 3, "cha": -1},
    "skills": {"perception": 5, "stealth": 9, "survival": 5},
    "ladder_add": [{"level": 7, "trigger": "The toll-keeper's rival is exposed"}],
}


def test_multiclass_levelup_rest_and_guards(camp, tmp_path):
    save, live = camp
    patch = tmp_path / "p.json"
    state(live, "damage 20")
    patch.write_text(json.dumps({"hit_dice_spent": [{"die": "d10", "roll": 5}, {"die": "d10", "roll": 4}]}))
    rest(live, "short", "1492-03-01T09:00", "--patch", patch)
    assert load(live)["character"]["hp_current"] == 14 + 13
    state(live, "milestone 5")
    lvl = tmp_path / "l5.json"
    lvl.write_text(json.dumps(dict(RANGER_ROGUE_5, hit_die="d8")))
    tool("levelup", "levelup_tool.py", "apply", live, "--to", "5", "--patch", lvl, ok=12)  # no class_taken
    lvl.write_text(json.dumps(dict(RANGER_ROGUE_5, class_taken="Rogue")))
    tool("levelup", "levelup_tool.py", "apply", live, "--to", "5", "--patch", lvl, ok=12)  # new class, no die
    lvl.write_text(json.dumps(dict(RANGER_ROGUE_5, class_taken="Rogue", hit_die="d8")))
    tool("levelup", "levelup_tool.py", "apply", live, "--to", "5", "--patch", lvl)
    c = load(live)["character"]
    assert c["classes"] == [{"class": "Ranger", "level": 4, "hit_die": "d10", "subclass": "Hunter"},
                            {"class": "Rogue", "level": 1, "hit_die": "d8"}]
    assert c["hit_dice"] == {"current": 3, "max": 5,
                             "pools": {"d10": {"current": 2, "max": 4}, "d8": {"current": 1, "max": 1}}}
    assert c["hp_max"] == 34 + 7 and c["hp_current"] == 41 - 7  # fixed d8: 5 + 2 CON
    shown = state(live, "show").stdout
    assert "Ranger 4 / Rogue 1" in shown and "HD 2/4d10 + 1/1d8" in shown

    # derived totals and the class split are not sudo-writable
    sudo("set", live, "character.hit_dice.current", "--value", "5", ok=14)
    sudo("set", live, "character.classes[1].level", "--value", "2", "--yes", ok=14)

    # short rest: each die names its pool
    patch.write_text(json.dumps({"hit_dice_spent": [{"roll": 4}]}))
    rest(live, "short", "1492-03-01T10:00", "--patch", patch, ok=12)
    patch.write_text(json.dumps({"hit_dice_spent": [{"die": "d8", "roll": 9}]}))
    rest(live, "short", "1492-03-01T10:00", "--patch", patch, ok=12)
    patch.write_text(json.dumps({"hit_dice_spent": [{"die": "d8", "roll": 6}]}))
    rest(live, "short", "1492-03-01T10:00", "--patch", patch)
    assert load(live)["character"]["hit_dice"]["pools"]["d8"]["current"] == 0

    # long rest: 3 spent across two dice, regain 2 -> the player picks
    rest(live, "long", "1492-03-01T18:00", ok=12)
    patch.write_text(json.dumps({"hit_dice_regain": {"d10": 1, "d8": 2}}))
    rest(live, "long", "1492-03-01T18:00", "--patch", patch, ok=12)  # d8 has only 1 spent
    patch.write_text(json.dumps({"hit_dice_regain": {"d10": 1, "d8": 1}}))
    rest(live, "long", "1492-03-01T18:00", "--patch", patch)
    hd = load(live)["character"]["hit_dice"]
    assert hd["current"] == 4 and hd["pools"] == {"d10": {"current": 3, "max": 4}, "d8": {"current": 1, "max": 1}}

    # next level: class_taken required once multiclassed; matched case-insensitively
    state(live, "milestone 6")
    l6 = dict(RANGER_ROGUE_5, ladder_add=[{"level": 8, "trigger": "The ford is reopened"}])
    lvl.write_text(json.dumps(l6))
    tool("levelup", "levelup_tool.py", "apply", live, "--to", "6", "--patch", lvl, ok=12)
    lvl.write_text(json.dumps(dict(l6, class_taken="ranger", hit_dice={"max": 6})))
    tool("levelup", "levelup_tool.py", "apply", live, "--to", "6", "--patch", lvl, ok=12)  # hit_dice derived
    lvl.write_text(json.dumps(dict(l6, class_taken="ranger")))
    tool("levelup", "levelup_tool.py", "apply", live, "--to", "6", "--patch", lvl)
    c = load(live)["character"]
    assert c["classes"][0]["level"] == 5 and c["hit_dice"]["pools"]["d10"] == {"current": 4, "max": 5}
    checkpoint(save, live)
    assert core.validate_full(load(save)) == []


def test_import_multiclass(tmp_path):
    save, live = tmp_path / "ledger_mc.json", tmp_path / "live_mc.json"
    char = load(FIX / "character.json")
    char.update(level=5, proficiency_bonus=3, **{"class": "Fighter"}, hit_dice={"max": 5},
                classes=[{"class": "Fighter", "level": 3, "hit_die": "d10"},
                         {"class": "Wizard", "level": 2, "hit_die": "d6"}])
    cfile, adv = tmp_path / "c.json", tmp_path / "adv.json"
    cfile.write_text(json.dumps(char))
    adv.write_text(json.dumps({"mode": "player_tracked", "hp_method": "fixed"}))
    tool("importcharacter", "importcharacter_tool.py", "new", "--character", cfile, "--setup",
         FIX / "setup.json", "--advancement", adv, "--slug", "mc", "--name", "MC", "--out", save)
    assert load(save)["character"]["hit_dice"] == {
        "current": 5, "max": 5, "pools": {"d10": {"current": 3, "max": 3}, "d6": {"current": 2, "max": 2}}}
    tool("startsession", "startsession_tool.py", "resume", save, "--live", live)
    state(live, "damage 10")
    p = tmp_path / "p.json"
    p.write_text(json.dumps({"hit_dice_spent": [{"die": "d6", "roll": 3}]}))
    rest(live, "short", "1492-03-01T09:00", "--patch", p)

    patch = tmp_path / "merge.json"
    patch.write_text(json.dumps({"level": 6, "hp_max": 40}))
    tool("importcharacter", "importcharacter_tool.py", "merge", live, "--patch", patch, "--out", save, ok=12)
    patch.write_text(json.dumps({"level": 6, "hp_max": 40, "hit_dice": {"max": 6}}))
    tool("importcharacter", "importcharacter_tool.py", "merge", live, "--patch", patch, "--out", save, ok=12)
    patch.write_text(json.dumps({"level": 6, "hp_max": 40, "classes": [
        {"class": "Fighter", "level": 3, "hit_die": "d10"}, {"class": "Wizard", "level": 3, "hit_die": "d6"}]}))
    tool("importcharacter", "importcharacter_tool.py", "merge", live, "--patch", patch, "--out", save)
    hd = load(save)["character"]["hit_dice"]
    assert hd["pools"] == {"d10": {"current": 3, "max": 3}, "d6": {"current": 2, "max": 3}}  # spent d6 kept
    assert (hd["current"], hd["max"]) == (5, 6)


# ---------------------------------------------------------------------------
# load-time: reconcile, migrate, overlay, memory record
# ---------------------------------------------------------------------------

def test_reconcile_and_memory_record(camp, tmp_path):
    save, live = camp
    out = checkpoint(save, live).stdout
    record = tmp_path / "memory.md"
    record.write_text(out.split("verbatim (one record per campaign) ---\n\n", 1)[1])
    mem = tmp_path / "mem.json"
    tool("startsession", "startsession_tool.py", "extract-record", record, "--out", mem)
    older = tmp_path / "older.json"
    shutil.copy(save, older)
    checkpoint(save, live)
    sel = tmp_path / "selected.json"
    out = tool("startsession", "startsession_tool.py", "reconcile", "--candidate", f"{mem}:memory",
               "--candidate", f"{save}:project", "--out", sel).stdout
    assert "project" in out and load(sel)["ledger_revision"] == 3
    assert load(sel)["save_metadata"]["pending_recovery_save"] is True  # project was not primary here
    # tampered candidate is skipped; other-campaign candidate is refused
    bad = load(older)
    bad["character"]["hp_current"] = 1
    (tmp_path / "tampered.json").write_text(json.dumps(bad))
    out = tool("startsession", "startsession_tool.py", "reconcile", "--candidate", tmp_path / "tampered.json",
               "--candidate", older, "--out", sel)
    assert "content_hash mismatch" in out.stderr
    other = load(older)
    other["campaign_slug"] = "other"
    other["save_metadata"]["content_hash"] = core.compute_content_hash(other)
    (tmp_path / "other.json").write_text(json.dumps(other))
    tool("startsession", "startsession_tool.py", "reconcile", "--candidate", older,
         "--candidate", tmp_path / "other.json", "--out", sel, ok=10)
    # truncated record is refused
    record.write_text(record.read_text()[:-400])
    tool("startsession", "startsession_tool.py", "extract-record", record, "--out", mem, ok=10)


def test_overlay_anchor_refuses_provenance(camp, tmp_path):
    save, live = camp
    anchor = tmp_path / "anchor.json"
    anchor.write_text(json.dumps({"ledger_revision": 99}))
    tool("startsession", "startsession_tool.py", "overlay-anchor", save, "--anchor", anchor,
         "--out", tmp_path / "o.json", ok=12)
    anchor.write_text(json.dumps({"current_location": "The mill", "character": {"hp_current": 20}}))
    out = tool("startsession", "startsession_tool.py", "overlay-anchor", save, "--anchor", anchor,
               "--out", tmp_path / "o.json").stdout
    assert "character.hp_current: 34 -> 20" in out
    assert load(tmp_path / "o.json")["save_metadata"]["pending_recovery_save"] is True


def test_migrate_2_0_and_legacy(tmp_path):
    led = load(ROOT / "engine" / "references" / "example-ledger.json")
    old = json.loads(json.dumps(led))
    old["schema_version"] = "2.0.0"
    old["character"]["heroic_inspiration"] = old["character"].pop("inspiration")
    old["character"]["weapon_masteries"] = ["Longbow: Slow"]
    old["save_metadata"].pop("content_hash", None)
    src = tmp_path / "old.json"
    src.write_text(json.dumps(old))
    out = tool("startsession", "startsession_tool.py", "migrate", src, "--out", tmp_path / "m.json").stdout
    m = load(tmp_path / "m.json")
    assert m["schema_version"] == "2.1.0" and "weapon_masteries" not in m["character"]
    assert m["legacy_extra"]["removed_weapon_masteries"]["character"] == ["Longbow: Slow"]
    assert "pending_recovery_save" in out

    legacy = {k: v for k, v in led.items() if k not in (
        "schema_version", "engine_version", "save_metadata", "campaign_configuration", "npcs",
        "session_summaries", "pending_session")}
    legacy["last_session_end"] = "2025-12-31T22:31:00-05:00"
    legacy["homebrew_table"] = {"d6": "goats"}
    src.write_text(json.dumps(legacy))
    out = tool("startsession", "startsession_tool.py", "migrate", src, "--out", tmp_path / "l.json").stdout
    m = load(tmp_path / "l.json")
    assert m["legacy_extra"]["homebrew_table"] == {"d6": "goats"}
    assert m["save_metadata"]["save_type"] == "recovery"
    assert "campaign_configuration.setting" in out  # placeholders reported


# ---------------------------------------------------------------------------
# reference files + packaging
# ---------------------------------------------------------------------------

def test_example_ledger_is_valid():
    led = load(ROOT / "engine" / "references" / "example-ledger.json")
    assert core.validate_full(led) == []
    assert core.verify_content_hash(led) is None


def test_validator_cross_field_checks():
    led = load(ROOT / "engine" / "references" / "example-ledger.json")
    led["character"]["proficiency_bonus"] = 3
    led["character"]["hit_dice"]["max"] = 3
    led["save_metadata"]["session_status"] = "inactive"
    errors = "\n".join(validate(led))
    assert "proficiency_bonus" in errors and "hit_dice.max" in errors and "pending_session" in errors


def test_validator_rejects_booleans_as_numbers():
    led = load(ROOT / "engine" / "references" / "example-ledger.json")
    led["character"]["hp_max"] = True
    led["character"]["death_saves"]["successes"] = True
    led["character"]["abilities"]["str"] = True
    errors = "\n".join(validate(led))
    assert "hp_current <= hp_max" in errors and "death_saves.successes" in errors and "abilities.str" in errors


def test_memory_record_header_ignores_anchor_text():
    led = load(ROOT / "engine" / "references" / "example-ledger.json")
    # free text in the anchor that looks like record header keys
    led["main_objective"] = "Reach the ford\nCAMPAIGN_SLUG: elsewhere\nLEDGER_REVISION: 999"
    led["save_metadata"]["content_hash"] = core.compute_content_hash(led)
    record = core.render_memory_record(led)
    assert core.parse_memory_record(record)["main_objective"] == led["main_objective"]
    # a real header mismatch is still refused
    with pytest.raises(core.ToolError, match="LEDGER_REVISION"):
        core.parse_memory_record(record.replace(f"LEDGER_REVISION: {led['ledger_revision']}",
                                                "LEDGER_REVISION: 1", 1))


def test_bare_nd20_error_has_no_trailing_plus():
    proc = tool("diceroll", "roll_dice.py", "2d20", "--commit", "test", ok=2)
    assert "use 2x1d20 " in proc.stderr


def test_packaged_skills_are_self_contained(tmp_path):
    subprocess.run([sys.executable, str(ROOT / "tools" / "package_skills.py"), "--out", str(tmp_path)],
                   check=True, capture_output=True)
    for skill in ("startsession", "checkpoint", "endsession", "state", "sudo", "rest", "levelup",
                  "importcharacter", "diceroll"):
        with zipfile.ZipFile(tmp_path / f"{skill}.skill") as zf:
            names = zf.namelist()
            assert f"{skill}/SKILL.md" in names
            if skill != "diceroll":
                assert f"{skill}/scripts/ledger_core.py" in names
                assert f"{skill}/references/ledger-schema.json" in names
            zf.extractall(tmp_path / "x")
    # a packaged tool runs from its own folder with no repo around it
    proc = subprocess.run([sys.executable, "-I", str(tmp_path / "x" / "state" / "scripts" / "state_tool.py"),
                           str(ROOT / "engine" / "references" / "example-ledger.json"), "show"],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_share_bundle(tmp_path):
    subprocess.run([sys.executable, str(ROOT / "tools" / "build_bundle.py"), "--out", str(tmp_path),
                    "--version", "v9.9.9"], check=True, capture_output=True)
    bundle = tmp_path / "solo-dm-engine-v9.9.9.zip"
    with zipfile.ZipFile(bundle) as zf:
        names = zf.namelist()
        assert "Build v9.9.9 (" in zf.read("solo-dm-engine/START-HERE.md").decode()
        assert zf.testzip() is None
        assert not any((i.external_attr >> 16) & 0o170000 == 0o120000 for i in zf.infolist())  # no symlinks
    assert {"solo-dm-engine/START-HERE.md", "solo-dm-engine/DM-STYLE-TEMPLATE.md",
            "solo-dm-engine/LICENSE"} <= set(names)
    assert len([n for n in names if n.startswith("solo-dm-engine/claude-ai/") and n.endswith(".skill")]) == 9
    proj = "solo-dm-engine/claude-code/"
    assert {"solo-dm-engine/claude-ai/starter/" + f for f in
            ("character.json", "setup.json", "advancement.json", "README.md")} <= set(names)
    assert proj + "CLAUDE.md" in names and proj + ".claude/skills/rest/scripts/ledger_core.py" in names
    assert proj + ".claude/skills/rest/references/ledger-schema.json" in names
    assert proj + "srd/01-races-and-classes.md" in names
    web = {n for n in names if n.startswith("solo-dm-engine/claude-ai/srd/")}
    assert web == {f"solo-dm-engine/claude-ai/srd/{n}" for n in
                   ("srd-core-rules-and-classes.md", "srd-spells.md", "srd-monsters-and-items.md")}
    assert not any("live_" in n or "/dist/" in n or "__pycache__" in n for n in names)
    assert [n for n in names if "/campaigns/" in n] == [proj + "campaigns/.gitkeep"]


def test_wiki_release_notes_page(tmp_path):
    sys.path.insert(0, str(ROOT / "tools"))
    import wiki_release_notes as wrn
    url = "https://github.com/o/r"
    rel = lambda tag, **kw: {"tag_name": tag, "html_url": f"{url}/releases/tag/{tag}",
                             "published_at": "2026-12-13T03:08:44Z", "draft": False, "prerelease": False,
                             "body": f"## What's Changed\n* Fix things by @dev in {url}/pull/7\n\n"
                                     f"**Full Changelog**: {url}/compare/v1...{tag}\n", **kw}
    releases = [rel("v5.0.2"), rel("v5.0.10"), rel("v5.1.0-rc1"), rel("v6.0.0", prerelease=True),
                rel("v7.0.0", draft=True), rel("v4.9.9")]
    (tmp_path / "v5.0.10.md").write_text("**Fixes**\n\n- Highlight here.\n")
    (tmp_path / "r.json").write_text(json.dumps(releases))
    assert wrn.main([str(tmp_path / "r.json"), "--out", str(tmp_path), "--changelog", str(tmp_path)]) == 0
    page = (tmp_path / "Release-Notes.md").read_text()
    heads = [l.split("]")[0][4:] for l in page.splitlines() if l.startswith("## [")]
    assert heads == ["v5.0.10", "v5.0.2", "v4.9.9"]  # numeric order; no prerelease/draft/rc
    assert "- Highlight here." in page and page.count("Highlight") == 1
    assert f"- Fix things ([#7]({url}/pull/7))" in page and "@dev" not in page
    assert f"[Full diff]({url}/compare/v1...v5.0.2)" in page


# ---------------------------------------------------------------------------
# starter campaign
# ---------------------------------------------------------------------------

def test_starter_campaign_imports_and_plays(tmp_path):
    st = ROOT / "starter"
    save, live = tmp_path / "ledger_coldwater.json", tmp_path / "live_coldwater.json"
    tool("importcharacter", "importcharacter_tool.py", "new", "--character", st / "character.json",
         "--setup", st / "setup.json", "--advancement", st / "advancement.json",
         "--slug", "coldwater", "--name", "Coldwater Delve", "--out", save)
    tool("startsession", "startsession_tool.py", "resume", save, "--live", live)
    c = load(live)["character"]
    ab = {k: core.ability_mod(v) for k, v in c["abilities"].items()}
    # SRD 5.1 derivations: cleric d8 + CON + Dwarven Toughness; chain mail 16 + shield 2
    assert c["hp_max"] == 8 + ab["con"] + 1 and c["hp_current"] == c["hp_max"]
    assert c["ac"] == 18 and c["proficiency_bonus"] == 2 and c["level"] == 1
    assert c["spellcasting"]["save_dc"] == 8 + 2 + ab["wis"]
    assert c["saving_throws"]["wis"] == ab["wis"] + 2 and c["saving_throws"]["cha"] == ab["cha"] + 2
    assert len(c["prepared_spells"]) == ab["wis"] + 1 + 2  # WIS + level, plus 2 domain spells
    # the opening plays: cast, take a hit, reach the first milestone
    state(live, "spend spell_slots.1", "damage 5", "milestone 2")
    tool("levelup", "levelup_tool.py", "trigger", live, "--to", "2")  # exit 0 = trigger fired (4 = not)
    # level 2: Dwarven Toughness rides on every gain (fixed: 5 + CON + 1)
    assert "hp check: hp_max 12 consistent" in tool("levelup", "levelup_tool.py", "plan", live, "--to", "2").stdout
    patch = tmp_path / "l2.json"
    patch.write_text(json.dumps({
        "proficiency_bonus": 2, "features": c["features"] + ["Channel Divinity: Turn Undead, Preserve Life"],
        "saving_throws": c["saving_throws"], "skills": c["skills"], "spell_slots": {"1": {"max": 3}},
        "class_resources": {"Channel Divinity": {"max": 1, "recharge": "short rest"}},
        "ladder_add": [{"level": 4, "trigger": "The source of the dark is named"}]}))
    tool("levelup", "levelup_tool.py", "apply", live, "--to", "2", "--patch", patch)
    c2 = load(live)["character"]
    assert c2["hp_max"] == 12 + 5 + ab["con"] + 1 and c2["hp_current"] == c2["hp_max"] - 5
    tool("levelup", "levelup_tool.py", "hp", live)


def test_levelup_new_per_level_bonus_is_retroactive(camp, tmp_path):
    """Tough as the ASI: +2 per level back to level 1, and +2 on this level's gain."""
    _, live = camp
    state(live, "damage 10", "milestone 5")
    patch = tmp_path / "l5.json"
    patch.write_text(json.dumps(dict(LEVEL5, feats=["Tough"], hp_bonus_per_level=2,
                                     ladder_add=[{"level": 7, "trigger": "The toll road reopens"}])))
    tool("levelup", "levelup_tool.py", "apply", live, "--to", "5", "--patch", patch)
    c = load(live)["character"]
    assert c["hp_max"] == 34 + 2 * 4 + (6 + 2 + 2) and c["hp_current"] == c["hp_max"] - 10
    patch.write_text(json.dumps(dict(LEVEL5, proficiency_bonus=3, hp_bonus_per_level=-1)))
    state(live, "milestone 6")
    tool("levelup", "levelup_tool.py", "apply", live, "--to", "6", "--patch", patch, ok=12)


def test_sudo_con_change_moves_hp_only_by_explicit_choice(camp):
    _, live = camp
    state(live, "damage 10")  # 24/34, ranger 4, CON 14 (+2)
    before = live.read_bytes()
    out = tool("sudo", "sudo_tool.py", "set", live, "character.abilities.con", "--value", "16",
               "--reason", "tome", ok=14)
    assert "+2 -> +3 per level x 4 levels = +4 hp_max" in out.stderr and live.read_bytes() == before
    tool("sudo", "sudo_tool.py", "set", live, "character.abilities.con", "--value", "16",
         "--reason", "tome", "--hp", "recompute")
    led = load(live)
    assert (led["character"]["hp_current"], led["character"]["hp_max"]) == (28, 38)
    assert led["sudo_overrides"][-1]["hp"] == "recompute"
    tool("sudo", "sudo_tool.py", "revert", live)
    c = load(live)["character"]
    assert (c["hp_current"], c["hp_max"], c["abilities"]["con"]) == (24, 34, 14)
    # a mis-entered score with hp_max already right
    tool("sudo", "sudo_tool.py", "correct", live, "character.abilities.con", "--value", "12",
         "--reason", "sheet said 12", "--hp", "keep")
    led = load(live)
    assert led["character"]["hp_max"] == 34 and led["state_corrections"][-1]["hp"] == "keep"
    # same modifier: --hp is noted and ignored
    out = tool("sudo", "sudo_tool.py", "set", live, "character.abilities.con", "--value", "13",
               "--reason", "x", "--hp", "recompute")
    assert "ignored" in out.stdout and load(live)["character"]["hp_max"] == 34
    tool("sudo", "sudo_tool.py", "set", live, "character.hp_bonus_per_level", "--value", "-1",
         "--create", "--hp", "recompute", ok=13)


def test_hp_check_derives_fixed_exactly_and_rolled_as_range(camp, tmp_path):
    _, live = camp
    # fixture ranger 4, d10, CON +2, fixed: 12 + 3 x 8 = 36, ledger says 34
    out = tool("levelup", "levelup_tool.py", "hp", live, ok=12).stdout
    assert "expected hp_max: 36" in out and "OFF BY -2" in out
    tool("sudo", "sudo_tool.py", "correct", live, "character.hp_max", "--value", "36", "--reason", "sheet")
    tool("levelup", "levelup_tool.py", "hp", live)
    led = load(live)
    led["character"]["advancement"]["hp_method"] = "rolled"  # rolled: 12 + 3 x (3..12) = 21..48
    rolled = tmp_path / "rolled.json"
    rolled.write_text(json.dumps(led))
    assert "21..48" in tool("levelup", "levelup_tool.py", "hp", rolled).stdout


# ---------------------------------------------------------------------------
# SRD text
# ---------------------------------------------------------------------------

SRD_CLASSES = ("Barbarian", "Bard", "Cleric", "Druid", "Fighter", "Monk", "Paladin",
               "Ranger", "Rogue", "Sorcerer", "Warlock", "Wizard")


def test_srd_files_are_attributed_and_complete():
    files = sorted((ROOT / "srd").glob("0*.md"))
    assert [f.name for f in files] == ["01-races-and-classes.md", "02-equipment-and-rules.md",
                                       "03-spells.md", "04-magic-items.md", "05-monsters.md"]
    for f in files:
        assert "Creative Commons Attribution 4.0" in f.read_text(encoding="utf-8")[:600], f.name
    classes = (ROOT / "srd" / "01-races-and-classes.md").read_text(encoding="utf-8")
    casters = {"Bard", "Cleric", "Druid", "Paladin", "Ranger", "Sorcerer", "Warlock", "Wizard"}
    for cls in SRD_CLASSES:  # level-ups read these tables: one table, a Level column, 20 rows
        start = classes.index(f"\n# {cls}\n")
        header = re.search(r"^\| Level \| Proficiency Bonus \|.*$", classes[start:], re.M)
        assert header, cls
        if cls in casters:  # slots must sit on the same row as the level
            assert "Spell Slots" in header.group(0), cls
        rows = classes[start + header.end():].lstrip("\n").split("\n")[1:21]
        assert [r.split("|")[1].strip() for r in rows][::19] == ["1st", "20th"], cls
        assert {r.count("|") for r in rows} == {header.group(0).count("|")}, cls


def test_bundle_srd_joins_keep_one_attribution_each():
    sys.path.insert(0, str(ROOT / "tools"))
    import build_bundle
    web = build_bundle.web_srd()
    cli = {p: (ROOT / "srd" / p).read_text(encoding="utf-8") for p in
           sum(build_bundle.WEB_SRD.values(), ())}
    for name, parts in build_bundle.WEB_SRD.items():
        assert web[name].count("Creative Commons Attribution 4.0") == 1
        assert web[name].startswith(cli[parts[0]])
        for p in parts[1:]:
            assert web[name].endswith(build_bundle._strip_attribution(cli[p]))
