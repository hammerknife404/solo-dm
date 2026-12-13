#!/usr/bin/env python3
"""Build one shareable zip: claude.ai uploads + a ready-to-open Claude Code project.

  python3 tools/build_bundle.py [--out dist] [--version vX.Y.Z]

  solo-dm-engine/
    START-HERE.md        quickstart for both paths (tools/bundle-readme.md)
    DM-STYLE-TEMPLATE.md starter DM voice/tone/challenge notes to copy and edit
    claude-ai/starter/   ready-to-play level 1 campaign files + README hook (from starter/)
    LICENSE              MIT
    claude-ai/*.skill    one upload per skill (same as package_skills.py)
    claude-code/         the tracked repo, symlinks replaced by real files

Only git-tracked files go in (outside git: the tree minus .gitignore'd
kinds), and never campaigns/ -- your own saves stay out of a shared bundle.
"""

from __future__ import annotations

import argparse
import os
import re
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


SKIP_TOP = {".git", "dist"}
KEEP_IN_CAMPAIGNS = {"campaigns/.gitkeep"}


def _git(*args: str) -> str | None:
    try:
        proc = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)
    except FileNotFoundError:
        return None
    return proc.stdout if proc.returncode == 0 else None


def _shippable(rel: str) -> bool:
    if rel.startswith("campaigns/") and rel not in KEEP_IN_CAMPAIGNS:
        return False  # saves, live files, memory records: never in a shared bundle
    parts = rel.split("/")
    return (parts[0] not in SKIP_TOP and not set(parts) & package_skills.SKIP_DIRS
            and not rel.endswith((".pyc", ".tmp")))


def project_files() -> list[str]:
    listed = _git("ls-files", "-z")
    if listed is not None and _git("rev-parse", "HEAD") is not None:
        files = [p for p in listed.split("\0") if p]
    else:  # not a git checkout (e.g. an unzipped bundle)
        files = []
        for dirpath, dirnames, filenames in os.walk(ROOT):
            rel_dir = Path(dirpath).relative_to(ROOT)
            for d in list(dirnames):
                if (ROOT / rel_dir / d).is_symlink():  # a linked dir is one entry, like git
                    dirnames.remove(d)
                    files.append((rel_dir / d).as_posix())
            files += [(rel_dir / f).as_posix() for f in filenames]
    return sorted(f for f in files if _shippable(f))


def version() -> str:
    sha = (_git("rev-parse", "--short", "HEAD") or "").strip()
    if not sha:
        return f"{date.today():%Y%m%d}-local"
    dirty = (_git("status", "--porcelain", "--untracked-files=no") or "").strip()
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
    ap.add_argument("--version", help="release tag (vX.Y.Z): names the zip and the START-HERE build line")
    args = ap.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    build = version()
    if args.version and not re.fullmatch(r"v\d+\.\d+\.\d+", args.version):
        print(f"--version must look like v5.1.0, got {args.version!r}", file=sys.stderr)
        return 10
    ver = f"{args.version} ({build})" if args.version else build
    target = out_dir / f"{TOP}-{args.version or build}.zip"

    with tempfile.TemporaryDirectory() as tmp, \
            zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        readme = (ROOT / "tools" / "bundle-readme.md").read_text(encoding="utf-8")
        zf.writestr(f"{TOP}/START-HERE.md", readme.replace("{VERSION}", ver))
        starters = sorted((ROOT / "starter").glob("*.json")) + [ROOT / "starter" / "README.md"]
        for starter in starters:  # claude.ai has no repo; README carries the hook
            zf.write(starter, f"{TOP}/claude-ai/starter/{starter.name}")
        for top_file in ("DM-STYLE-TEMPLATE.md", "LICENSE"):
            zf.write(ROOT / top_file, f"{TOP}/{top_file}")
        skills = sorted(p for p in package_skills.SKILLS.iterdir() if (p / "SKILL.md").exists())
        for skill in skills:
            built = package_skills.package(skill, Path(tmp))
            zf.write(built, f"{TOP}/claude-ai/{built.name}")
        count = sum(add_tree(zf, rel, f"{TOP}/claude-code") for rel in project_files())
    print(f"\n{target}: {len(skills)} skills + {count} project files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
