# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Propose new names for the custom properties that no longer match a Figma variable. Run it on every sync.

    uv run --active python .claude/skills/sync-figma-tokens/propose_renames.py [--since REVISION]

The names it looks at:
- variables of the figma-tokens.json committed at REVISION (default HEAD) that the current export no longer has;
- --token__ and --theme__ names some source reads but nothing defines;
- on the first run, when flare-tokens.css has no generated region yet, every other name the token CSS defines.

Old and new names are compared by their literal value in light and dark, and by how alike the names are. Sure
matches go straight into tmp/token-renames.json; the rest are null and printed for review. "values" in that file
replaces var(--name) with a literal.
"""

import json
import re
import subprocess
import sys

from generate_token_css import (
    OVERRIDES_FILE,
    ROOT,
    TOKENS_FILE,
    Context,
    TokenError,
    Variables,
    apply_overrides,
    find_variable_names,
    is_figma_only,
)

DRAFT_FILE = ROOT / "tmp/token-renames.json"
CSS_SOURCES = {
    "tokens": "media/css/cms/variables/flare-tokens.css",
    "light": "media/css/cms/variables/flare-light-theme.css",
    "dark": "media/css/cms/variables/flare-dark-theme.css",
    "shared": "media/css/cms/flare-theme.css",
}
DECLARATION = re.compile(r"(--[\w-]+)\s*:\s*([^;{}]+);")
VAR = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^()]*))?\)")
ONLY_VAR = re.compile(r"^var\(\s*(--[\w-]+)\s*\)$")
COLOR = re.compile(r"rgba?\(([^)]*)\)|#([0-9a-f]{3,8})\b")
LENGTH = re.compile(r"(-?[\d.]+)(px|rem)\b")
PREFIXES = ("token__", "theme__", "fl-theme-", "token-", "theme-", "fl-")


def normalize_color(match):
    if match[2]:
        digits = match[2] if len(match[2]) > 4 else "".join(c * 2 for c in match[2])
        channels = [int(digits[i : i + 2], 16) for i in range(0, 6, 2)]
        alpha = round(int(digits[6:8], 16) / 255, 2) if len(digits) == 8 else 1
    else:
        parts = [part.strip() for part in match[1].split(",")]
        channels, alpha = [int(float(part)) for part in parts[:3]], float(parts[3]) if len(parts) > 3 else 1
    return f"rgba({','.join(map(str, channels))},{alpha:g})"


def normalize(value):
    """Spell a CSS value one way: colors as rgba(), lengths in px, single spaces."""
    value = " ".join(value.lower().replace("transparent", "rgba(0,0,0,0)").split())
    value = COLOR.sub(normalize_color, value)
    value = LENGTH.sub(lambda m: f"{float(m[1]) * (16 if m[2] == 'rem' else 1):g}px", value)
    return re.sub(r"\s*,\s*", ",", value)


def resolve(value, env, depth=0):
    if depth > 20:
        return value
    return VAR.sub(lambda m: resolve(env.get(m[1], m[2] or m[0]), env, depth + 1), value)


def name_words(name):
    """The words of a name without its prefix, in any order: Figma often moves a word to another path segment."""
    name = name[2:]
    for prefix in PREFIXES:
        if name.startswith(prefix):
            name = name[len(prefix) :]
            break
    return frozenset(name.replace("__", "-").split("-"))


def name_similarity(old_words, new_words):
    return len(old_words & new_words) / len(old_words | new_words)


def literal_values(export):
    """Return {css name: (kind, light, dark, note)} for every non-figma-only variable and shadow of an export."""
    variables = Variables(export)
    apply_overrides(variables, json.loads((ROOT / OVERRIDES_FILE).read_text()))
    tokens = {variables.get_css_name(path): variables.resolve(path, Context()) for path in variables.paths("tokens")}
    found = {}
    for path, group in variables.group_of.items():
        if not is_figma_only(path):
            light, dark = (normalize(resolve(variables.resolve(path, context), tokens)) for context in (Context(), Context(mode="dark")))
            found[variables.get_css_name(path)] = ("token" if group == "tokens" else "theme", light, dark, "")
    for style, effects in export["shadows"].items():
        light, dark = (normalize(resolve(variables.format_shadow(effects, context), tokens)) for context in (Context(), Context(mode="dark")))
        kind = "token" if light == dark else "theme"
        found[f"--{kind}__{style.replace('/', '__')}"] = (kind, light, dark, "")
    return found


def previous_values(revision):
    shown = subprocess.run(["git", "show", f"{revision}:{TOKENS_FILE}"], cwd=ROOT, capture_output=True, text=True)
    if shown.returncode:
        return {}, f"no {TOKENS_FILE} at {revision}"
    try:
        return literal_values(json.loads(shown.stdout)), ""
    except TokenError as error:
        return {}, f"the export at {revision} has another shape ({error})"


def css_values():
    """Return {name: (kind, light, dark, note)} for the names the token CSS defines outside media queries."""
    scopes = {}
    for scope, path in CSS_SOURCES.items():
        text = re.sub(r"/\*.*?\*/", "", (ROOT / path).read_text(), flags=re.S)
        text = re.sub(r"@media[^{]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}", "", text)
        scopes[scope] = {}
        for name, value in DECLARATION.findall(text):
            scopes[scope].setdefault(name, " ".join(value.split()))
    light_env = {**scopes["tokens"], **scopes["shared"], **scopes["light"]}
    dark_env = {**scopes["tokens"], **scopes["shared"], **scopes["dark"]}
    found = {}
    for name in {**light_env, **dark_env}:
        kind = "token" if name in scopes["tokens"] else "theme"
        light, dark = (normalize(resolve(env.get(name, ""), env)) for env in (light_env, dark_env))
        alias = ONLY_VAR.match(light_env.get(name, ""))
        note = f"points at {alias[1]}" if alias and alias[1] not in scopes["tokens"] else ""
        found[name] = (kind, light, dark if kind == "theme" else light, note)
    return found


def is_sure(kind, note, similarity, same_name, ranked):
    """A token needs one variable with its value; a theme variable also needs a similar name, as code-only aliases share values."""
    if note:
        return False
    if len(same_name) == 1:
        return True
    if not ranked:
        return False
    runner_up = similarity[ranked[1]] if len(ranked) > 1 else 0
    if kind == "token":
        return len(ranked) == 1 or similarity[ranked[0]] >= 0.9 > runner_up
    return similarity[ranked[0]] >= 0.75 > runner_up


def propose(old, new):
    """Return the draft map, the sure matches whose value changes, and the names left for review."""
    draft, changed, review = {}, [], []
    new_words = {candidate: name_words(candidate) for candidate in new}
    for name, (kind, light, dark, note) in sorted(old.items()):
        similarity = {candidate: name_similarity(name_words(name), words) for candidate, words in new_words.items()}
        same_name = [candidate for candidate, ratio in similarity.items() if ratio == 1]
        same_value = [candidate for candidate, values in new.items() if light and values[1:3] == (light, dark)]
        ranked = sorted([c for c in same_value if new[c][0] == kind] or same_value, key=similarity.get, reverse=True)
        if is_sure(kind, note, similarity, same_name, ranked):
            draft[name] = same_name[0] if len(same_name) == 1 else ranked[0]
            if light and new[draft[name]][1:3] != (light, dark):
                changed.append(f"{name} -> {draft[name]}: light {light} -> {new[draft[name]][1]}; dark {dark} -> {new[draft[name]][2]}")
            continue
        draft[name] = None
        by_name = [c for c in sorted(new, key=similarity.get, reverse=True)[:3] if similarity[c] >= 0.6]
        reasons = [note] if note else []
        reasons.append(f"{len(ranked)} variables share its value" if ranked else "no variable has its value" if light else "its value is unknown")
        review.append(f"{name} ({kind}; light {light or '?'}; dark {dark or '?'}): {', '.join(reasons)}. By value: {ranked[:4]}. By name: {by_name}")
    # Tokens with one value may merge; two theme variables becoming one usually means a second Figma variable was missed.
    claimed = {}
    for name, new_name in draft.items():
        if new_name and old[name][0] == "theme":
            claimed.setdefault(new_name, []).append(name)
    for new_name, names in claimed.items():
        if len(names) > 1:
            for name in names:
                draft[name] = None
            review.append(f"{', '.join(names)} would all become {new_name}: check whether Figma has a variable for each")
    return draft, changed, review


def main():
    since = sys.argv[sys.argv.index("--since") + 1] if "--since" in sys.argv else "HEAD"
    new = literal_values(json.loads((ROOT / TOKENS_FILE).read_text()))
    previous, problem = previous_values(since)
    old = {name: values for name, values in previous.items() if name not in new}
    read, defined = find_variable_names(ROOT)
    for name in sorted(read - defined - set(new) - set(old)):
        if name.startswith(("--token__", "--theme__")):
            old[name] = ("token" if name.startswith("--token__") else "theme", "", "", "read but not defined")
    first_run = "Generated by sync-figma-tokens" not in (ROOT / CSS_SOURCES["tokens"]).read_text()
    if first_run:
        old.update({name: values for name, values in css_values().items() if not name.startswith(("--token__", "--theme__"))})
    if problem:
        print(f"Not comparing with the previous export: {problem}.")
    if not old:
        print("Every name matches a Figma variable; nothing to rename.")
        return
    draft, changed, review = propose(old, new)
    DRAFT_FILE.parent.mkdir(exist_ok=True)
    DRAFT_FILE.write_text(json.dumps({"names": draft, "values": {}}, indent=2) + "\n")
    sure = sum(new_name is not None for new_name in draft.values())
    print(f"{'First run: ' if first_run else ''}{sure} sure matches and {len(review)} to review in {DRAFT_FILE.relative_to(ROOT)}.")
    if changed:
        print("\nSure by name, but Figma's value is different:\n" + "\n".join(changed))
    if review:
        print("\nTo review:\n" + "\n".join(review))


if __name__ == "__main__":
    main()
