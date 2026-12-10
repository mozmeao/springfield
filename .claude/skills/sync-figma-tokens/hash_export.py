# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Print the length and FNV-1a hash of figma-tokens.json, the same numbers export.js returns with VERIFY = true."""

from pathlib import Path

text = (Path(__file__).resolve().parents[3] / "media/css/cms/variables/figma-tokens.json").read_text()
hash_value = 0x811C9DC5
for character in text:
    hash_value = ((hash_value ^ ord(character)) * 0x01000193) & 0xFFFFFFFF
print({"length": len(text), "hash": format(hash_value, "x")})
