# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import re
from collections.abc import Callable, Iterable
from itertools import count, groupby
from typing import NamedTuple
from unittest.mock import patch
from uuid import uuid4

from django.contrib import messages
from django.contrib.messages import get_messages
from django.http import HttpResponse
from django.test import RequestFactory

import pytest
from bs4 import BeautifulSoup, Tag
from wagtail.models import Page

from springfield.cms.fixtures.block_factories import cards_list_item, download_button, heading_value, show_to_value
from springfield.cms.fixtures.request_factories import build_page_save_request
from springfield.cms.models import (
    ArticleThemePage,
    DownloadPage,
    HomePage,
    ReferralGetFirefoxPage,
    ReferralHubPage,
    ShareFirefoxPage,
    SmartWindowExplainerPage,
    ThanksPage,
)
from springfield.cms.wagtail_hooks import warn_about_leading_conditional_blocks
from springfield.firefox.referral import crypto

pytestmark = [pytest.mark.django_db]

HEADING_TAGS = ["h1", "h2", "h3", "h4", "h5", "h6"]
REFERRAL_ID = "TEST23456X000000"
FIREFOX_ONLY = show_to_value(firefox="is-firefox")
STREAM_BLOCK_POSITION = re.compile(r"^(upper-|lower-)?block-\d+-")


# Each heading block has one download button. Its data-cta-position records the block's
# position as "<prefix><n>-<block_type>.…".


def download_buttons() -> list[dict]:
    return [download_button(str(uuid4()), "Download", "download")]


def buttons_item() -> dict:
    return {"type": "buttons", "id": str(uuid4()), "value": download_buttons()}


def heading_settings(show_to: dict | None) -> dict:
    return {"show_to": show_to or show_to_value()}


def kit_intro_item(heading_text: str, show_to: dict | None = None) -> dict:
    return {
        "type": "intro",
        "id": str(uuid4()),
        "value": {"settings": heading_settings(show_to), "heading": heading_value("kit", heading_text), "buttons": download_buttons()},
    }


def intro_item(heading_text: str, show_to: dict | None = None) -> dict:
    return {
        "type": "intro",
        "id": str(uuid4()),
        "value": {
            "settings": heading_settings(show_to),
            "heading": heading_value("intro", heading_text),
            "content": [buttons_item()],
        },
    }


def kit_banner_item(heading_text: str, show_to: dict | None = None) -> dict:
    """Build a kit banner for both layouts. The homepage uses ``buttons``. The referral hub uses ``content``."""
    return {
        "type": "kit_banner",
        "id": str(uuid4()),
        "value": {
            "settings": heading_settings(show_to),
            "heading": heading_value("banner", heading_text),
            "buttons": download_buttons(),
            "content": [buttons_item()],
        },
    }


def section_item(heading_text: str, show_to: dict | None = None) -> dict:
    return {
        "type": "section",
        "id": str(uuid4()),
        "value": {
            "settings": heading_settings(show_to),
            "heading": heading_value("section", heading_text),
            "content": [],
            "cta": download_buttons(),
        },
    }


def headingless_section_item(inner_heading_text: str) -> dict:
    """Leave the section heading blank so the card heading reveals the section's level."""
    item = section_item("")
    item["value"]["heading"]["heading_text"] = ""
    item["value"]["content"] = [cards_list_item(heading_text=inner_heading_text)]
    return item


def download_support_item() -> dict:
    """ThanksPage cannot be saved without one."""
    return {"type": "download_support", "id": str(uuid4()), "value": None}


# Page layouts without conditional blocks.


class PageLayout(NamedTuple):
    page_class: type
    streams: dict
    positions: list
    heading_tags: dict
    inner_heading_tag: str


def kit_page_streams() -> dict[str, list[dict]]:
    return {
        "upper_content": [kit_intro_item("First"), cards_list_item(heading_text="Card"), kit_intro_item("Second")],
        "lower_content": [kit_banner_item("Third"), kit_banner_item("Fourth")],
    }


KIT_PAGE_POSITIONS = [
    "upper-block-1-intro",
    "upper-block-2-cards_list",
    "upper-block-3-intro",
    "lower-block-1-kit_banner",
    "lower-block-2-kit_banner",
]
FOUR_HEADING_TAGS = {"First": "h1", "Second": "h2", "Third": "h2", "Fourth": "h2"}
TWO_HEADING_TAGS = {"First": "h1", "Second": "h2"}

LAYOUTS = {
    "home": PageLayout(HomePage, kit_page_streams(), KIT_PAGE_POSITIONS, FOUR_HEADING_TAGS, "h2"),
    "referral_get_firefox": PageLayout(ReferralGetFirefoxPage, kit_page_streams(), KIT_PAGE_POSITIONS, FOUR_HEADING_TAGS, "h2"),
    "share_firefox": PageLayout(ShareFirefoxPage, kit_page_streams(), KIT_PAGE_POSITIONS, FOUR_HEADING_TAGS, "h2"),
    "referral_hub": PageLayout(
        ReferralHubPage,
        {"lower_content": [intro_item("First"), cards_list_item(heading_text="Card"), kit_banner_item("Second")]},
        ["lower-block-1-intro", "lower-block-2-cards_list", "lower-block-3-kit_banner"],
        TWO_HEADING_TAGS,
        "h2",
    ),
    "smart_window_explainer": PageLayout(
        SmartWindowExplainerPage,
        {
            "upper_content": [intro_item("First"), cards_list_item(heading_text="Card"), intro_item("Second")],
            "content": [intro_item("Third"), cards_list_item(heading_text="Lower card"), intro_item("Fourth")],
        },
        [
            "upper-block-1-intro",
            "upper-block-2-cards_list",
            "upper-block-3-intro",
            "lower-block-1-intro",
            "lower-block-2-cards_list",
            "lower-block-3-intro",
        ],
        FOUR_HEADING_TAGS,
        "h2",
    ),
    "smart_window_explainer_without_upper_content": PageLayout(
        SmartWindowExplainerPage,
        {"content": [intro_item("First"), cards_list_item(heading_text="Card"), intro_item("Second")]},
        ["lower-block-1-intro", "lower-block-2-cards_list", "lower-block-3-intro"],
        TWO_HEADING_TAGS,
        "h2",
    ),
    "article_theme": PageLayout(
        ArticleThemePage,
        {
            "upper_content": [intro_item("First"), intro_item("Second")],
            "content": [intro_item("Third"), headingless_section_item("Card"), intro_item("Fourth")],
        },
        ["upper-block-1-intro", "upper-block-2-intro", "lower-block-1-intro", "lower-block-2-section", "lower-block-3-intro"],
        FOUR_HEADING_TAGS,
        "h2",
    ),
    "article_theme_without_upper_content": PageLayout(
        ArticleThemePage,
        {"content": [intro_item("First"), headingless_section_item("Card"), intro_item("Second")]},
        ["block-1-intro", "block-2-section", "block-3-intro"],
        TWO_HEADING_TAGS,
        "h2",
    ),
    "thanks": PageLayout(
        ThanksPage,
        {"content": [section_item("First"), headingless_section_item("Card"), download_support_item(), section_item("Second")]},
        ["block-1-section", "block-2-section", "block-4-section"],
        TWO_HEADING_TAGS,
        "h2",
    ),
    "download": PageLayout(
        DownloadPage,
        {"content": [section_item("First"), headingless_section_item("Card"), section_item("Second")]},
        ["block-1-section", "block-2-section", "block-3-section"],
        {"First": "h2", "Second": "h3"},
        "h3",
    ),
}


@pytest.fixture(autouse=True)
def visitor_in_referral_country():
    with patch("springfield.cms.models.pages.get_country_from_request", return_value="US"):
        yield


@pytest.fixture
def cms_page_factory(minimal_site):
    """Return a page factory. It publishes the given page class and streams under the site root."""
    slugs = count(1)

    def create_page(page_class: type[Page], **streams: list[dict]) -> Page:
        slug = f"heading-levels-page-{next(slugs)}"
        extra_fields = {"platform": "windows", "subheading": "<p>Subheading</p>"} if page_class is DownloadPage else {}
        page = page_class(title=slug, slug=slug, **extra_fields, **streams)
        minimal_site.root_page.add_child(instance=page)
        page.save_revision().publish()
        page.refresh_from_db()
        return page

    return create_page


@pytest.fixture
def serve_cms_page(client):
    """Return a function that fetches pages with the query string required by each page type."""
    query_strings = {
        ReferralHubPage: f"?ref_key={REFERRAL_ID}",
        ReferralGetFirefoxPage: f"?invitation={crypto.referral_id_to_invite_code(REFERRAL_ID)}",
    }

    def serve(page: Page) -> HttpResponse:
        response = client.get(page.url + query_strings.get(type(page), ""))
        assert response.status_code == 200
        return response

    return serve


def main_content(response: HttpResponse) -> Tag:
    return BeautifulSoup(response.content, "html.parser").find(class_="fl-main")


def block_positions(main: Tag) -> list[str]:
    """Return the block portion of each data-cta-position in the main content.

    Collapse consecutive repeats for the same block. Skip positions set by the page template,
    such as "primary cta" on DownloadPage.
    """
    tags = main.find_all(attrs={"data-cta-position": STREAM_BLOCK_POSITION})
    positions = [tag["data-cta-position"].split(".")[0] for tag in tags]
    return [position for position, _ in groupby(positions)]


def heading_tag_names(main: Tag, texts: Iterable[str]) -> dict[str, str]:
    tag_names = {}
    for text in texts:
        matches = main.find_all(lambda tag, text=text: tag.name in HEADING_TAGS and tag.get_text(strip=True) == text)
        assert len(matches) == 1, f"expected one heading {text!r}, found {len(matches)}"
        tag_names[text] = matches[0].name
    return tag_names


def save_hook_warnings(page: Page, rf: RequestFactory) -> list[str]:
    """Return the warnings editors see after saving ``page`` in the admin."""
    request = build_page_save_request(rf, page)
    warn_about_leading_conditional_blocks(request, page)
    return [str(message) for message in get_messages(request) if message.level == messages.WARNING]


# Pages without conditional blocks


@pytest.mark.parametrize("layout_id", LAYOUTS)
def test_stream_block_positions_and_heading_tags(cms_page_factory, layout_id, serve_cms_page):
    layout = LAYOUTS[layout_id]

    main = main_content(serve_cms_page(cms_page_factory(layout.page_class, **layout.streams)))

    assert block_positions(main) == layout.positions
    assert heading_tag_names(main, layout.heading_tags) == layout.heading_tags
    assert heading_tag_names(main, ["Card"]) == {"Card": layout.inner_heading_tag}
    # Counting the h1 DownloadPage renders above its stream, every layout renders exactly one h1.
    assert len(main.find_all("h1")) == 1


# Pages leading with conditional blocks


def conditional_then_unconditional(make_item: Callable[..., dict]) -> list[dict]:
    return [make_item("Conditional 1", FIREFOX_ONLY), make_item("Conditional 2", FIREFOX_ONLY), make_item("Everyone"), make_item("Later")]


TOP_LEVEL_HEADING_TAGS = {"Conditional 1": "h1", "Conditional 2": "h1", "Everyone": "h2", "Later": "h2"}


def build_conditional_run_across_home_page_streams() -> dict[str, list[dict]]:
    return {
        "upper_content": [kit_intro_item("Conditional 1", FIREFOX_ONLY)],
        "lower_content": [kit_banner_item("Conditional 2", FIREFOX_ONLY), kit_banner_item("Everyone")],
    }


@pytest.mark.parametrize(
    "page_class, streams, expected_tags",
    [
        pytest.param(HomePage, {"upper_content": conditional_then_unconditional(kit_intro_item)}, TOP_LEVEL_HEADING_TAGS, id="home"),
        pytest.param(
            ReferralGetFirefoxPage,
            {"upper_content": conditional_then_unconditional(kit_intro_item)},
            TOP_LEVEL_HEADING_TAGS,
            id="referral_get_firefox",
        ),
        pytest.param(ShareFirefoxPage, {"upper_content": conditional_then_unconditional(kit_intro_item)}, TOP_LEVEL_HEADING_TAGS, id="share_firefox"),
        pytest.param(ReferralHubPage, {"lower_content": conditional_then_unconditional(intro_item)}, TOP_LEVEL_HEADING_TAGS, id="referral_hub"),
        pytest.param(ArticleThemePage, {"content": conditional_then_unconditional(intro_item)}, TOP_LEVEL_HEADING_TAGS, id="article_theme"),
        pytest.param(
            ThanksPage,
            {"content": [*conditional_then_unconditional(section_item), download_support_item()]},
            TOP_LEVEL_HEADING_TAGS,
            id="thanks",
        ),
        pytest.param(
            DownloadPage,
            {"content": conditional_then_unconditional(section_item)},
            {"Conditional 1": "h2", "Conditional 2": "h2", "Everyone": "h3", "Later": "h3"},
            id="download",
        ),
        pytest.param(
            SmartWindowExplainerPage,
            {"upper_content": conditional_then_unconditional(intro_item)},
            TOP_LEVEL_HEADING_TAGS,
            id="smart_window_explainer",
        ),
        pytest.param(
            HomePage,
            {
                "upper_content": [kit_intro_item("Conditional 1", FIREFOX_ONLY), kit_intro_item("Conditional 2", FIREFOX_ONLY)],
                "lower_content": [kit_banner_item("Everyone"), kit_banner_item("Later")],
            },
            TOP_LEVEL_HEADING_TAGS,
            id="home_conditional_upper_content_unconditional_lower_content",
        ),
        pytest.param(
            HomePage,
            build_conditional_run_across_home_page_streams(),
            {"Conditional 1": "h1", "Conditional 2": "h1", "Everyone": "h2"},
            id="home_conditional_run_across_upper_and_lower_content",
        ),
    ],
)
def test_every_leading_conditional_heading_block_takes_the_top_level(cms_page_factory, expected_tags, page_class, serve_cms_page, streams):
    response = serve_cms_page(cms_page_factory(page_class, **streams))

    assert heading_tag_names(main_content(response), expected_tags) == expected_tags


def test_download_page_leading_with_conditional_blocks_keeps_a_single_h1(cms_page_factory, serve_cms_page):
    response = serve_cms_page(cms_page_factory(DownloadPage, content=conditional_then_unconditional(section_item)))

    assert len(main_content(response).find_all("h1")) == 1


# Editor warning


def two_conditional_items(make_item: Callable[..., dict]) -> list[dict]:
    return [make_item("Conditional 1", FIREFOX_ONLY), make_item("Conditional 2", FIREFOX_ONLY)]


@pytest.mark.parametrize(
    "page_class, streams",
    [
        pytest.param(HomePage, {"upper_content": two_conditional_items(kit_intro_item)}, id="home"),
        pytest.param(ReferralGetFirefoxPage, {"upper_content": two_conditional_items(kit_intro_item)}, id="referral_get_firefox"),
        pytest.param(ShareFirefoxPage, {"upper_content": two_conditional_items(kit_intro_item)}, id="share_firefox"),
        pytest.param(ReferralHubPage, {"lower_content": two_conditional_items(intro_item)}, id="referral_hub"),
        pytest.param(ArticleThemePage, {"content": two_conditional_items(intro_item)}, id="article_theme"),
        pytest.param(ThanksPage, {"content": [*two_conditional_items(section_item), download_support_item()]}, id="thanks"),
        pytest.param(SmartWindowExplainerPage, {"upper_content": two_conditional_items(intro_item)}, id="smart_window_explainer"),
        pytest.param(HomePage, build_conditional_run_across_home_page_streams(), id="home_conditional_run_across_upper_and_lower_content"),
    ],
)
def test_editor_is_warned_when_page_leads_with_conditional_blocks(cms_page_factory, page_class, rf, streams):
    page = cms_page_factory(page_class, **streams)

    warnings = save_hook_warnings(page, rf)

    assert len(warnings) == 1
    assert "leads with 2 conditional blocks" in warnings[0]


def test_editor_is_not_warned_when_home_page_conditional_heading_follows_an_unconditional_one(cms_page_factory, rf):
    page = cms_page_factory(
        HomePage,
        upper_content=[kit_intro_item("Everyone")],
        lower_content=[kit_banner_item("Firefox users", FIREFOX_ONLY)],
    )

    warnings = save_hook_warnings(page, rf)

    assert warnings == []


def test_editor_is_not_warned_when_download_page_leads_with_conditional_blocks(cms_page_factory, rf):
    page = cms_page_factory(DownloadPage, content=two_conditional_items(section_item))

    warnings = save_hook_warnings(page, rf)

    assert warnings == []
