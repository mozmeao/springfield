# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import json

from django.urls import reverse

import pytest
from bs4 import BeautifulSoup

from springfield.cms.tests.factories import SimpleRichTextPageFactory


@pytest.fixture
def usage(make_image, make_reference, root_page):
    """Dark images titled Hero and Logo, each on its own page, and a light Hero that is the light twin of the dark Hero."""
    usage = {key: make_image(title=title) for key, title in [("dark_hero", "Hero"), ("dark_logo", "Logo"), ("light_hero", "Hero")]}
    usage["dark_hero_page"] = SimpleRichTextPageFactory(parent=root_page, slug="hero", title="Hero page")
    usage["dark_logo_page"] = SimpleRichTextPageFactory(parent=root_page, slug="logo", title="Logo page")
    make_reference(usage["dark_hero"], usage["dark_hero_page"], "featured_image_dark_mode")
    make_reference(usage["light_hero"], usage["dark_hero_page"], "featured_image")
    make_reference(usage["dark_logo"], usage["dark_logo_page"], "featured_image_dark_mode")
    return usage


def chooser_html(admin_client, url_name="wagtailimages_chooser:choose", **params):
    """The chooser's HTML: the `html` of the choose view's JSON, or the results view's body."""
    response = admin_client.get(reverse(url_name), params)
    assert response.status_code == 200
    html = json.loads(response.content)["html"] if url_name.endswith(":choose") else response.content
    return BeautifulSoup(html, "html.parser")


def listed_image_pks(admin_client, url_name="wagtailimages_chooser:choose", **params):
    links = chooser_html(admin_client, url_name, **params).select("a[href*='/chosen/']")
    return {int(link["href"].split("/chosen/")[1].strip("/")) for link in links}


def test_chooser_filters_by_mode(admin_client, usage):
    assert listed_image_pks(admin_client, mode="dark") == {usage["dark_hero"].pk, usage["dark_logo"].pk}


def test_chooser_results_view_keeps_the_filter(admin_client, usage):
    pks = listed_image_pks(admin_client, "wagtailimages_chooser:choose_results", mode="light", p=1)
    assert pks == {usage["light_hero"].pk}


def test_chooser_search_and_usage_filter_combine(admin_client, usage):
    assert listed_image_pks(admin_client, q="Hero", mode="dark") == {usage["dark_hero"].pk}


def test_chooser_filters_by_the_tree_of_pages_matching_a_title(admin_client, usage):
    assert listed_image_pks(admin_client, used_under="logo") == {usage["dark_logo"].pk}


def test_chooser_renders_the_usage_filter_fields_in_the_filters_dropdown(admin_client, usage):
    dropdown = chooser_html(admin_client).select_one("#chooser-filters-drilldown")

    assert dropdown.select_one("select[name='mode'][data-chooser-modal-search-filter]") is not None
    assert dropdown.select_one("select[name='language'][data-chooser-modal-search-filter]") is not None
    assert dropdown.select_one("input[name='used_under'][data-chooser-modal-search-filter]") is not None
    assert dropdown.select_one("input[name='q']") is None


def test_chooser_page_title_filter_without_matches_lists_no_images(admin_client, usage):
    assert listed_image_pks(admin_client, used_under="no such page") == set()


def test_chooser_results_mark_the_active_dropdown_filters(admin_client, usage):
    soup = chooser_html(admin_client, "wagtailimages_chooser:choose_results", mode="dark", used_under="", p=1)

    assert [marker["data-w-active-filter-id"] for marker in soup.select("[data-w-active-filter-id]")] == ["id_mode"]
