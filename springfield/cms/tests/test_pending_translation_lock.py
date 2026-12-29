# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from django.contrib.auth.models import Group
from django.urls import reverse

import pytest
from wagtail.models import Page
from wagtail.test.utils.form_data import inline_formset, nested_form_data, rich_text
from wagtail_localize_smartling.api.types import JobStatus

from springfield.cms.tests.factories import WagtailUserFactory
from springfield.cms.tests.test_translation_management.conftest import (
    TranslatedPage,
    create_smartling_job,
    create_translated_page,
    get_current_content_hash,
)

pytestmark = pytest.mark.django_db


@pytest.fixture()
def editor_user():
    user = WagtailUserFactory(username="editor")
    user.groups.add(Group.objects.get(name="Editors"))
    return user


@pytest.fixture()
def superuser():
    return WagtailUserFactory(username="superuser", is_superuser=True)


@pytest.fixture()
def translated_page() -> TranslatedPage:
    return create_translated_page(Page.objects.get(depth=1), "translated-page", ["fr"])


@pytest.fixture()
def page_at_smartling(translated_page) -> Page:
    create_smartling_job(translated_page.translations["fr"], JobStatus.IN_PROGRESS, get_current_content_hash(translated_page.source))
    return translated_page.page


def test_page_at_smartling_is_locked_for_an_editor_and_not_for_a_superuser(page_at_smartling, editor_user, superuser):
    lock = page_at_smartling.get_lock()

    assert lock.for_user(editor_user) is True
    assert lock.for_user(superuser) is False
    assert lock.get_description(editor_user) == "This page is being translated in Smartling into French."


@pytest.mark.parametrize(
    "user_fixture_name, expected_status_code, expected_draft_title",
    [
        ("editor_user", 200, "Page translated-page"),
        ("superuser", 302, "Changed title"),
    ],
)
def test_only_a_superuser_can_save_a_page_at_smartling(
    client, settings, request, page_at_smartling, user_fixture_name, expected_status_code, expected_draft_title
):
    # The default SSO backend redirects a force-logged-in user to the identity provider.
    settings.AUTHENTICATION_BACKENDS = ["django.contrib.auth.backends.ModelBackend"]
    settings.USE_SSO_AUTH = False
    client.force_login(request.getfixturevalue(user_fixture_name), backend="django.contrib.auth.backends.ModelBackend")
    form_data = nested_form_data(
        {
            "title": "Changed title",
            "slug": page_at_smartling.slug,
            "content": rich_text("<p>Changed content</p>"),
            "comments": inline_formset([]),
        }
    )

    response = client.post(reverse("wagtailadmin_pages:edit", args=[page_at_smartling.pk]), form_data)

    assert response.status_code == expected_status_code
    page_at_smartling.refresh_from_db()
    assert page_at_smartling.get_latest_revision_as_object().title == expected_draft_title


def test_page_with_no_pending_job_is_not_locked(translated_page):
    assert translated_page.page.get_lock() is None
