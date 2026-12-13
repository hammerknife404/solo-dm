#!/usr/bin/env python3
"""Parse and execute D&D dice notation with OS-backed randomness.

The ONLY source of randomness in the Solo DM Engine. Stateless: it never reads
or writes a ledger. --out FILE writes the full JSON result to a file (for
`state_tool.py LIVE 'pool-add ID --roll FILE'`, so blind-pool values travel
file-to-file and are never retyped); with --secret, pool values are then not
echoed to stdout.
"""

from __future__ import annotations

import argparse
import json
import re
import secrets
import sys
import uuid
from datetime import datetime, timezone
from typing import Any

RNG = secrets.SystemRandom()
DICE_RE = re.compile(
    r"^(?P<count>\d*)d(?P<sides>\d+|%)(?P<keep>k[hl]\d+)?(?P<mod>[+-]\d+)?$",
    re.IGNORECASE,
)
REPEAT_RE = re.compile(r"^(?P<repeat>\d+)x(?P<body>.+)$", re.IGNORECASE)
MAX_DICE_PER_GROUP = 1000
MAX_TOTAL_DICE = 5000
MAX_REPEAT = 100
MAX_SIDES = 1_000_000


class NotationError(ValueError):
    pass


def parse_die(expr: str) -> dict[str, Any]:
    match = DICE_RE.fullmatch(expr.strip())
    if not match:
        raise NotationError(f"invalid dice expression: {expr!r}")
    count = int(match.group("count") or 1)
    sides_text = match.group("sides")
    sides = 100 if sides_text == "%" else int(sides_text)
    keep_text = match.group("keep")
    modifier = int(match.group("mod") or 0)
    if not 1 <= count <= MAX_DICE_PER_GROUP:
        raise NotationError(f"dice count must be 1..{MAX_DICE_PER_GROUP}")
    if not 2 <= sides <= MAX_SIDES:
        raise NotationError(f"die sides must be 2..{MAX_SIDES}")
    keep_mode = None
    keep_count = None
    if keep_text:
        keep_mode = keep_text[:2].lower()
        keep_count = int(keep_text[2:])
        if not 1 <= keep_count <= count:
            raise NotationError("keep count must be between 1 and dice count")
    return {
        "count": count,
        "sides": sides,
        "modifier": modifier,
        "keep_mode": keep_mode,
        "keep_count": keep_count,
        "source": expr.strip(),
    }


def roll_die_group(spec: dict[str, Any], mode: str | None = None, critical: bool = False) -> dict[str, Any]:
    count = spec["count"] * (2 if critical else 1)
    sides = spec["sides"]
    if mode in {"adv", "dis"}:
        if spec["count"] != 1 or sides != 20 or spec["keep_mode"] is not None or critical:
            raise NotationError("adv/dis requires an ordinary 1d20 expression")
        rolls = [RNG.randint(1, 20), RNG.randint(1, 20)]
        kept = max(rolls) if mode == "adv" else min(rolls)
        kept_values = [kept]
        dropped = [rolls[0] if rolls[1] == kept else rolls[1]]
    else:
        rolls = [RNG.randint(1, sides) for _ in range(count)]
        if spec["keep_mode"]:
            keep_count = spec["keep_count"]
            reverse = spec["keep_mode"] == "kh"
            indexed = list(enumerate(rolls))
            chosen_indices = {i for i, _ in sorted(indexed, key=lambda x: x[1], reverse=reverse)[:keep_count]}
            kept_values = [v for i, v in indexed if i in chosen_indices]
            dropped = [v for i, v in indexed if i not in chosen_indices]
        else:
            kept_values = list(rolls)
            dropped = []
    total = sum(kept_values) + spec["modifier"]
    natural = None
    if sides == 20 and len(kept_values) == 1 and kept_values[0] in {1, 20}:
        natural = kept_values[0]
    return {
        "notation": spec["source"],
        "critical": critical,
        "mode": mode,
        "rolls": rolls,
        "kept": kept_values,
        "dropped": dropped,
        "modifier": spec["modifier"],
        "total": total,
        "natural": natural,
    }


def parse_group(raw_group: str) -> dict[str, Any]:
    text = raw_group.strip()
    if not text:
        raise NotationError("empty group")

    if text.lower().startswith("pool "):
        spec = parse_die(text[5:].strip())
        if spec["sides"] != 20 or spec["modifier"] != 0 or spec["keep_mode"] is not None:
            raise NotationError("blind pools must use unmodified Nd20")
        values = [RNG.randint(1, 20) for _ in range(spec["count"])]
        return {
            "kind": "pool",
            "pool_id": f"pool-{uuid.uuid4().hex[:12]}",
            "notation": text,
            "values": values,
            "next_index": 0,
        }

    critical = False
    if text.lower().startswith("crit "):
        critical = True
        text = text[5:].strip()

    repeat = 1
    repeat_match = REPEAT_RE.fullmatch(text)
    if repeat_match:
        repeat = int(repeat_match.group("repeat"))
        text = repeat_match.group("body").strip()
        if not 1 <= repeat <= MAX_REPEAT:
            raise NotationError(f"repeat count must be 1..{MAX_REPEAT}")

    mode = None
    lowered = text.lower()
    for suffix in (" advantage", " disadvantage", " adv", " dis"):
        if lowered.endswith(suffix):
            mode = "adv" if suffix.strip() in {"adv", "advantage"} else "dis"
            text = text[: -len(suffix)].strip()
            break

    spec = parse_die(text)
    if spec["sides"] == 20 and spec["count"] > 1 and spec["keep_mode"] is None and mode is None:
        mod_s = f"{spec['modifier']:+d}" if spec["modifier"] else ""
        raise NotationError(
            f"bare {spec['count']}d20 with no keep-mode or adv/dis is not a valid 5e construct "
            f"(it silently sums independent d20s into one total and hides natural 20s); "
            f"use {spec['count']}x1d20{mod_s} "
            "for independent rolls, or add khN/klN if a keep-best mechanic is actually intended"
        )
    if spec["count"] * repeat * (2 if critical else 1) > MAX_TOTAL_DICE:
        raise NotationError(f"group exceeds total dice limit {MAX_TOTAL_DICE}")
    results = [roll_die_group(spec, mode=mode, critical=critical) for _ in range(repeat)]
    return {"kind": "roll", "repeat": repeat, "results": results}


def format_roll(result: dict[str, Any]) -> str:
    source = result["notation"]
    if result["critical"]:
        source = f"crit {source}"
    if result["mode"]:
        source = f"{source} ({'advantage' if result['mode'] == 'adv' else 'disadvantage'})"
    rolls = ", ".join(str(v) for v in result["rolls"])
    kept = ", ".join(str(v) for v in result["kept"])
    dropped = f"; dropped [{', '.join(str(v) for v in result['dropped'])}]" if result["dropped"] else ""
    modifier = result["modifier"]
    mod_text = f" {modifier:+d}" if modifier else ""
    natural = f"; natural {result['natural']}" if result["natural"] else ""
    if result["mode"] or result["dropped"]:
        return f"{source} -> rolled [{rolls}]; kept [{kept}]{dropped}{mod_text} = {result['total']}{natural}"
    return f"{source} -> [{rolls}]{mod_text} = {result['total']}{natural}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notation", help="Comma-separated dice notation")
    parser.add_argument("--commit", required=True, help="Precommitted DC, AC, threshold, or purpose")
    parser.add_argument("--label", default=None)
    parser.add_argument("--secret", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", default=None, help="also write the JSON result to this file")
    args = parser.parse_args()

    if not args.commit.strip():
        print("ERROR: --commit must be a nonempty precommitted DC, AC, threshold, "
              "or purpose. An empty string satisfies argparse's required=True "
              "syntactically but defeats the actual requirement: commit before "
              "rolling, not after.", file=sys.stderr)
        return 2

    try:
        groups = [parse_group(part) for part in args.notation.split(",")]
    except NotationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    output = {
        "roll_id": f"roll-{uuid.uuid4().hex[:12]}",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "commit": args.commit,
        "label": args.label,
        "secret": args.secret,
        "groups": groups,
    }

    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(output, handle, indent=2)
            handle.write("\n")
        print(f"result written to {args.out}")

    if args.json and not (args.out and args.secret):
        print(json.dumps(output, indent=2))
        return 0

    print(f"roll_id={output['roll_id']}")
    print(f"commit={args.commit}")
    for group in groups:
        if group["kind"] == "pool":
            shown = "<withheld>" if (args.secret and args.out) else group["values"]
            print(f"{group['notation']} -> pool_id={group['pool_id']} values={shown} next_index=0")
            continue
        if args.secret and args.out:
            print(f"{group['results'][0]['notation']} -> <withheld; see {args.out}>")
            continue
        for result in group["results"]:
            print(format_roll(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
