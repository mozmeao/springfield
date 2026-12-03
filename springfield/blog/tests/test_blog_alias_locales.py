# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""The blog's routes under alias locales, which serve their fallback locale's blog
(FALLBACK_LOCALES, e.g. en-GB serves en-US). Most of these routes are not pages in the
tree, so they resolve only when the fallback routes the request as Wagtail does."""

import pytest
from bs4 import BeautifulSoup
from wagtail.models import Locale, PageViewRestriction, Site

from springfield.blog.models import BlogArticlePage
from springfield.blog.models.pages import BlogIndexPage, HeroStyle
from springfield.blog.models.snippets import BlogTopic
from springfield.cms.tests.factories import LocaleFactory

pytestmark = [pytest.mark.django_db]


@pytest.fixture(autouse=True)
def fallback_locales(settings):
    settings.FALLBACK_LOCALES = {"en-GB": "en-US", "en-CA": "en-US", "pt-PT": "pt-BR"}


def create_blog(fallback_code):
    """A blog index in the fallback locale with one topic and one article in it."""
    site = Site.objects.get(is_default_site=True)
    if fallback_code == "en-US":
        locale_root = site.root_page
    else:
        locale_root = site.root_page.copy_for_translation(LocaleFactory(language_code=fallback_code), copy_parents=True)
        locale_root.save_revision().publish()
    index = BlogIndexPage(title="Blog", slug="test-unit-blog", locale=locale_root.locale)
    locale_root.add_child(instance=index)
    topic = BlogTopic.objects.create(name="Privacy", slug="test-unit-privacy", locale=index.locale)
    article = BlogArticlePage(title="An article", slug="test-unit-article", locale=index.locale, topic=topic, hero_style=HeroStyle.TEXT_ONLY)
    index.add_child(instance=article)
    return index


@pytest.fixture(params=[("en-GB", "en-US"), ("en-CA", "en-US"), ("pt-PT", "pt-BR")], ids=lambda pair: pair[0])
def alias_blog_url(request, db):
    """The alias-locale URL of a blog that exists only in the alias's fallback locale."""
    alias_code, fallback_code = request.param
    index = create_blog(fallback_code)
    assert not Locale.objects.filter(language_code=alias_code).exists()
    return index.url.replace(f"/{fallback_code}/", f"/{alias_code}/", 1)


@pytest.mark.parametrize(
    "route",
    ["", "feed/", "all/", "topics/", "topics/test-unit-privacy/", "topics/test-unit-privacy/feed/", "test-unit-article/"],
)
def test_alias_locale_serves_blog_route(client, alias_blog_url, route):
    response = client.get(alias_blog_url + route)

    assert response.status_code == 200


def test_alias_locale_feed_links_resolve(client, alias_blog_url):
    """The RSS autodiscovery links on the alias-locale blog point at feeds that exist."""
    response = client.get(alias_blog_url + "topics/test-unit-privacy/")
    feed_links = BeautifulSoup(response.content, "html.parser").find_all("link", rel="alternate", type="application/rss+xml")

    assert len(feed_links) == 2
    for link in feed_links:
        feed_response = client.get(link["href"])
        assert feed_response.status_code == 200
        assert feed_response["Content-Type"].startswith("application/rss+xml")


def test_alias_locale_404s_for_an_unknown_blog_path(client, alias_blog_url):
    assert client.get(alias_blog_url + "topics/no-such-topic/").status_code == 404


def test_alias_locale_redirects_a_view_restricted_route_to_the_fallback_locale(client, alias_blog_url):
    """A view-restricted blog is not served under the alias locale; the visitor goes to the
    same route in the fallback locale, where Wagtail enforces the restriction."""
    index = BlogIndexPage.objects.get()
    PageViewRestriction.objects.create(page=index, restriction_type=PageViewRestriction.LOGIN)
    fallback_feed_url = f"{index.url}feed/"

    response = client.get(alias_blog_url + "feed/")

    assert response.status_code == 302
    assert response["Location"] == fallback_feed_url
