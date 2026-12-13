#!/usr/bin/env python3
"""Build one shareable zip: claude.ai uploads + a ready-to-open Claude Code project.

  python3 tools/build_bundle.py [--out dist]

  solo-dm-engine/
    START-HERE.md        quickstart for both paths (tools/bundle-readme.md)
    claude-ai/*.skill    one upload per skill (same as package_skills.py)
    claude-code/         the tracked repo, symlinks replaced by real files

Only git-tracked files go in, so live files, saves, dist/ and caches never ship.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import zipfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import package_skills  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TOP = "solo-dm-engine"


def tracked_files() -> list[str]:
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True)
    return sorted(p for p in out.stdout.decode().split("\0") if p)


def version() -> str:
    sha = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
                         capture_output=True, text=True, check=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "--untracked-files=no"],
                           capture_output=True, text=True, check=True).stdout.strip()
    return f"{date.today():%Y%m%d}-{sha}" + ("-dirty" if dirty else "")


def add_tree(zf: zipfile.ZipFile, rel: str, arc_root: str) -> int:
    """Add one tracked path; a symlink is stored as the file(s) it points to."""
    src = ROOT / rel
    real = src.resolve()
    if real.is_dir():
        count = 0
        for dirpath, dirnames, filenames in os.walk(real):
            dirnames[:] = sorted(d for d in dirnames if d not in package_skills.SKIP_DIRS)
            for name in sorted(filenames):
                path = Path(dirpath) / name
                zf.write(path, f"{arc_root}/{rel}/{path.relative_to(real).as_posix()}")
                count += 1
        return count
    zf.write(real, f"{arc_root}/{rel}")
    return 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(ROOT / "dist"))
    args = ap.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    ver = version()
    target = out_dir / f"{TOP}-{ver}.zip"

    with tempfile.TemporaryDirectory() as tmp, \
            zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        readme = (ROOT / "tools" / "bundle-readme.md").read_text(encoding="utf-8")
        zf.writestr(f"{TOP}/START-HERE.md", readme.replace("{VERSION}", ver))
        skills = sorted(p for p in package_skills.SKILLS.iterdir() if (p / "SKILL.md").exists())
        for skill in skills:
            built = package_skills.package(skill, Path(tmp))
            zf.write(built, f"{TOP}/claude-ai/{built.name}")
        count = sum(add_tree(zf, rel, f"{TOP}/claude-code") for rel in tracked_files())
    print(f"\n{target}: {len(skills)} skills + {count} project files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
