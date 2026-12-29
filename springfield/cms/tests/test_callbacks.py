# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from unittest import mock

from django.test import override_settings

import pytest
import wagtail_factories
from wagtail.models import Page
from wagtail_localize_smartling.exceptions import IncapableVisualContextCallback
from wagtaildraftsharing.models import WagtaildraftsharingLink

from springfield.cms.tests.factories import SimpleRichTextPageFactory, WagtailUserFactory, create_unsynced_smartling_job_with_page_files
from springfield.cms.wagtail_localize_smartling.callbacks import _get_html_for_sharing_link, visual_context


def build_visual_context_arguments_mocks(source_object, user=None):
    """Build the job and translation source that visual_context is called with."""
    mock_job = mock.Mock()
    mock_job.user = user
    mock_source = mock.Mock()
    mock_source.get_source_instance.return_value = source_object
    return mock_job, mock_source


@pytest.mark.django_db
@override_settings(WAGTAILADMIN_BASE_URL="https://cms.example.com")
def test_visual_context__for_page(client):
    top_level_page = SimpleRichTextPageFactory()

    page = SimpleRichTextPageFactory(parent=top_level_page, slug="visual-context-text-page")
    page.save_revision()

    wagtail_factories.SiteFactory(
        root_page=top_level_page,
        is_default_site=True,
        hostname=client._base_environ()["SERVER_NAME"],
    )

    user = WagtailUserFactory()

    mock_job, mock_source = build_visual_context_arguments_mocks(page, user)

    url, html = visual_context(mock_job, mock_source)

    # light checks because we're not testing wagtaildraftsharing itself
    assert "<body" in html
    assert "Test SimpleRichTextPage" in html
    assert '<base href="https://www.firefox.com/">' in html

    sharing_link_key = WagtaildraftsharingLink.objects.get().key
    assert url == f"https://cms.example.com/_internal_draft_preview/{sharing_link_key}/"


@pytest.mark.django_db
@override_settings(WAGTAILADMIN_BASE_URL="https://cms.example.com")
def test_visual_context__renders_each_page_of_an_order(client):
    """An order of several pages is one Smartling job with a file per page."""
    top_level_page = SimpleRichTextPageFactory()

    first_page = SimpleRichTextPageFactory(parent=top_level_page, title="First page of the order", slug="first-page")
    first_page.save_revision()
    second_page = SimpleRichTextPageFactory(parent=top_level_page, title="Second page of the order", slug="second-page")
    second_page.save_revision()

    wagtail_factories.SiteFactory(
        root_page=top_level_page,
        is_default_site=True,
        hostname=client._base_environ()["SERVER_NAME"],
    )

    job = create_unsynced_smartling_job_with_page_files([first_page, second_page])

    # The sync walks the job's files and asks for the context of each one.
    first_url, first_html = visual_context(job, job.files.all()[0].translation_source)
    second_url, second_html = visual_context(job, job.files.all()[1].translation_source)

    assert "First page of the order" in first_html
    assert "Second page of the order" not in first_html
    assert "First page of the order" not in second_html
    assert "Second page of the order" in second_html
    assert first_url != second_url


@pytest.mark.django_db
@override_settings(WAGTAILADMIN_BASE_URL="https://cms.example.com")
@mock.patch("springfield.cms.wagtail_localize_smartling.callbacks._get_html_for_sharing_link")
def test_visual_context__cms_hostname_stripped_and_base_tag_injected(mock_get_html, client):
    top_level_page = SimpleRichTextPageFactory()
    page = SimpleRichTextPageFactory(parent=top_level_page, slug="visual-context-text-page")
    page.save_revision()

    site = wagtail_factories.SiteFactory(
        root_page=top_level_page,
        is_default_site=True,
        hostname="cms-internal.example.com",
        port=8080,
    )
    cms_root_url = site.root_url  # e.g. "http://cms-internal.example.com:8080"

    mock_get_html.return_value = f'<html><head></head><body><img src="{cms_root_url}/media/image.jpg"></body></html>'

    user = WagtailUserFactory()
    mock_job, mock_source = build_visual_context_arguments_mocks(page, user)

    _, html = visual_context(mock_job, mock_source)

    assert cms_root_url not in html
    assert "https://cms.example.com" not in html
    assert '<base href="https://www.firefox.com/">' in html
    assert '<img src="/media/image.jpg">' in html


@pytest.mark.django_db
@override_settings(WAGTAILADMIN_BASE_URL="https://cms.example.com")
@mock.patch("springfield.cms.wagtail_localize_smartling.callbacks._get_html_for_sharing_link")
def test_visual_context__strips_the_page_site_root_url_rather_than_the_default_site(mock_get_html):
    # Each site root needs its own URL path, so they hang off the page tree root rather than
    # being tree roots themselves
    tree_root = Page.get_first_root_node()
    default_site_root_page = SimpleRichTextPageFactory(parent=tree_root, slug="default-site-root")
    default_site = wagtail_factories.SiteFactory(
        root_page=default_site_root_page,
        is_default_site=True,
        hostname="cms-default.example.com",
    )
    page_site_root_page = SimpleRichTextPageFactory(parent=tree_root, slug="other-site-root")
    page_site = wagtail_factories.SiteFactory(
        root_page=page_site_root_page,
        is_default_site=False,
        hostname="cms-other.example.com",
        port=8080,
    )
    page = SimpleRichTextPageFactory(parent=page_site_root_page, slug="visual-context-other-site-page")
    page.save_revision()

    mock_get_html.return_value = (
        "<html><head></head><body>"
        f'<img src="{page_site.root_url}/media/image.jpg">'
        f'<a href="{default_site.root_url}/elsewhere/">Elsewhere</a>'
        "</body></html>"
    )

    mock_job, mock_source = build_visual_context_arguments_mocks(page, WagtailUserFactory())

    _, html = visual_context(mock_job, mock_source)

    assert '<img src="/media/image.jpg">' in html
    assert f'<a href="{default_site.root_url}/elsewhere/">' in html
    assert '<base href="https://www.firefox.com/">' in html


def test_visual_context__for_inviable_object(client):
    inviable_obj = mock.Mock()

    assert not isinstance(inviable_obj, Page)

    mock_job, mock_source = build_visual_context_arguments_mocks(inviable_obj)

    with pytest.raises(IncapableVisualContextCallback) as exc:
        url, html = visual_context(mock_job, mock_source)

    assert exc.value.args[0] == "Object was not visually previewable (i.e. not a Page)"


@pytest.mark.django_db
@mock.patch("springfield.cms.wagtail_localize_smartling.callbacks.capture_message")
def test_visual_context__for_page__with_no_revision(mock_capture_message, client):
    top_level_page = SimpleRichTextPageFactory()

    page = SimpleRichTextPageFactory(parent=top_level_page, slug="visual-context-text-page")
    page.save_revision()

    wagtail_factories.SiteFactory(
        root_page=top_level_page,
        is_default_site=True,
        hostname=client._base_environ()["SERVER_NAME"],
    )

    user = WagtailUserFactory()

    mock_job, mock_source = build_visual_context_arguments_mocks(page, user)

    page.latest_revision = None
    page.save()
    with pytest.raises(IncapableVisualContextCallback) as ctx:
        visual_context(mock_job, mock_source)

    assert ctx.value.args[0] == (
        "Object was not visually previewable because it didn't have a saved revision. Are you a developer with a local export?"
    )
    mock_capture_message.assert_called_once_with(f"Unable to get a latest_revision for {page} so unable to send visual context.")


@override_settings(WAGTAILADMIN_BASE_URL="https://cms.example.com")
@mock.patch("springfield.cms.wagtail_localize_smartling.callbacks.SharingLinkView.as_view")
@mock.patch("springfield.cms.wagtail_localize_smartling.callbacks.RequestFactory")
def test__get_html_for_sharing_link__uses_cms_hostname_and_path_only(mock_factory_cls, mock_as_view):
    # sharing_link.url is a full URL — we should extract just the path and use
    # the CMS hostname as SERVER_NAME so make_preview_request doesn't fall back
    # to 'localhost' / 'testserver' and return a 400 error page.
    mock_response = mock.Mock()
    mock_response.text = "<html><body>page content</body></html>"
    mock_as_view.return_value = mock.Mock(return_value=mock_response)

    sharing_link = mock.Mock()
    sharing_link.url = "http://localhost/_internal_draft_preview/abc123/"

    result = _get_html_for_sharing_link(sharing_link)

    mock_factory_cls.assert_called_once_with(SERVER_NAME="cms.example.com")
    mock_factory_cls.return_value.get.assert_called_once_with("/_internal_draft_preview/abc123/")
    assert result == "<html><body>page content</body></html>"


# The happy path is implicitly tested in test_visual_context__*, above
@mock.patch("springfield.cms.wagtail_localize_smartling.callbacks.capture_exception")
@mock.patch("springfield.cms.wagtail_localize_smartling.callbacks.SharingLinkView.as_view")
def test__get_html_for_sharing_link__unhappy_path(mock_sharing_link_as_view, mock_capture_exception):
    test_exception = Exception("Boom!")
    mock_sharing_link_as_view.return_value = mock.Mock(side_effect=test_exception)

    sharing_link = mock.Mock()
    sharing_link.url = "https://example.com/1231313211/link"

    with pytest.raises(IncapableVisualContextCallback) as ctx:
        _get_html_for_sharing_link(sharing_link)

    assert ctx.value.args[0] == "Was not able to get a HTML export from the sharing link"

    mock_capture_exception.assert_called_once_with(test_exception)
