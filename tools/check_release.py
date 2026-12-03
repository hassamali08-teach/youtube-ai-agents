"""Release checks (CLAUDE.md hard rule 8): the plugin version must be the same in
plugin.json and marketplace.json, and CHANGELOG.md must have an entry for it.
Also validates both manifests are valid JSON with the expected names.

  python tools/check_release.py            check only (exit 1 on a problem)
  python tools/check_release.py --bump 0.2.0
        set the version in both manifests and turn "## Unreleased ..." in CHANGELOG.md
        into "## 0.2.0 — <today>"
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "youtube-studio" / ".claude-plugin" / "plugin.json"
MARKET = REPO / ".claude-plugin" / "marketplace.json"
CHANGELOG = REPO / "CHANGELOG.md"
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")


def load():
    return json.loads(PLUGIN.read_text(encoding="utf-8")), json.loads(MARKET.read_text(encoding="utf-8"))


def entry(market: dict) -> dict:
    for p in market.get("plugins", []):
        if p.get("name") == "youtube-studio":
            return p
    raise SystemExit("marketplace.json has no youtube-studio entry")


def check() -> list[str]:
    problems = []
    plugin, market = load()
    if plugin.get("name") != "youtube-studio":
        problems.append("plugin.json name is not youtube-studio")
    if market.get("name") != "aklilu-studio":
        problems.append("marketplace.json name is not aklilu-studio")
    pv, mv = plugin.get("version"), entry(market).get("version")
    if not pv or not SEMVER.match(pv):
        problems.append(f"plugin.json version '{pv}' is not like 1.2.3")
    if pv != mv:
        problems.append(f"versions differ: plugin.json {pv} vs marketplace.json {mv}")
    if pv and f"## {pv}" not in CHANGELOG.read_text(encoding="utf-8"):
        problems.append(f"CHANGELOG.md has no '## {pv}' entry")
    return problems


def bump(version: str) -> None:
    if not SEMVER.match(version):
        raise SystemExit(f"'{version}' is not like 1.2.3")
    plugin, market = load()
    plugin["version"] = version
    entry(market)["version"] = version
    PLUGIN.write_text(json.dumps(plugin, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    MARKET.write_text(json.dumps(market, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    text = CHANGELOG.read_text(encoding="utf-8")
    new, n = re.subn(r"(?m)^## Unreleased.*$", f"## {version} — {date.today().isoformat()}", text, count=1)
    if n == 0 and f"## {version}" not in text:
        new = text.replace("\n## ", f"\n## {version} — {date.today().isoformat()}\n- (describe the release)\n\n## ", 1)
    CHANGELOG.write_text(new, encoding="utf-8")
    print(f"Version set to {version} in plugin.json, marketplace.json and CHANGELOG.md")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bump", help="new version, e.g. 0.2.0")
    args = ap.parse_args()
    if args.bump:
        bump(args.bump)
    problems = check()
    for p in problems:
        print(f"ERROR: {p}")
    if not problems:
        plugin, _ = load()
        print(f"Release check OK (version {plugin['version']})")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
