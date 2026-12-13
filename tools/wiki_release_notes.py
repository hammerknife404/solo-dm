#!/usr/bin/env python3
"""Build the wiki's Release-Notes page from the repo's GitHub releases.

Only full releases are listed (drafts and prereleases are skipped), newest
first. Each entry has the player-facing highlights from
tools/changelog/<tag>.md when that file exists, then the merged PRs from
GitHub's generated notes.

    gh api 'repos/OWNER/REPO/releases?per_page=100' > releases.json
    python3 tools/wiki_release_notes.py releases.json --out <wiki dir>

wiki.yml runs this on every wiki sync and whenever a release is published,
so the page is generated, never edited: it is deliberately not in wiki/.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "tools" / "changelog"
VERSION_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
PR_LINE = re.compile(r"^\* (.+?) by @\S+ in (https://\S+/pull/(\d+))\s*$")


def full_releases(releases: list[dict]) -> list[dict]:
    keep = [r for r in releases
            if not r.get("draft") and not r.get("prerelease") and VERSION_RE.match(r.get("tag_name", ""))]
    return sorted(keep, key=lambda r: tuple(int(n) for n in VERSION_RE.match(r["tag_name"]).groups()),
                  reverse=True)


def pr_lines(body: str) -> list[str]:
    """'* Title by @user in URL/pull/7' -> '- Title ([#7](URL))'."""
    out = []
    for line in (body or "").splitlines():
        m = PR_LINE.match(line.strip())
        if m:
            out.append(f"- {m.group(1)} ([#{m.group(3)}]({m.group(2)}))")
    return out


def full_changelog(body: str) -> str | None:
    m = re.search(r"\*\*Full Changelog\*\*: (\S+)", body or "")
    return m.group(1) if m else None


def highlights(tag: str, changelog_dir: Path) -> str | None:
    f = changelog_dir / f"{tag}.md"
    return f.read_text().strip() if f.is_file() else None


def render(releases: list[dict], changelog_dir: Path = CHANGELOG) -> str:
    rels = full_releases(releases)
    out = ["# Release Notes", "",
           "Every full release, newest first. Download the zip from the release's page.",
           "This page is generated from the GitHub releases; do not edit it here.", ""]
    if not rels:
        out += ["_No releases yet._", ""]
    for r in rels:
        tag, date = r["tag_name"], (r.get("published_at") or "")[:10]
        out += [f"## [{tag}]({r['html_url']}) · {date}".rstrip(" ·"), ""]
        hl = highlights(tag, changelog_dir)
        if hl:
            out += [hl, ""]
        prs = pr_lines(r.get("body", ""))
        if prs:
            out += ["**Merged**", "", *prs, ""]
        diff = full_changelog(r.get("body", ""))
        if diff:
            out += [f"[Full diff]({diff})", ""]
    return "\n".join(out).rstrip() + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("releases", help="JSON array from the GitHub releases API ('-' for stdin)")
    ap.add_argument("--out", required=True, help="wiki checkout to write Release-Notes.md into")
    ap.add_argument("--changelog", default=str(CHANGELOG), help="dir of <tag>.md highlight files")
    a = ap.parse_args(argv)
    raw = sys.stdin.read() if a.releases == "-" else Path(a.releases).read_text()
    releases = json.loads(raw)
    if not isinstance(releases, list):
        print("error: expected a JSON array of releases", file=sys.stderr)
        return 10
    page = Path(a.out) / "Release-Notes.md"
    page.write_text(render(releases, Path(a.changelog)))
    print(f"wrote {page} ({len(full_releases(releases))} releases)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
