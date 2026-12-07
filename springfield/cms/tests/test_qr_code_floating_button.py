# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import types

from django.core.exceptions import ValidationError
from django.utils import translation

import pytest
from bs4 import BeautifulSoup
from wagtail.models import Locale

from springfield.cms.fixtures.base_fixtures import get_placeholder_images
from springfield.cms.fixtures.download_page_fixtures import get_ios_download_page
from springfield.cms.fixtures.freeformpage import get_freeform_page_with_floating_qr_snippet
from springfield.cms.fixtures.snippet_fixtures import get_floating_qr_code_snippet
from springfield.cms.fixtures.thanks_page_fixtures import get_thanks_page
from springfield.cms.fixtures.whats_new_page_fixtures import get_whats_new_page_with_floating_qr_snippet
from springfield.cms.models.base import QROpenBehavior
from springfield.cms.models.pages import DownloadPage, FreeFormPage2026, ThanksPage, WhatsNewPage2026
from springfield.cms.models.snippets import QRCodeFloatingSnippet
from springfield.cms.templatetags.cms_tags import (
    get_floating_qr_code_snippet as floating_snippet_tag,
)

pytestmark = [pytest.mark.django_db]


# ==========================================
# Helpers
# ==========================================


def _get_floating_qr_aside(soup):
    return soup.find("aside", class_="fl-qr-code-floating-snippet")


def assert_floating_qr_snippet_rendered(soup, open=True, svg=True):
    aside = _get_floating_qr_aside(soup)
    assert aside, "Floating QR code snippet <aside> should be rendered"
    assert "js-qr-code-floating-snippet" in aside.get("class", []), "Floating QR code snippet JS class should be applied"
    assert "Floating QR code snippet" in aside.get_text()
    assert aside.has_attr("data-open-behavior"), "Aside should carry the resolved open behavior for the JS"
    assert aside.has_attr("data-open-delay"), "Aside should carry the resolved open delay for the JS"
    button = aside.find("button", class_="fl-qr-code-floating-button")
    assert button, "Toggle button should be present"
    # Disclosure semantics: stable accessible name via aria-labelledby, state via aria-expanded.
    assert button.get("aria-controls"), "Toggle button should reference the content region via aria-controls"
    assert button.get("aria-labelledby"), "Toggle button should have a stable accessible name via aria-labelledby"
    if open:
        assert "is-open" in aside.get("class", []), "Aside should have is-open class when open=True"
        assert button.get("aria-expanded") == "true", "aria-expanded should be true when open"
        icon = button.find("span", class_="fl-icon-subtract")
        assert icon, "Subtract icon should show when snippet is open"
        assert not button.find("span", class_="fl-icon-add"), "Add icon should not show when snippet is open"
    else:
        assert "is-open" not in aside.get("class", []), "Aside should not have is-open class when open=False"
        assert button.get("aria-expanded") == "false", "aria-expanded should be false when closed"
        icon = button.find("span", class_="fl-icon-add")
        assert icon, "Add icon should show when snippet is closed"
        assert not button.find("span", class_="fl-icon-subtract"), "Subtract icon should not show when snippet is closed"
    assert icon.get("aria-hidden") == "true", "Decorative toggle icon should be aria-hidden"
    if svg:
        assert aside.find("svg"), "SVG should render when source is a URL"
        assert not aside.find("img"), "img tag should not render when source is a URL"
    else:
        assert aside.find("img"), "img tag should render when source is an image"
        assert not aside.find("svg"), "SVG should not render when source is an image"


def _serve_page(page, rf):
    request = rf.get(page.get_full_url())
    response = page.serve(request)
    assert response.status_code == 200
    return response


def _make_image(url="https://example.com/qr.png"):
    """Return a mock image object with a file.url attribute, for QRCodeFloatingSnippet.resolve_qr_source unit tests."""
    return types.SimpleNamespace(file=types.SimpleNamespace(url=url))


def _make_page(**kwargs):
    """Return a mock page with empty floating QR override fields by default."""
    defaults = {
        "floating_qr_url": "",
        "floating_qr_image": None,
        "floating_qr_open_behavior": "",
        "floating_qr_open_delay_ms": None,
    }
    defaults.update(kwargs)
    return types.SimpleNamespace(**defaults)


def make_second_floating_snippet(heading="<p>Scan for the app</p>"):
    """A live floating QR snippet distinct from the fixture snippet's heading."""
    return QRCodeFloatingSnippet.objects.create(
        locale=Locale.get_default(),
        heading=heading,
        url="https://example.com/selected-qr",
    )


PAGES_WITH_FLOATING_QR = [
    get_thanks_page,
    get_freeform_page_with_floating_qr_snippet,
    get_whats_new_page_with_floating_qr_snippet,
    get_ios_download_page,
]


# ==========================================
# Section 1: QRCodeFloatingSnippet.resolve_qr_source unit tests
# ==========================================
# Tests that only need URL fields use unsaved QRCodeFloatingSnippet instances (no DB).
# Tests that need snippet.image use a real DB image via get_placeholder_images().


def test_resolve_qr_source_url_from_snippet():
    snippet = QRCodeFloatingSnippet(url="https://firefox.com", image=None)
    result = snippet.resolve_qr_source(_make_page())
    assert result == {"type": "qr", "value": "https://firefox.com", "open": True, "behavior": "open", "delay_ms": 3000}


def test_resolve_qr_source_image_from_snippet(minimal_site):
    image, _, _, _ = get_placeholder_images()
    snippet = QRCodeFloatingSnippet(url="")
    snippet.image = image
    result = snippet.resolve_qr_source(_make_page())
    assert result == {"type": "image", "value": image.file.url, "open": True, "behavior": "open", "delay_ms": 3000}


def test_resolve_qr_source_image_takes_precedence_over_url(minimal_site):
    """When the snippet has both url and image, image wins."""
    image, _, _, _ = get_placeholder_images()
    snippet = QRCodeFloatingSnippet(url="https://firefox.com")
    snippet.image = image
    result = snippet.resolve_qr_source(_make_page())
    assert result["type"] == "image"
    assert result["value"] == image.file.url


def test_resolve_qr_source_floating_qr_url_takes_precedence_over_snippet_url():
    """Page floating_qr_url takes precedence over snippet url."""
    snippet = QRCodeFloatingSnippet(url="https://firefox.com", image=None)
    page = _make_page(floating_qr_url="https://override.example.com")
    result = snippet.resolve_qr_source(page)
    assert result == {"type": "qr", "value": "https://override.example.com", "open": True, "behavior": "open", "delay_ms": 3000}


def test_resolve_qr_source_floating_qr_image_takes_precedence_over_snippet_image(minimal_site):
    """Page floating_qr_image takes precedence over snippet image."""
    image, _, _, _ = get_placeholder_images()
    snippet = QRCodeFloatingSnippet(url="")
    snippet.image = image
    page = _make_page(floating_qr_image=_make_image("https://cdn.example.com/override.png"))
    result = snippet.resolve_qr_source(page)
    assert result["type"] == "image"
    assert result["value"] == "https://cdn.example.com/override.png"


def test_resolve_qr_source_snippet_image_beats_page_floating_qr_url(minimal_site):
    """Image always wins over URL regardless of source — snippet image beats page floating_qr_url."""
    image, _, _, _ = get_placeholder_images()
    snippet = QRCodeFloatingSnippet(url="")
    snippet.image = image
    page = _make_page(floating_qr_url="https://override.example.com")
    result = snippet.resolve_qr_source(page)
    assert result["type"] == "image"


def test_resolve_qr_source_page_floating_qr_image_beats_snippet_url():
    """Page floating_qr_image wins even when the snippet has only a URL and no image."""
    snippet = QRCodeFloatingSnippet(url="https://firefox.com", image=None)
    page = _make_page(floating_qr_image=_make_image("https://cdn.example.com/override.png"))
    result = snippet.resolve_qr_source(page)
    assert result["type"] == "image"
    assert result["value"] == "https://cdn.example.com/override.png"


def test_resolve_qr_source_page_open_behavior_blank_inherits_snippet():
    """When the page override is blank, the snippet's own open_behavior is used."""
    snippet = QRCodeFloatingSnippet(url="https://firefox.com", image=None, open_behavior=QROpenBehavior.CLOSED)
    result = snippet.resolve_qr_source(_make_page(floating_qr_open_behavior=""))
    assert result["open"] is False


def test_resolve_qr_source_returns_none_when_neither_url_nor_image():
    snippet = QRCodeFloatingSnippet(url="", image=None)
    assert snippet.resolve_qr_source(_make_page(floating_qr_url="", floating_qr_image=None)) is None


def test_resolve_qr_source_page_without_any_floating_qr_attrs_falls_back_to_snippet():
    """A page with no floating_qr_* attributes at all uses snippet values via getattr fallback."""
    snippet = QRCodeFloatingSnippet(url="https://firefox.com", image=None)
    result = snippet.resolve_qr_source(types.SimpleNamespace())
    assert result == {"type": "qr", "value": "https://firefox.com", "open": True, "behavior": "open", "delay_ms": 3000}


def test_resolve_qr_source_open_is_false_when_dismissed_cookie_set():
    """When the dismissed cookie is present on the request, open is False regardless of the open behavior."""
    snippet = QRCodeFloatingSnippet(url="https://firefox.com", image=None)
    request = types.SimpleNamespace(COOKIES={"moz-qr-snippet-dismissed": "1"})
    result = snippet.resolve_qr_source(_make_page(), request)
    assert result["open"] is False


def test_resolve_qr_source_open_respects_open_behavior_when_dismissed_cookie_absent():
    """Without the dismissed cookie, open reflects the resolved open behavior."""
    snippet = QRCodeFloatingSnippet(url="https://firefox.com", image=None)
    request = types.SimpleNamespace(COOKIES={})
    result = snippet.resolve_qr_source(_make_page(), request)
    assert result["open"] is True


def test_resolve_qr_source_open_is_false_when_open_behavior_closed_and_no_cookie():
    """open_behavior=closed means open=False even when there is no dismissed cookie."""
    snippet = QRCodeFloatingSnippet(url="https://firefox.com", image=None, open_behavior=QROpenBehavior.CLOSED)
    request = types.SimpleNamespace(COOKIES={})
    result = snippet.resolve_qr_source(_make_page(), request)
    assert result["open"] is False


# ==========================================
# Section 1b: open_behavior + delay resolution
# ==========================================


def test_resolve_behavior_uses_snippet_open_behavior():
    """With no page override, the snippet's own open_behavior drives the result."""
    snippet = QRCodeFloatingSnippet(url="https://firefox.com", image=None, open_behavior=QROpenBehavior.OPEN)
    result = snippet.resolve_qr_source(_make_page())
    assert result["behavior"] == QROpenBehavior.OPEN
    assert result["open"] is True


def test_resolve_behavior_page_override_beats_snippet():
    """A non-blank page floating_qr_open_behavior wins over the snippet's open_behavior."""
    snippet = QRCodeFloatingSnippet(url="https://firefox.com", image=None, open_behavior=QROpenBehavior.OPEN)
    result = snippet.resolve_qr_source(_make_page(floating_qr_open_behavior=QROpenBehavior.CLOSED))
    assert result["behavior"] == QROpenBehavior.CLOSED
    assert result["open"] is False


def test_resolve_behavior_delayed_renders_closed():
    """DELAYED renders collapsed server-side (open=False); the JS opens it later."""
    snippet = QRCodeFloatingSnippet(url="https://firefox.com", image=None, open_behavior=QROpenBehavior.DELAYED)
    result = snippet.resolve_qr_source(_make_page())
    assert result["behavior"] == QROpenBehavior.DELAYED
    assert result["open"] is False


def test_resolve_behavior_dismissed_cookie_forces_closed_even_when_delayed():
    """The dismissed cookie collapses the snippet regardless of a DELAYED behavior."""
    snippet = QRCodeFloatingSnippet(url="https://firefox.com", image=None, open_behavior=QROpenBehavior.DELAYED)
    request = types.SimpleNamespace(COOKIES={"moz-qr-snippet-dismissed": "1"})
    result = snippet.resolve_qr_source(_make_page(), request)
    assert result["behavior"] == QROpenBehavior.CLOSED
    assert result["open"] is False


def test_resolve_delay_defaults_to_snippet_value():
    snippet = QRCodeFloatingSnippet(url="https://firefox.com", image=None, open_delay_ms=5000)
    result = snippet.resolve_qr_source(_make_page())
    assert result["delay_ms"] == 5000


def test_resolve_delay_page_override_wins():
    snippet = QRCodeFloatingSnippet(url="https://firefox.com", image=None, open_delay_ms=5000)
    result = snippet.resolve_qr_source(_make_page(floating_qr_open_delay_ms=1500))
    assert result["delay_ms"] == 1500


def test_resolve_delay_page_none_inherits_snippet():
    snippet = QRCodeFloatingSnippet(url="https://firefox.com", image=None, open_delay_ms=2000)
    result = snippet.resolve_qr_source(_make_page(floating_qr_open_delay_ms=None))
    assert result["delay_ms"] == 2000


# ==========================================
# Section 2: QRCodeFloatingSnippet.clean()
# ==========================================


def test_snippet_clean_raises_when_no_url_and_no_image(minimal_site):
    snippet = QRCodeFloatingSnippet(
        locale=Locale.objects.get(language_code="en-US"),
        heading="<p>Test</p>",
        url="",
        image=None,
    )
    with pytest.raises(ValidationError, match="Missing url or image"):
        snippet.clean()


def test_snippet_clean_passes_with_url_only(minimal_site):
    snippet = QRCodeFloatingSnippet(
        locale=Locale.objects.get(language_code="en-US"),
        url="https://firefox.com",
        image=None,
    )
    snippet.clean()  # should not raise


def test_snippet_clean_passes_with_image_only(minimal_site):
    image, _, _, _ = get_placeholder_images()
    snippet = QRCodeFloatingSnippet(
        locale=Locale.objects.get(language_code="en-US"),
        url="",
        image=image,
    )
    snippet.clean()  # should not raise


def test_snippet_clean_passes_with_both_url_and_image(minimal_site):
    image, _, _, _ = get_placeholder_images()
    snippet = QRCodeFloatingSnippet(
        locale=Locale.objects.get(language_code="en-US"),
        url="https://firefox.com",
        image=image,
    )
    snippet.clean()  # should not raise


# ==========================================
# Section 3: Page clean() validation
# ==========================================


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_page_clean_raises_when_both_floating_qr_url_and_image_set(get_page_fn, minimal_site):
    image, _, _, _ = get_placeholder_images()
    page = get_page_fn()
    page.show_qr_code_snippet = False
    page.show_floating_qr_code_snippet = True
    page.floating_qr_url = "https://override.example.com"
    page.floating_qr_image = image
    with pytest.raises(ValidationError, match="Only one of"):
        page.clean()


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_page_clean_passes_with_floating_qr_url_only(get_page_fn, minimal_site):
    page = get_page_fn()
    page.show_qr_code_snippet = False
    page.show_floating_qr_code_snippet = True
    page.floating_qr_url = "https://override.example.com"
    page.floating_qr_image = None
    page.clean()  # should not raise


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_page_clean_passes_with_floating_qr_image_only(get_page_fn, minimal_site):
    image, _, _, _ = get_placeholder_images()
    page = get_page_fn()
    page.show_qr_code_snippet = False
    page.show_floating_qr_code_snippet = True
    page.floating_qr_url = ""
    page.floating_qr_image = image
    page.clean()  # should not raise


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_page_clean_raises_when_open_behavior_set_but_flag_off(get_page_fn, minimal_site):
    page = get_page_fn()
    page.show_qr_code_snippet = False
    page.show_floating_qr_code_snippet = False
    page.floating_qr_open_behavior = QROpenBehavior.DELAYED
    with pytest.raises(ValidationError, match="can only be set"):
        page.clean()


@pytest.mark.parametrize("page_class", [ThanksPage, FreeFormPage2026, WhatsNewPage2026, DownloadPage])
def test_page_clean_raises_when_snippet_selected_but_flag_off(page_class):
    """clean() reads only the QR override fields, so unsaved page instances need no page tree."""
    page = page_class()
    page.show_floating_qr_code_snippet = False
    page.floating_qr_snippet = make_second_floating_snippet()
    with pytest.raises(ValidationError, match="can only be set"):
        page.clean()


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_page_clean_passes_when_open_behavior_blank_and_flag_off(get_page_fn, minimal_site):
    page = get_page_fn()
    page.show_qr_code_snippet = False
    page.show_floating_qr_code_snippet = False
    page.floating_qr_url = ""
    page.floating_qr_image = None
    page.floating_qr_open_behavior = ""
    page.floating_qr_open_delay_ms = None
    page.clean()  # should not raise


# ==========================================
# Section 4: Page rendering integration tests
# ==========================================


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_floating_qr_snippet_renders_when_flag_on(get_page_fn, minimal_site, rf):
    page = get_page_fn()
    page.show_floating_qr_code_snippet = True

    soup = BeautifulSoup(_serve_page(page, rf).content, "html.parser")
    assert_floating_qr_snippet_rendered(soup)


@pytest.mark.parametrize(
    "get_page_fn",
    PAGES_WITH_FLOATING_QR,
)
def test_floating_qr_snippet_does_not_render_when_flag_off(get_page_fn, minimal_site, rf):
    page = get_page_fn()
    page.show_floating_qr_code_snippet = False

    soup = BeautifulSoup(_serve_page(page, rf).content, "html.parser")
    assert not _get_floating_qr_aside(soup), "Floating QR <aside> should not render when show_floating_qr_code_snippet=False"


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_floating_snippet_renders_svg_for_url_source(get_page_fn, minimal_site, rf):
    """Default fixture snippet has a URL, so an SVG QR code should be rendered."""
    page = get_page_fn()
    page.show_floating_qr_code_snippet = True

    soup = BeautifulSoup(_serve_page(page, rf).content, "html.parser")
    assert_floating_qr_snippet_rendered(soup, svg=True)


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_floating_snippet_renders_img_for_image_override(get_page_fn, minimal_site, rf):
    """Setting page.floating_qr_image causes an <img> to render instead of an SVG."""
    image, _, _, _ = get_placeholder_images()
    page = get_page_fn()
    page.show_floating_qr_code_snippet = True
    page.floating_qr_image = image

    soup = BeautifulSoup(_serve_page(page, rf).content, "html.parser")
    assert_floating_qr_snippet_rendered(soup, svg=False)


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_floating_snippet_has_is_open_class_when_open_behavior_open(get_page_fn, minimal_site, rf):
    """Snippet fixture defaults to open_behavior=OPEN; aside should have the is-open class."""
    page = get_page_fn()
    page.show_floating_qr_code_snippet = True
    page.floating_qr_open_behavior = ""  # don't override; inherit the snippet's open behavior

    soup = BeautifulSoup(_serve_page(page, rf).content, "html.parser")
    assert_floating_qr_snippet_rendered(soup, open=True)


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_floating_snippet_no_is_open_class_when_page_open_behavior_closed(get_page_fn, minimal_site, rf):
    """Page floating_qr_open_behavior=CLOSED overrides the snippet's open behavior."""
    page = get_page_fn()
    page.show_floating_qr_code_snippet = True
    page.floating_qr_open_behavior = QROpenBehavior.CLOSED

    soup = BeautifulSoup(_serve_page(page, rf).content, "html.parser")
    assert_floating_qr_snippet_rendered(soup, open=False)


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_floating_snippet_delayed_renders_closed_with_data_attrs(get_page_fn, minimal_site, rf):
    """A DELAYED override renders collapsed and exposes the behavior + delay for the JS."""
    page = get_page_fn()
    page.show_floating_qr_code_snippet = True
    page.floating_qr_open_behavior = QROpenBehavior.DELAYED
    page.floating_qr_open_delay_ms = 1500

    soup = BeautifulSoup(_serve_page(page, rf).content, "html.parser")
    assert_floating_qr_snippet_rendered(soup, open=False)
    aside = _get_floating_qr_aside(soup)
    assert aside["data-open-behavior"] == "delayed"
    assert aside["data-open-delay"] == "1500"


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_floating_snippet_uses_page_selected_snippet(get_page_fn, minimal_site, rf):
    """A snippet selected on the page replaces the locale's live snippet."""
    page = get_page_fn()
    page.show_floating_qr_code_snippet = True
    page.floating_qr_snippet = make_second_floating_snippet()

    soup = BeautifulSoup(_serve_page(page, rf).content, "html.parser")
    aside = _get_floating_qr_aside(soup)
    assert aside, "Floating QR code snippet <aside> should be rendered"
    assert "Scan for the app" in aside.get_text()
    assert "Get Firefox on your phone" not in aside.get_text()


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_floating_snippet_takes_precedence_over_non_floating(get_page_fn, minimal_site, rf):
    """When both flags are True, only the floating snippet renders (template uses elif)."""
    page = get_page_fn()
    page.show_floating_qr_code_snippet = True
    page.show_qr_code_snippet = True

    soup = BeautifulSoup(_serve_page(page, rf).content, "html.parser")
    assert_floating_qr_snippet_rendered(soup)
    assert not soup.find("aside", class_="fl-qr-code-snippet"), "Non-floating snippet should not also render"


# ==========================================
# Section 5: Template tag tests
# ==========================================


def test_floating_snippet_tag_returns_context_dict(minimal_site):
    get_floating_qr_code_snippet()
    locale = Locale.objects.get(language_code="en-US")
    context = {"page": types.SimpleNamespace(locale=locale)}
    result = floating_snippet_tag(context)
    assert result is not None
    assert set(result.keys()) == {"heading", "content", "qr"}


def test_floating_snippet_tag_returns_none_when_no_snippet_exists(minimal_site):
    QRCodeFloatingSnippet.objects.all().delete()
    locale = Locale.objects.get(language_code="en-US")
    context = {"page": types.SimpleNamespace(locale=locale)}
    assert floating_snippet_tag(context) is None


def test_floating_snippet_tag_uses_self_locale_as_fallback(minimal_site):
    """Falls back to context["self"].locale when context["page"] is absent."""
    get_floating_qr_code_snippet()
    locale = Locale.objects.get(language_code="en-US")
    context = {"self": types.SimpleNamespace(locale=locale)}
    result = floating_snippet_tag(context)
    assert result is not None
    assert set(result.keys()) == {"heading", "content", "qr"}


def test_floating_snippet_tag_returns_none_when_no_locale_in_context(minimal_site):
    get_floating_qr_code_snippet()  # ensure a snippet exists
    assert floating_snippet_tag({}) is None


def test_floating_snippet_tag_applies_page_overrides(minimal_site):
    """Page floating_qr_url override is reflected in the returned dict."""
    get_floating_qr_code_snippet()
    locale = Locale.objects.get(language_code="en-US")
    page = types.SimpleNamespace(
        locale=locale,
        floating_qr_url="https://override.example.com",
        floating_qr_image=None,
        floating_qr_open_behavior="",
    )
    result = floating_snippet_tag({"page": page})
    assert result["qr"]["value"] == "https://override.example.com"


def test_floating_snippet_tag_no_page_overrides_when_page_missing(minimal_site):
    """When only self is in context, no page overrides are applied."""
    get_floating_qr_code_snippet()
    locale = Locale.objects.get(language_code="en-US")
    context = {"self": types.SimpleNamespace(locale=locale)}
    result = floating_snippet_tag(context)
    assert result is not None
    assert result["qr"] is not None


# ==========================================
# Section 6: QRCodeFloatingSnippet.build_context unit tests
# ==========================================
# These tests use unsaved QRCodeFloatingSnippet instances (no DB write needed).


def _make_real_snippet(**kwargs):
    defaults = {"url": "https://www.firefox.com/mobile/", "image": None, "heading": "", "content": ""}
    defaults.update(kwargs)
    return QRCodeFloatingSnippet(**defaults)


def test_build_context_returns_expected_keys():
    snippet = _make_real_snippet()
    result = snippet.build_context(_make_page())
    assert set(result.keys()) == {"heading", "content", "qr"}


def test_build_context_qr_matches_resolve_qr_source():
    snippet = _make_real_snippet()
    page = _make_page()
    result = snippet.build_context(page)
    assert result["qr"] == snippet.resolve_qr_source(page)


def test_build_context_heading_and_content_from_snippet():
    snippet = _make_real_snippet(heading="<p>Scan me</p>", content="<p>Download Firefox</p>")
    result = snippet.build_context(_make_page())
    assert result["heading"] == "<p>Scan me</p>"
    assert result["content"] == "<p>Download Firefox</p>"


def test_build_context_qr_is_none_when_no_url_or_image():
    snippet = _make_real_snippet(url="", image=None)
    result = snippet.build_context(_make_page())
    assert result["qr"] is None


def test_build_context_with_no_page_falls_back_to_snippet():
    snippet = _make_real_snippet(url="https://firefox.com")
    result = snippet.build_context()
    assert result["qr"] == {"type": "qr", "value": "https://firefox.com", "open": True, "behavior": "open", "delay_ms": 3000}


# ==========================================
# Section 7: get_context() context variable tests
# ==========================================


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_get_context_sets_floating_qr_snippet_when_flag_on(get_page_fn, minimal_site, rf):
    page = get_page_fn()
    page.show_floating_qr_code_snippet = True
    request = rf.get(page.get_full_url())
    context = page.get_context(request)
    assert "floating_qr_snippet" in context
    assert set(context["floating_qr_snippet"].keys()) == {"heading", "content", "qr"}


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_get_context_no_floating_qr_snippet_when_flag_off(get_page_fn, minimal_site, rf):
    page = get_page_fn()
    page.show_floating_qr_code_snippet = False
    request = rf.get(page.get_full_url())
    context = page.get_context(request)
    assert "floating_qr_snippet" not in context


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_get_context_no_floating_qr_snippet_when_no_live_snippet(get_page_fn, minimal_site, rf):
    page = get_page_fn()
    QRCodeFloatingSnippet.objects.all().delete()
    page.show_floating_qr_code_snippet = True
    request = rf.get(page.get_full_url())
    context = page.get_context(request)
    assert "floating_qr_snippet" not in context


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_get_context_floating_qr_snippet_open_is_false_when_dismissed_cookie_set(get_page_fn, minimal_site, rf):
    """When the dismissed cookie is set, the qr.open value in context is False."""
    page = get_page_fn()
    page.show_floating_qr_code_snippet = True
    rf.cookies["moz-qr-snippet-dismissed"] = "1"
    request = rf.get(page.get_full_url())
    context = page.get_context(request)
    assert context["floating_qr_snippet"]["qr"]["open"] is False
    rf.cookies.pop("moz-qr-snippet-dismissed", None)


# ==========================================
# Section 8: Cookie-based hiding (integration)
# ==========================================


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_floating_snippet_renders_collapsed_when_dismissed_cookie_set(get_page_fn, minimal_site, rf):
    """When the dismissed cookie is set, the snippet renders but starts collapsed (no is-open)."""
    page = get_page_fn()
    page.show_floating_qr_code_snippet = True
    rf.cookies["moz-qr-snippet-dismissed"] = "1"
    soup = BeautifulSoup(_serve_page(page, rf).content, "html.parser")
    assert_floating_qr_snippet_rendered(soup, open=False)
    rf.cookies.pop("moz-qr-snippet-dismissed", None)


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_floating_snippet_renders_open_without_dismissed_cookie(get_page_fn, minimal_site, rf):
    """Without the dismissed cookie, the snippet renders open when the open behavior is open."""
    page = get_page_fn()
    page.show_floating_qr_code_snippet = True
    soup = BeautifulSoup(_serve_page(page, rf).content, "html.parser")
    assert_floating_qr_snippet_rendered(soup, open=True)


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_floating_snippet_close_button_shows_subtract_icon_when_open(get_page_fn, minimal_site, rf):
    """When the snippet starts open, the toggle button shows the subtract (collapse) icon."""
    page = get_page_fn()
    page.show_floating_qr_code_snippet = True
    page.floating_qr_open_behavior = ""  # inherit the snippet fixture's open behavior

    soup = BeautifulSoup(_serve_page(page, rf).content, "html.parser")
    assert_floating_qr_snippet_rendered(soup, open=True)


@pytest.mark.parametrize("get_page_fn", PAGES_WITH_FLOATING_QR)
def test_floating_snippet_close_button_shows_add_icon_when_closed(get_page_fn, minimal_site, rf):
    """When the snippet starts closed, the toggle button shows the add (expand) icon."""
    page = get_page_fn()
    page.show_floating_qr_code_snippet = True
    page.floating_qr_open_behavior = QROpenBehavior.CLOSED

    soup = BeautifulSoup(_serve_page(page, rf).content, "html.parser")
    assert_floating_qr_snippet_rendered(soup, open=False)


# ==========================================
# Section 9: QRCodeFloatingSnippetMixin.override_translatable_fields
# ==========================================


@pytest.mark.parametrize("page_class", [ThanksPage, FreeFormPage2026, WhatsNewPage2026])
def test_qr_mixin_override_translatable_fields_includes_slug_and_qr_fields(page_class):
    """Pages using QRCodeFloatingSnippetMixin must include slug (from AbstractSpringfieldCMSPage)
    alongside the QR-specific synchronized fields."""
    field_names = {f.field_name for f in page_class.override_translatable_fields}
    assert "slug" in field_names
    assert "floating_qr_snippet" in field_names
    assert "floating_qr_url" in field_names
    assert "floating_qr_image" in field_names
    assert "floating_qr_open_behavior" in field_names
    assert "floating_qr_open_delay_ms" in field_names


def test_freeformpage2026_still_syncs_its_own_fields():
    """Regression: spreading the QR mixin list must not clobber the page's own SynchronizedFields."""
    field_names = {f.field_name for f in FreeFormPage2026.override_translatable_fields}
    assert "pre_footer_image" in field_names


def test_whatsnewpage2026_still_syncs_its_own_fields():
    """Regression: spreading the QR mixin list must not clobber the page's own SynchronizedFields."""
    field_names = {f.field_name for f in WhatsNewPage2026.override_translatable_fields}
    assert "version" in field_names
    assert "pre_footer_image" in field_names


# ==========================================
# Section 10: QRCodeFloatingSnippet.get_for_page
# ==========================================


def test_get_for_page_returns_selected_snippet(minimal_site):
    get_floating_qr_code_snippet()
    selected = make_second_floating_snippet()
    page = types.SimpleNamespace(floating_qr_snippet=selected)
    assert QRCodeFloatingSnippet.get_for_page(page, Locale.get_default()) == selected


def test_get_for_page_falls_back_to_live_snippet_when_selection_not_live(minimal_site):
    live_snippet = get_floating_qr_code_snippet()
    not_live = QRCodeFloatingSnippet.objects.create(
        locale=Locale.get_default(),
        heading="<p>Hidden draft</p>",
        url="https://example.com/selected-qr",
        live=False,
    )
    page = types.SimpleNamespace(floating_qr_snippet=not_live)
    assert QRCodeFloatingSnippet.get_for_page(page, Locale.get_default()) == live_snippet


def test_get_for_page_falls_back_to_live_snippet_without_selection(minimal_site):
    live_snippet = get_floating_qr_code_snippet()
    page = types.SimpleNamespace(floating_qr_snippet=None)
    assert QRCodeFloatingSnippet.get_for_page(page, Locale.get_default()) == live_snippet


def test_get_for_page_returns_translation_of_selected_snippet(minimal_site):
    """With the translation's locale active, the page's selection resolves to that translation."""
    fr_locale = Locale.objects.get(language_code="fr")
    selected = make_second_floating_snippet()
    fr_translation = QRCodeFloatingSnippet.objects.create(
        translation_key=selected.translation_key,
        locale=fr_locale,
        heading="<p>Scannez le code QR</p>",
        url="https://example.com/fr-qr",
        live=True,
    )
    page = types.SimpleNamespace(floating_qr_snippet=selected)
    with translation.override("fr"):
        assert QRCodeFloatingSnippet.get_for_page(page, fr_locale) == fr_translation


def test_get_for_page_falls_back_to_live_snippet_when_translation_missing(minimal_site):
    """A selection with no translation in the active locale falls back to that locale's live snippet."""
    fr_locale = Locale.objects.get(language_code="fr")
    fr_live = QRCodeFloatingSnippet.objects.create(
        locale=fr_locale,
        heading="<p>Code QR pour le Français</p>",
        url="https://example.com/fr",
        live=True,
    )
    page = types.SimpleNamespace(floating_qr_snippet=make_second_floating_snippet())
    with translation.override("fr"):
        assert QRCodeFloatingSnippet.get_for_page(page, fr_locale) == fr_live


def test_get_for_page_falls_back_to_live_snippet_when_translation_not_live(minimal_site):
    """A draft translation of the selection doesn't render; fall back to the locale's live snippet."""
    fr_locale = Locale.objects.get(language_code="fr")
    fr_live = QRCodeFloatingSnippet.objects.create(
        locale=fr_locale,
        heading="<p>Code QR pour le Français</p>",
        url="https://example.com/fr",
        live=True,
    )
    selected = make_second_floating_snippet()
    QRCodeFloatingSnippet.objects.create(
        translation_key=selected.translation_key,
        locale=fr_locale,
        heading="<p>Brouillon non publié</p>",
        url="https://example.com/fr-draft",
        live=False,
    )
    page = types.SimpleNamespace(floating_qr_snippet=selected)
    with translation.override("fr"):
        assert QRCodeFloatingSnippet.get_for_page(page, fr_locale) == fr_live
