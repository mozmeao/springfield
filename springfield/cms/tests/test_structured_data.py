# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Tests for the JSON-LD graph CMS pages describe themselves with, and the
breadcrumb ancestors it is built from."""

import json

from django.conf import settings

import pytest
from bs4 import BeautifulSoup
from wagtail.models import Page, PageViewRestriction

from springfield.cms.fixtures.homepage_fixtures import get_home_test_page
from springfield.cms.structured_data import ORGANIZATION_ID, SOFTWARE_APPLICATION_ID, WEBSITE_ID, get_json_ld_node
from springfield.cms.tests.factories import (
    ArticleDetailPageFactory,
    ArticleIndexPageFactory,
    DownloadIndexPageFactory,
    DownloadPageFactory,
    WhatsNewIndexPageFactory,
    WhatsNewPage2026Factory,
)
from springfield.firefox.firefox_details import firefox_desktop

pytestmark = [pytest.mark.django_db]


def get_json_ld_types(json_ld_data):
    return [node["@type"] for node in json_ld_data["@graph"]]


# ---------------------------------------------------------------------------
# get_json_ld_data() on AbstractSpringfieldCMSPage and its overrides
# ---------------------------------------------------------------------------


def test_json_ld_data_describes_the_website_page_and_breadcrumbs(tiny_localized_site, rf):
    home = Page.objects.get(locale__language_code="en-US", slug="home")
    test_page = home.get_children().get(slug="test-page")
    child_page = test_page.get_children().get(slug="child-page").specific
    child_page.search_description = "A child page"
    child_page.save_revision().publish()
    child_page.refresh_from_db()
    expected_url = f"{settings.CANONICAL_URL}/en-US/test-page/child-page/"

    json_ld_data = child_page.get_json_ld_data(rf.get(child_page.get_full_url()))

    assert json_ld_data["@context"] == "https://schema.org"
    assert get_json_ld_types(json_ld_data) == ["WebSite", "WebPage", "BreadcrumbList"]

    website = get_json_ld_node(json_ld_data, "WebSite")
    assert website["@id"] == WEBSITE_ID
    assert website["publisher"] == {"@id": ORGANIZATION_ID}

    webpage = get_json_ld_node(json_ld_data, "WebPage")
    breadcrumb_list = get_json_ld_node(json_ld_data, "BreadcrumbList")
    assert webpage["@id"] == f"{expected_url}#webpage"
    assert webpage["url"] == expected_url
    assert webpage["name"] == child_page.title
    assert webpage["description"] == "A child page"
    assert webpage["inLanguage"] == "en-US"
    assert webpage["dateModified"] == child_page.last_published_at.isoformat()
    assert webpage["primaryImageOfPage"] == f"{settings.CANONICAL_URL}/media/img/firefox/flare/og.png"
    assert webpage["isPartOf"] == {"@id": WEBSITE_ID}
    assert webpage["publisher"] == {"@id": ORGANIZATION_ID}
    assert webpage["breadcrumb"] == {"@id": breadcrumb_list["@id"]}

    expected_breadcrumb_items = [
        {"@type": "ListItem", "position": 1, "name": home.title, "item": home.full_url},
        {"@type": "ListItem", "position": 2, "name": test_page.title, "item": test_page.full_url},
        {"@type": "ListItem", "position": 3, "name": child_page.title},
    ]
    assert breadcrumb_list["itemListElement"] == expected_breadcrumb_items


def test_json_ld_data_uses_the_page_webpage_type(minimal_site, rf):
    article_index = ArticleIndexPageFactory(parent=minimal_site.root_page, other_articles_heading="<p>More articles</p>")

    json_ld_data = article_index.get_json_ld_data(rf.get(article_index.get_full_url()))

    assert "CollectionPage" in get_json_ld_types(json_ld_data)


def test_site_homepage_json_ld_data_describes_the_organization_and_app(site_homepage, rf):
    json_ld_data = site_homepage.get_json_ld_data(rf.get(site_homepage.get_full_url()))

    assert sorted(get_json_ld_types(json_ld_data)) == ["Brand", "Organization", "SoftwareApplication", "WebPage", "WebSite"]

    webpage = get_json_ld_node(json_ld_data, "WebPage")
    assert webpage["about"] == {"@id": SOFTWARE_APPLICATION_ID}
    assert "breadcrumb" not in webpage

    software_application = get_json_ld_node(json_ld_data, "SoftwareApplication")
    assert software_application["softwareVersion"] == firefox_desktop.latest_version()


def test_homepage_copy_json_ld_data_has_only_the_shared_nodes(index_page, rf):
    """A copy of the homepage elsewhere in the tree, such as a landing page, doesn't describe
    the organization and app."""
    homepage_copy = get_home_test_page()
    assert not homepage_copy.is_site_homepage

    json_ld_data = homepage_copy.get_json_ld_data(rf.get(homepage_copy.get_full_url()))

    assert get_json_ld_types(json_ld_data) == ["WebSite", "WebPage", "BreadcrumbList"]


def test_article_detail_page_json_ld_data_adds_an_article_by_the_organization(minimal_site, rf):
    article_index = ArticleIndexPageFactory(parent=minimal_site.root_page, other_articles_heading="<p>More articles</p>")
    article = ArticleDetailPageFactory(parent=article_index, title="Firefox VPN", slug="vpn")
    article.save_revision().publish()
    article.refresh_from_db()

    json_ld_data = article.get_json_ld_data(rf.get(article.get_full_url()))

    webpage = get_json_ld_node(json_ld_data, "WebPage")
    article_node = get_json_ld_node(json_ld_data, "Article")
    assert article_node["headline"] == "Firefox VPN"
    assert article_node["author"] == {"@id": ORGANIZATION_ID}
    assert article_node["publisher"] == {"@id": ORGANIZATION_ID}
    assert article_node["datePublished"] == article.first_published_at.isoformat()
    assert article_node["dateModified"] == article.last_published_at.isoformat()
    assert article_node["image"] == webpage["primaryImageOfPage"]
    assert article_node["mainEntityOfPage"] == {"@id": webpage["@id"]}


@pytest.fixture
def download_page(minimal_site):
    download_index = DownloadIndexPageFactory(parent=minimal_site.root_page)
    return DownloadPageFactory(parent=download_index)


@pytest.fixture
def whats_new_page(minimal_site):
    whats_new_index = WhatsNewIndexPageFactory(parent=minimal_site.root_page)
    return WhatsNewPage2026Factory(parent=whats_new_index, slug="149", version="149")


@pytest.mark.parametrize("page_fixture", ["download_page", "whats_new_page"])
def test_app_pages_json_ld_data_are_about_the_app(page_fixture, request, rf):
    page = request.getfixturevalue(page_fixture)

    json_ld_data = page.get_json_ld_data(rf.get(page.get_full_url()))

    webpage = get_json_ld_node(json_ld_data, "WebPage")
    assert webpage["about"] == {"@id": SOFTWARE_APPLICATION_ID}


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def get_json_ld_scripts(response):
    soup = BeautifulSoup(response.content, "html.parser")
    return [json.loads(script.string) for script in soup.select("script[type='application/ld+json']")]


def test_flare_page_renders_its_json_ld_data(site_homepage, rf):
    request = rf.get(site_homepage.get_full_url())

    response = site_homepage.serve(request)

    assert get_json_ld_scripts(response) == [site_homepage.get_json_ld_data(request)]


def test_protocol_page_renders_its_json_ld_data(tiny_localized_site, rf):
    home = Page.objects.get(locale__language_code="en-US", slug="home")
    test_page = home.get_children().get(slug="test-page").specific
    request = rf.get(test_page.get_full_url())

    response = test_page.serve(request)

    assert get_json_ld_scripts(response) == [test_page.get_json_ld_data(request)]


# ---------------------------------------------------------------------------
# BreadcrumbList — get_breadcrumb_ancestors() helper on AbstractSpringfieldCMSPage
# ---------------------------------------------------------------------------


def test_get_breadcrumb_ancestors_starts_at_site_root(tiny_localized_site):
    """The ancestor list must start at Site.root_page, never above it.

    Regression guard for the "Welcome to your new Wagtail site!" leak: in
    production the Wagtail tree root and per-locale roots sit above
    Site.root_page, and their titles must not appear in the BreadcrumbList.
    """
    home = Page.objects.get(locale__language_code="en-US", slug="home")
    test_page = home.get_children().get(slug="test-page")
    child_page = test_page.get_children().get(slug="child-page")

    ancestors = list(child_page.specific.get_breadcrumb_ancestors())

    assert ancestors == [home, test_page]


def test_get_breadcrumb_ancestors_excludes_wagtail_system_root(tiny_localized_site):
    """The depth-1 Wagtail system root must never appear in the breadcrumb."""
    home = Page.objects.get(locale__language_code="en-US", slug="home")
    test_page = home.get_children().get(slug="test-page")

    wagtail_root = Page.objects.get(depth=1)

    for page in test_page.specific.get_breadcrumb_ancestors():
        assert page != wagtail_root
        assert page.depth > 1


def test_get_breadcrumb_ancestors_all_items_have_full_url(tiny_localized_site):
    """Every ancestor returned must be routable (full_url is not None).

    This is the invariant that a valid Google BreadcrumbList requires: every
    non-final `item` must be a resolvable URL.
    """
    home = Page.objects.get(locale__language_code="en-US", slug="home")
    child_page = home.get_children().get(slug="test-page").get_children().get(slug="child-page")

    for page in child_page.specific.get_breadcrumb_ancestors():
        assert page.full_url is not None, f"Ancestor {page!r} has full_url=None — would emit invalid BreadcrumbList"


def test_get_breadcrumb_ancestors_only_returns_live_pages(tiny_localized_site):
    """Unpublished ancestors must be excluded."""
    home = Page.objects.get(locale__language_code="en-US", slug="home")
    test_page = home.get_children().get(slug="test-page")
    child_page = test_page.get_children().get(slug="child-page")

    test_page.unpublish()

    ancestors = list(child_page.specific.get_breadcrumb_ancestors())
    assert test_page not in ancestors


def test_get_breadcrumb_ancestors_excludes_ancestor_above_site_root_page(prod_shape_site):
    """Regression guard for the production bug this method was written to fix.

    Uses a fixture that mirrors production's 3-level tree, where a non-routable
    page ('Welcome to your new Wagtail site!') sits at depth 2 above
    Site.root_page at depth 3. A regression to depth-based filtering
    (`filter(depth__gt=1)`) would leak that page's title into the breadcrumb;
    this test would catch it. The other tests in this file use `tiny_localized_site`
    where Site.root_page is at depth 2, so they cannot reproduce this scenario.
    """
    article = prod_shape_site["article"]
    default_seed = prod_shape_site["default_seed"]
    homepage = prod_shape_site["homepage"]
    features = prod_shape_site["features"]

    ancestors = list(article.specific.get_breadcrumb_ancestors())

    ancestor_pks = [a.pk for a in ancestors]
    assert default_seed.pk not in ancestor_pks
    assert all(a.title != "Welcome to your new Wagtail site!" for a in ancestors)
    assert ancestor_pks == [homepage.pk, features.pk]


def test_get_breadcrumb_ancestors_excludes_view_restricted_ancestors(prod_shape_site):
    """Access-restricted ancestors must not leak into public JSON-LD.

    A password-protected or group-restricted ancestor would otherwise expose
    its title and URL to Google when a public descendant is crawled.
    """
    features = prod_shape_site["features"]
    article = prod_shape_site["article"]

    PageViewRestriction.objects.create(
        page=features,
        restriction_type=PageViewRestriction.PASSWORD,
        password="secret",
    )

    ancestors = list(article.specific.get_breadcrumb_ancestors())
    assert features.pk not in [a.pk for a in ancestors]


def test_get_breadcrumb_ancestors_query_count(prod_shape_site, django_assert_max_num_queries):
    """Tripwire for the docstring's `Don't refactor to full_url is not None` warning.

    In steady state, the helper should fire exactly 2 queries: one for `.public()`'s
    PageViewRestriction lookup and one for the ancestor QuerySet. Site.get_site_root_paths
    is cached — in production requests it's always warm; here we pre-call it to isolate
    the steady-state cost from the one-time cache warmup.

    If a future refactor swaps the url_path prefix filter for per-ancestor Python
    attribute access (`[a for a in ... if a.full_url]`), this ceiling will trip.
    """
    from wagtail.models import Site

    Site.get_site_root_paths()  # warm the cache the way production requests do

    article = prod_shape_site["article"]
    with django_assert_max_num_queries(2):
        list(article.specific.get_breadcrumb_ancestors())
