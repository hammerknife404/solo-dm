#!/usr/bin/env python3
"""Build self-contained .skill uploads for claude.ai from .claude/skills/.

In the repo, every skill reaches the shared engine (engine/lib, engine/references)
through symlinks. A .skill zip cannot carry symlinks, so this script copies the
real files in. Edit engine/ once, re-run this, re-upload the zips.

  python3 tools/package_skills.py [--out dist] [skill ...]
"""

from __future__ import annotations

import argparse
import os
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / ".claude" / "skills"
SKIP_DIRS = {"__pycache__", ".pytest_cache"}


def package(skill_dir: Path, out_dir: Path) -> Path:
    target = out_dir / f"{skill_dir.name}.skill"
    count = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for dirpath, dirnames, filenames in os.walk(skill_dir, followlinks=True):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for name in sorted(filenames):
                if name.endswith((".pyc", ".tmp")):
                    continue
                path = Path(dirpath) / name
                arc = Path(skill_dir.name) / path.relative_to(skill_dir)
                zf.write(path.resolve(), arc.as_posix())  # resolve: store file content, not the link
                count += 1
    print(f"{target.relative_to(out_dir.parent) if out_dir.parent in target.parents else target}: {count} files")
    return target


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("skills", nargs="*", help="skill names (default: all)")
    ap.add_argument("--out", default=str(ROOT / "dist"))
    args = ap.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    names = args.skills or sorted(p.name for p in SKILLS.iterdir() if (p / "SKILL.md").exists())
    for name in names:
        if not (SKILLS / name / "SKILL.md").exists():
            print(f"no such skill: {name}", file=sys.stderr)
            return 10
        package(SKILLS / name, out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
