# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""The blog's routes under locales that have no blog of their own. An alias locale serves
its fallback locale's blog (FALLBACK_LOCALES, e.g. en-GB serves en-US); any other locale
redirects to the visitor's best Accept-Language match that has one. Most of these routes
are not pages in the tree, so they resolve only when the fallback routes the request as
Wagtail does."""

from xml.etree import ElementTree

import pytest
from bs4 import BeautifulSoup
from wagtail.models import Locale, PageViewRestriction, Site

from springfield.blog.models import BlogArticlePage
from springfield.blog.models.pages import BlogIndexPage, HeroStyle
from springfield.blog.models.snippets import BlogTag, BlogTopic
from springfield.cms.tests.factories import LocaleFactory

pytestmark = [pytest.mark.django_db]


@pytest.fixture(autouse=True)
def fallback_locales(settings):
    settings.FALLBACK_LOCALES = {"en-GB": "en-US", "pt-PT": "pt-BR"}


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


@pytest.fixture(
    params=[
        pytest.param(("en-GB", "en-US"), id="en-GB_to_default_locale_en-US"),
        pytest.param(("pt-PT", "pt-BR"), id="pt-PT_to_translated_locale_pt-BR"),
    ]
)
def alias_blog_url(request, db):
    """The alias-locale URL of a blog that exists only in the alias's fallback locale, e.g.
    /en-GB/test-unit-blog/ for a blog at /en-US/test-unit-blog/. en-US is the site's default
    locale, so its pages sit under the site root; pt-BR's sit under a translation of the root."""
    alias_code, fallback_code = request.param
    index = create_blog(fallback_code)
    assert not Locale.objects.filter(language_code=alias_code).exists()
    return index.url.replace(f"/{fallback_code}/", f"/{alias_code}/", 1)


@pytest.mark.parametrize(
    "route",
    [
        pytest.param("", id="index"),
        pytest.param("feed/", id="feed"),
        pytest.param("all/", id="all_articles"),
        pytest.param("topics/", id="topic_list"),
        pytest.param("topics/test-unit-privacy/", id="topic"),
        pytest.param("topics/test-unit-privacy/feed/", id="topic_feed"),
        pytest.param("test-unit-article/", id="article"),
    ],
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


def test_alias_locale_feed_lists_fallback_tags_when_the_alias_locale_record_exists(client, db):
    """Deployed sites have an en-GB Locale row (migration 0060 creates it), so en-GB pages
    render with en-GB as the active locale. en-GB has no tags or topics of its own, so the
    feed lists the en-US ones."""
    index = create_blog("en-US")
    LocaleFactory(language_code="en-GB")
    article = BlogArticlePage.objects.get()
    article.tags.add(BlogTag.objects.create(name="VPN", slug="test-unit-vpn", locale=index.locale))
    article.save()
    alias_url = index.url.replace("/en-US/", "/en-GB/", 1)

    response = client.get(alias_url + "feed/")

    categories = [element.text for element in ElementTree.fromstring(response.content).iter("category")]
    assert categories == ["Privacy", "VPN"]


def test_alias_locale_feed_leaves_out_a_tag_whose_alias_translation_is_a_draft(client, db):
    """A tag translated into the alias locale but not yet published is hidden, as
    get_localized() hides it, rather than replaced by the fallback locale's live tag."""
    index = create_blog("en-US")
    en_gb_locale = LocaleFactory(language_code="en-GB")
    tag = BlogTag.objects.create(name="VPN", slug="test-unit-vpn", locale=index.locale)
    draft_translation = tag.copy_for_translation(en_gb_locale)
    draft_translation.live = False
    draft_translation.save()
    article = BlogArticlePage.objects.get()
    article.tags.add(tag)
    article.save()
    alias_url = index.url.replace("/en-US/", "/en-GB/", 1)

    response = client.get(alias_url + "feed/")

    categories = [element.text for element in ElementTree.fromstring(response.content).iter("category")]
    assert categories == ["Privacy"]


@pytest.fixture
def italian_site_without_a_blog(db):
    """An Italian homepage but no Italian blog, as on the live site."""
    site = Site.objects.get(is_default_site=True)
    site.root_page.copy_for_translation(LocaleFactory(language_code="it"), copy_parents=True).save_revision().publish()


@pytest.mark.parametrize(
    "route",
    [
        pytest.param("", id="index"),
        pytest.param("feed/", id="feed"),
        pytest.param("all/", id="all_articles"),
        pytest.param("topics/", id="topic_list"),
        pytest.param("topics/test-unit-privacy/", id="topic"),
        pytest.param("topics/test-unit-privacy/feed/", id="topic_feed"),
    ],
)
def test_locale_without_a_blog_redirects_blog_route_to_accepted_locale(client, italian_site_without_a_blog, route):
    index = create_blog("en-US")
    expected_url = f"{index.url}{route}"
    italian_url = index.url.replace("/en-US/", "/it/", 1) + route

    response = client.get(italian_url, HTTP_ACCEPT_LANGUAGE="it")

    assert response.status_code == 302
    assert response["Location"] == expected_url


def test_locale_without_a_blog_redirect_keeps_the_query_string(client, italian_site_without_a_blog):
    index = create_blog("en-US")
    expected_url = f"{index.url}all/?page=2"

    response = client.get(index.url.replace("/en-US/", "/it/", 1) + "all/?page=2", HTTP_ACCEPT_LANGUAGE="it")

    assert response["Location"] == expected_url


def test_locale_without_a_blog_ends_at_a_404_for_an_unknown_blog_route(client, italian_site_without_a_blog):
    """topics/<slug>/ routes for any slug, so the visitor is redirected once, to the
    accepted locale's blog, which 404s there rather than redirecting again."""
    index = create_blog("en-US")

    response = client.get(index.url.replace("/en-US/", "/it/", 1) + "topics/no-such-topic/", HTTP_ACCEPT_LANGUAGE="it", follow=True)

    assert response.status_code == 404
    assert len(response.redirect_chain) == 1


def test_unknown_blog_route_404s_without_redirecting_when_both_locales_have_a_blog(client, db):
    """Italian visitors on the Italian blog get a 404 for a missing topic, not a redirect to
    the English blog and back."""
    create_blog("en-US")
    italian_index = create_blog("it")

    response = client.get(f"{italian_index.url}topics/no-such-topic/", HTTP_ACCEPT_LANGUAGE="it,en-US")

    assert response.status_code == 404
