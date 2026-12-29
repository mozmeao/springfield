# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Reading the visitor's platform and browser from a User-Agent header.

The values are the routing signal registry's own vocabulary, so a rule means the same
thing whether it is matched here or in the browser. The patterns mirror
``media/js/base/mozilla-client.js`` and ``media/js/base/site.js``; keep them in step.
"""

import re

_FIREFOX_RE = re.compile(r"\s(Firefox|FxiOS)")
_FIREFOX_LIKE_RE = re.compile(r"Iceweasel|IceCat|SeaMonkey|Camino|like Firefox", re.IGNORECASE)

# Order matters: an Android user agent also names Linux, and an iOS one also names Mac OS X.
_PLATFORM_PATTERNS = (
    ("android", re.compile(r"Android", re.IGNORECASE)),
    ("ios", re.compile(r"iPhone|iPad|iPod")),
    ("windows", re.compile(r"Windows")),
    ("osx", re.compile(r"Mac OS X|Macintosh")),
    ("linux", re.compile(r"Linux|CrOS")),
)


def get_platform(user_agent: str) -> str:
    """The visitor's operating system, or ``other`` when no pattern matches.

    A device in desktop mode reads as the desktop it claims to be, and no header tells the
    two apart, so a rule on ``platform`` sends some of those visitors down the desktop
    branch. Whatever that branch leads to has to stand on its own for them.
    """
    for platform, pattern in _PLATFORM_PATTERNS:
        if pattern.search(user_agent):
            return platform
    return "other"


def is_firefox(user_agent: str) -> bool:
    """Whether the browser is Firefox on any platform, excluding the Gecko forks."""
    return bool(_FIREFOX_RE.search(user_agent)) and not _FIREFOX_LIKE_RE.search(user_agent)
