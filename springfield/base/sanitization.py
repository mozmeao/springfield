# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
HTML sanitization utilities using justhtml.

This module provides functions for sanitizing HTML content, replacing
the deprecated bleach library.
"""

import re

from justhtml import EditDocument, JustHTML, Node, SanitizationPolicy, Sanitize, Template, UrlPolicy, UrlRule

# Matches HTML comments. justhtml's DropComments transform cannot drop
# comments when disallowed_tag_handling="escape" is in effect, so
# we strip comments before handing the input to justhtml.
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)

# justhtml's strip_invisible_unicode option is turned off because it also
# removes characters that translations need: the zero-width space, ZWNJ and
# ZWJ, direction marks, and bidi embeddings and isolates. The bidi overrides
# (LRO/RLO) are in this set because they can make text display in a different
# order from how it is stored.
_INVISIBLE_UNICODE_RE = re.compile(
    r"[\u202D\u202E\u2060-\u2065\uFE00-\uFE0F\uFEFF\uE000-\uF8FF"
    r"\U000E0100-\U000E01EF\U000F0000-\U000FFFFD\U00100000-\U0010FFFD]"
)

# The characters translations need, listed above. URLs, classes and IDs never
# do, and a direction isolate at the start of an href turns it into a relative
# link, so they are removed from every attribute except those people read.
_FORMAT_CHARACTERS_RE = re.compile(r"[\u061C\u200B-\u200F\u202A-\u202C\u2066-\u2069]")
_HUMAN_READABLE_ATTRIBUTES = frozenset({"alt", "title"})

# Tags whose content should be completely dropped (not just the tags)
_DROP_CONTENT_TAGS = frozenset({"script", "style"})

# URL rule for safe schemes
_URL_RULE = UrlRule(allowed_schemes=["http", "https", "mailto", "tel"], handling="allow")

# URL policy for allowing safe URLs in common attributes
_URL_POLICY = UrlPolicy(
    default_handling="strip",
    allow_rules={
        ("a", "href"): _URL_RULE,
        ("img", "src"): _URL_RULE,
        ("img", "srcset"): _URL_RULE,
        ("source", "src"): _URL_RULE,
        ("video", "src"): _URL_RULE,
        ("video", "poster"): _URL_RULE,
    },
)


def _remove_invisible_unicode(root: Node) -> None:
    nodes = [root]
    while nodes:
        node = nodes.pop()
        if node.name == "#text":
            if node.data:
                node.data = _INVISIBLE_UNICODE_RE.sub("", node.data)
            continue
        attributes = getattr(node, "attrs", None)
        if attributes:
            for name, value in attributes.items():
                if not value:
                    continue
                value = _INVISIBLE_UNICODE_RE.sub("", value)
                if name not in _HUMAN_READABLE_ATTRIBUTES:
                    value = _FORMAT_CHARACTERS_RE.sub("", value)
                attributes[name] = value
        if isinstance(node, Template) and node.template_content:
            nodes.append(node.template_content)
        nodes.extend(node.children or [])


def _sanitize_fragment(html: str, policy: SanitizationPolicy) -> str:
    html = _HTML_COMMENT_RE.sub("", html)
    # The first pass runs before Sanitize so URL checks see the cleaned value.
    # The second catches escaped disallowed tags, which come back as text
    # copied from the original source.
    transforms = [
        EditDocument(_remove_invisible_unicode),
        Sanitize(policy=policy),
        EditDocument(_remove_invisible_unicode),
    ]
    document = JustHTML(html, fragment=True, transforms=transforms)
    return document.to_html(pretty=False)


def strip_all_tags(html: str) -> str:
    """Remove all HTML tags, returning only text content.

    This is equivalent to bleach.clean(html, tags=set(), strip=True).

    Args:
        html: The HTML string to strip.

    Returns:
        The text content with all HTML tags removed.
    """
    policy = SanitizationPolicy(
        allowed_tags=frozenset(),
        allowed_attributes={},
        disallowed_tag_handling="unwrap",
        drop_content_tags=_DROP_CONTENT_TAGS,
        strip_invisible_unicode=False,
    )
    return _sanitize_fragment(html, policy)


def sanitize_html(html: str, allowed_tags: set, allowed_attributes: dict) -> str:
    """Sanitize HTML using an allowlist of tags and attributes.

    Disallowed tags are escaped (converted to &lt;tag&gt;). HTML comments are
    dropped: keeping them would reveal authoring notes and, with the
    current escape policy, surface them as visible &lt;!-- ... --&gt; text.

    Args:
        html: The HTML string to sanitize.
        allowed_tags: Set of allowed tag names.
        allowed_attributes: Dict mapping tag names to lists of allowed attributes.
            Use "*" as a key for attributes allowed on all tags.

    Returns:
        The sanitized HTML string.
    """
    policy = SanitizationPolicy(
        allowed_tags=frozenset(allowed_tags),
        allowed_attributes=allowed_attributes,
        url_policy=_URL_POLICY,
        disallowed_tag_handling="escape",
        drop_content_tags=_DROP_CONTENT_TAGS,
        strip_invisible_unicode=False,
    )
    return _sanitize_fragment(html, policy)
