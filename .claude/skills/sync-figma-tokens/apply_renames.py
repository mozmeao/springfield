# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Apply a reviewed rename map, such as tmp/token-renames.json, to every source file in one pass.

    uv run --active python .claude/skills/sync-figma-tokens/apply_renames.py tmp/token-renames.json

"names" maps an old custom property to its new name (null leaves it alone); "values" replaces var(--old) with a
literal, for a variable Figma no longer has. One pass means a new name is never renamed again.
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCAN_DIRS = ["media", "springfield", "tests/playwright", "webpack"]
SCAN_SUFFIXES = {".css", ".scss", ".js", ".html", ".md", ".py"}
SKIP_PARTS = {"node_modules", "__pycache__", "static", "assets", "snapshots"}


def main():
    plan = json.loads(Path(sys.argv[1]).read_text())
    names = {old: new for old, new in plan["names"].items() if new and new != old}
    values = plan.get("values", {})
    if set(names) & set(names.values()):
        sys.exit(f"These names are both renamed and a new name: {sorted(set(names) & set(names.values()))}")
    patterns = []
    if values:
        patterns.append((re.compile(r"var\(\s*(" + "|".join(map(re.escape, values)) + r")\s*\)"), lambda m: values[m[1]]))
    if names:
        alternatives = "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
        patterns.append((re.compile(rf"(?<![\w-])({alternatives})(?![\w-])"), lambda m: names[m[1]]))
    total = 0
    for directory in SCAN_DIRS:
        for path in sorted((ROOT / directory).rglob("*")):
            if path.suffix not in SCAN_SUFFIXES or not path.is_file() or SKIP_PARTS & set(path.parts):
                continue
            text = original = path.read_text()
            count = 0
            for pattern, replace in patterns:
                text, found = pattern.subn(replace, text)
                count += found
            if text != original:
                path.write_text(text)
                total += count
                print(f"{count:5d}  {path.relative_to(ROOT)}")
    print(f"{total} replacements")


if __name__ == "__main__":
    main()
