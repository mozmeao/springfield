# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import pytest

from springfield.base.sanitization import sanitize_html, strip_all_tags

KEPT_FORMAT_CHARACTERS = [
    pytest.param("\u200b", id="U+200B-zero-width-space"),
    pytest.param("\u200c", id="U+200C-zero-width-non-joiner"),
    pytest.param("\u200d", id="U+200D-zero-width-joiner"),
    pytest.param("\u200e", id="U+200E-left-to-right-mark"),
    pytest.param("\u200f", id="U+200F-right-to-left-mark"),
    pytest.param("\u061c", id="U+061C-arabic-letter-mark"),
    pytest.param("\u202a", id="U+202A-left-to-right-embedding"),
    pytest.param("\u202b", id="U+202B-right-to-left-embedding"),
    pytest.param("\u202c", id="U+202C-pop-directional-formatting"),
    pytest.param("\u2066", id="U+2066-left-to-right-isolate"),
    pytest.param("\u2067", id="U+2067-right-to-left-isolate"),
    pytest.param("\u2068", id="U+2068-first-strong-isolate"),
    pytest.param("\u2069", id="U+2069-pop-directional-isolate"),
]

STRIPPED_INVISIBLE_CHARACTERS = [
    pytest.param("\u202d", id="U+202D-left-to-right-override"),
    pytest.param("\u202e", id="U+202E-right-to-left-override"),
    pytest.param("\u2060", id="U+2060-word-joiner"),
    pytest.param("\ufe00", id="U+FE00-variation-selector-1"),
    pytest.param("\ufeff", id="U+FEFF-zero-width-no-break-space"),
    pytest.param("\ue000", id="U+E000-private-use"),
    pytest.param("\U000e0100", id="U+E0100-variation-selector-17"),
    pytest.param("\U000f0000", id="U+F0000-supplementary-private-use-a"),
    pytest.param("\U00100000", id="U+100000-supplementary-private-use-b"),
]


class TestStripAllTags:
    """Tests for the strip_all_tags function."""

    @pytest.mark.parametrize(
        "html, expected",
        [
            ("plain text", "plain text"),
            ("<p>paragraph</p>", "paragraph"),
            ("<p>nested <strong>bold</strong> text</p>", "nested bold text"),
            ("<div><p>deep <span>nesting</span></p></div>", "deep nesting"),
            ("text &amp; more", "text &amp; more"),
            ("<p>text &amp; more</p>", "text &amp; more"),
            # Script and style content is completely dropped
            ("<script>alert('xss')</script>", ""),
            ("<style>body { color: red; }</style>", ""),
            ("before<script>alert('xss')</script>after", "beforeafter"),
            ("before<style>body { color: red; }</style>after", "beforeafter"),
            # Unclosed tags
            ("<p>unclosed", "unclosed"),
            ("unclosed</p>", "unclosed"),
            # Empty input
            ("", ""),
            # Self-closing tags
            ("<br>", ""),
            ("<br/>", ""),
            ("line<br>break", "linebreak"),
            # Attributes are ignored
            ('<a href="https://example.com">link</a>', "link"),
            ('<div class="test" id="foo">content</div>', "content"),
            # HTML comments are dropped
            ("<!-- hidden -->", ""),
            ("before<!-- mid -->after", "beforeafter"),
            ("<p>visible<!-- note --></p>", "visible"),
        ],
    )
    def test_strip_all_tags(self, html, expected):
        assert strip_all_tags(html) == expected

    @pytest.mark.parametrize("character", KEPT_FORMAT_CHARACTERS)
    def test_keeps_format_character(self, character):
        text = f"before{character}after"
        assert strip_all_tags(f"<p>{text}</p>") == text

    @pytest.mark.parametrize("character", STRIPPED_INVISIBLE_CHARACTERS)
    def test_strips_invisible_character(self, character):
        assert strip_all_tags(f"<p>before{character}after</p>") == "beforeafter"


class TestSanitizeHtml:
    """Tests for the sanitize_html function."""

    @pytest.mark.parametrize(
        "html, expected",
        [
            # Allowed tags pass through
            ("<b>bold</b>", "<b>bold</b>"),
            ("<i>italic</i>", "<i>italic</i>"),
            ("<a>link</a>", "<a>link</a>"),
            # Nested allowed tags
            ("<b><i>bold italic</i></b>", "<b><i>bold italic</i></b>"),
            # Disallowed tags are escaped
            ("<div>content</div>", "&lt;div&gt;content&lt;/div&gt;"),
            ("<span>content</span>", "&lt;span&gt;content&lt;/span&gt;"),
            # Script/style content is dropped entirely
            ("<script>alert('xss')</script>", ""),
            ("<style>body { color: red; }</style>", ""),
            ("before<script>bad</script>after", "beforeafter"),
        ],
    )
    def test_basic_sanitization(self, html, expected):
        allowed_tags = {"a", "b", "i"}
        allowed_attributes = {}
        assert sanitize_html(html, allowed_tags, allowed_attributes) == expected

    @pytest.mark.parametrize(
        "html, expected",
        [
            # Allowed attribute passes through
            ('<a href="https://example.com">link</a>', '<a href="https://example.com">link</a>'),
            # Disallowed attribute is stripped
            ('<a onclick="bad()">link</a>', "<a>link</a>"),
            # Mix of allowed and disallowed
            ('<a href="https://example.com" onclick="bad()">link</a>', '<a href="https://example.com">link</a>'),
        ],
    )
    def test_attribute_filtering(self, html, expected):
        allowed_tags = {"a"}
        allowed_attributes = {"a": ["href"]}
        assert sanitize_html(html, allowed_tags, allowed_attributes) == expected

    def test_global_attributes(self):
        """Test that '*' allows attributes on all tags."""
        allowed_tags = {"a", "span"}
        allowed_attributes = {"*": ["class", "id"]}
        html = '<a class="test" id="link1">link</a><span class="foo">text</span>'
        expected = '<a class="test" id="link1">link</a><span class="foo">text</span>'
        assert sanitize_html(html, allowed_tags, allowed_attributes) == expected

    def test_mixed_global_and_specific_attributes(self):
        """Test combining global and tag-specific attributes."""
        allowed_tags = {"a", "span"}
        allowed_attributes = {
            "*": ["class", "id"],
            "a": ["href"],
        }
        html = '<a href="https://example.com" class="link" id="link1">link</a>'
        expected = '<a href="https://example.com" class="link" id="link1">link</a>'
        assert sanitize_html(html, allowed_tags, allowed_attributes) == expected

    def test_empty_input(self):
        assert sanitize_html("", {"a"}, {}) == ""

    def test_plain_text(self):
        assert sanitize_html("plain text", {"a"}, {}) == "plain text"

    def test_entities_preserved(self):
        """Test that HTML entities are preserved."""
        assert sanitize_html("text &amp; more", {"a"}, {}) == "text &amp; more"
        assert sanitize_html("<b>&lt;escaped&gt;</b>", {"b"}, {}) == "<b>&lt;escaped&gt;</b>"

    @pytest.mark.parametrize(
        "html, expected",
        [
            # Comment-only input is dropped to empty string
            ("<!-- only -->", ""),
            ("<!-- Keep this note until 156 -->", ""),
            # Comments adjacent to text disappear
            ("<!-- hidden -->visible", "visible"),
            # Comments interleaved with allowed tags
            ("<p>before<!-- mid -->after</p>", "<p>beforeafter</p>"),
            # Multi-line / multi-word comment content
            ("<p>x<!-- a\nb\nc -->y</p>", "<p>xy</p>"),
            # Comments are dropped while unknown tags continue to be escaped
            (
                "<!-- drop me --><custom>x</custom>",
                "&lt;custom&gt;x&lt;/custom&gt;",
            ),
        ],
    )
    def test_comments_are_dropped(self, html, expected):
        allowed_tags = {"p"}
        allowed_attributes = {}
        assert sanitize_html(html, allowed_tags, allowed_attributes) == expected

    @pytest.mark.parametrize("character", KEPT_FORMAT_CHARACTERS)
    def test_keeps_format_character(self, character):
        html = f'<a title="before{character}after">before{character}after</a>'
        assert sanitize_html(html, allowed_tags={"a"}, allowed_attributes={"a": ["title"]}) == html

    @pytest.mark.parametrize("character", KEPT_FORMAT_CHARACTERS)
    def test_strips_format_character_from_machine_readable_attribute(self, character):
        html = f'<a href="{character}https://example.com/" class="{character}button">link</a>'
        expected = '<a href="https://example.com/" class="button">link</a>'
        assert sanitize_html(html, allowed_tags={"a"}, allowed_attributes={"a": ["href", "class"]}) == expected

    @pytest.mark.parametrize("character", STRIPPED_INVISIBLE_CHARACTERS)
    def test_strips_invisible_character(self, character):
        html = f'<a title="before{character}after">before{character}after</a>'
        expected = '<a title="beforeafter">beforeafter</a>'
        assert sanitize_html(html, allowed_tags={"a"}, allowed_attributes={"a": ["title"]}) == expected

    def test_strips_invisible_character_written_as_entity(self):
        assert sanitize_html("before&#x202e;after", allowed_tags={"a"}, allowed_attributes={}) == "beforeafter"

    def test_strips_invisible_character_from_escaped_tag(self):
        html = '<div title="before\u202eafter">text</div>'
        expected = '&lt;div title="beforeafter"&gt;text&lt;/div&gt;'
        assert sanitize_html(html, allowed_tags={"a"}, allowed_attributes={}) == expected


class TestUrlSchemeValidation:
    """Tests for URL scheme validation (XSS prevention)."""

    @pytest.mark.parametrize(
        "html, expected",
        [
            # javascript: URLs should be stripped
            ('<a href="javascript:alert(1)">click</a>', "<a>click</a>"),
            ('<a href="javascript:alert(document.cookie)">xss</a>', "<a>xss</a>"),
            # Case variations
            ('<a href="JAVASCRIPT:alert(1)">click</a>', "<a>click</a>"),
            ('<a href="JaVaScRiPt:alert(1)">click</a>', "<a>click</a>"),
            # data: URLs should be stripped
            ('<img src="data:text/html,<script>alert(1)</script>">', "<img>"),
            ('<a href="data:text/html,<script>alert(1)</script>">xss</a>', "<a>xss</a>"),
            # vbscript: URLs should be stripped
            ('<a href="vbscript:msgbox(1)">click</a>', "<a>click</a>"),
            # An invisible character can't hide a javascript: scheme from the check
            ('<a href="java\u202escript:alert(1)">click</a>', "<a>click</a>"),
            # Valid URLs should pass through
            ('<a href="https://example.com">safe</a>', '<a href="https://example.com">safe</a>'),
            ('<a href="http://example.com">safe</a>', '<a href="http://example.com">safe</a>'),
            ('<a href="mailto:test@example.com">email</a>', '<a href="mailto:test@example.com">email</a>'),
            ('<a href="tel:+1234567890">call</a>', '<a href="tel:+1234567890">call</a>'),
            # Relative and fragment URLs should pass through
            ('<a href="/en-US/">rel</a>', '<a href="/en-US/">rel</a>'),
            ('<a href="#x">frag</a>', '<a href="#x">frag</a>'),
            # Every URL attribute in _URL_POLICY keeps a safe URL
            (
                '<img srcset="https://a.example/1.png 1x, https://a.example/2.png 2x">',
                '<img srcset="https://a.example/1.png 1x, https://a.example/2.png 2x">',
            ),
            ('<video poster="https://a.example/p.png"></video>', '<video poster="https://a.example/p.png"></video>'),
            (
                '<video src="https://a.example/v.mp4"><source src="https://a.example/v.webm"></video>',
                '<video src="https://a.example/v.mp4"><source src="https://a.example/v.webm"></video>',
            ),
            # ...and strips an unsafe one
            ('<img srcset="javascript:alert(1) 1x">', "<img>"),
        ],
    )
    def test_url_scheme_validation(self, html, expected):
        allowed_tags = {"a", "img", "video", "source"}
        allowed_attributes = {"a": ["href"], "img": ["src", "srcset"], "video": ["src", "poster"], "source": ["src"]}
        assert sanitize_html(html, allowed_tags, allowed_attributes) == expected
