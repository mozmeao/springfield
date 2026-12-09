# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from types import SimpleNamespace
from urllib.parse import urljoin

from django.contrib.auth.models import Group, Permission
from django.contrib.messages import get_messages
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

import pytest
import responses
from bs4 import BeautifulSoup
from wagtail.models import GroupPagePermission, Locale, Page
from wagtail_localize.models import String, StringSegment, StringTranslation, Translation, TranslationContext, TranslationSource
from wagtail_localize.strings import StringValue
from wagtail_localize_smartling.api.types import JobStatus
from wagtail_localize_smartling.models import Job, Project
from wagtail_localize_smartling.settings import settings as smartling_settings
from wagtail_localize_smartling.utils import compute_content_hash

from springfield.cms.tests.factories import LocaleFactory, SimpleRichTextPageFactory, WagtailUserFactory

SMARTLING_ACCOUNT_UID = "test-account"
SMARTLING_API_URL = {"production": "https://api.smartling.com", "staging": "https://api.stg.smartling.net"}


def smartling_url(path):
    return urljoin(SMARTLING_API_URL[smartling_settings.ENVIRONMENT], path)


def smartling_project_details_url():
    return smartling_url(f"/projects-api/v2/projects/{smartling_settings.PROJECT_ID}")


def get_or_create_locale(language_code):
    return Locale.objects.filter(language_code=language_code).first() or LocaleFactory(language_code=language_code)


def build_translated_page(parent, slug, language_codes):
    """An en-US page with syncing translations (draft targets) into each of `language_codes`."""
    page = SimpleRichTextPageFactory(
        title=f"Page {slug}",
        slug=slug,
        parent=parent,
        content="<p>First paragraph</p><p>Second paragraph</p>",
    )
    source, _ = TranslationSource.get_or_create_from_instance(page)
    # The source is "behind" when the page has a revision newer than the last sync.
    source.last_updated_at = timezone.now()
    source.save(update_fields=["last_updated_at"])
    translations = {}
    for code in language_codes:
        translation = Translation.objects.create(source=source, target_locale=get_or_create_locale(code), enabled=True)
        translation.save_target(publish=False)
        translations[code] = translation
    return SimpleNamespace(page=page, source=source, translations=translations)


def make_source_behind(page):
    page.title = f"{page.title} (edited)"
    page.save_revision()


def current_hash(source):
    return compute_content_hash(source.export_po())


def add_job(language_code, status, content_hash=None, on_other_page=False):
    """A parametrize value that adds a Smartling job for one translation; `content_hash` defaults to the source's current hash."""

    def _add_job(translated, smartling_job, other_translated=None):
        owner = other_translated if on_other_page else translated
        translation = owner.translations[language_code]
        smartling_job(translation, status, content_hash=current_hash(owner.source) if content_hash is None else content_hash)
        return translation

    return _add_job


def add_untracked_page(page, language_code):
    """A copy of `page` in another locale made outside wagtail-localize, so it has no Translation."""
    return page.copy_for_translation(get_or_create_locale(language_code), copy_parents=True)


def get_messages_contents(response):
    return [str(message) for message in get_messages(response.wsgi_request)]


def parse(response):
    return BeautifulSoup(response.content, "html.parser")


def table_row(response, translation):
    """The manage view's table row for `translation`, found by its checkbox's label id."""
    return parse(response).select_one(f"tr:has(#translation_{translation.pk}_title)")


def locale_row(response, locale_name):
    """The manage view's table row whose Locale cell starts with `locale_name` (untracked rows have no id)."""
    locale_cells = parse(response).select("tbody tr > td:nth-of-type(2)")
    [row] = [cell.parent for cell in locale_cells if cell.get_text(strip=True).startswith(locale_name)]
    return row


def translated_via_cell(row):
    """The last cell of a manage view row: the Translated via column."""
    return row.select_one("td:last-of-type")


@pytest.fixture
def page_with_translations(minimal_site):
    return build_translated_page(minimal_site.root_page, "download-firefox", ["fr", "de", "en-CA", "cy"])


@pytest.fixture
def other_page_with_translations(minimal_site):
    return build_translated_page(minimal_site.root_page, "switch-to-firefox", ["fr", "de"])


@pytest.fixture
def manage_url():
    def _manage_url(page):
        return reverse("wagtail_localize_dashboard:manage_translations", args=[page.pk])

    return _manage_url


@pytest.fixture
def smartling_project(db):
    project, _ = Project.objects.get_or_create(
        environment=smartling_settings.ENVIRONMENT,
        account_uid=SMARTLING_ACCOUNT_UID,
        project_id=smartling_settings.PROJECT_ID,
        defaults={
            "archived": False,
            "name": "Test project",
            "type_code": "APPLICATION_RESOURCES",
            "source_locale_description": "English (United States)",
            "source_locale_id": "en-US",
        },
    )
    return project


@pytest.fixture
def smartling_job(smartling_project):
    def _smartling_job(translation, status, content_hash=""):
        synced = status != JobStatus.UNSYNCED
        job = Job.objects.create(
            user=WagtailUserFactory(username="job-owner"),
            translation_source=translation.source,
            content_hash=content_hash,
            name=f"Job for {translation.target_locale.language_code}",
            reference_number="ref",
            status=status,
            project=smartling_project,
            translation_job_uid="job-uid" if synced else "",
            first_synced_at=timezone.now() if synced else None,
            last_synced_at=timezone.now() if synced else None,
        )
        job.translations.add(translation)
        return job

    return _smartling_job


@pytest.fixture
def translate_segments():
    def _translate_segments(translation, count, tool_name="", user=None, has_error=False, offset=0):
        segments = StringSegment.objects.filter(source=translation.source).order_by("order")[offset : offset + count]
        assert len(segments) == count, "Not enough segments on the source page"
        return [
            StringTranslation.objects.create(
                translation_of_id=segment.string_id,
                context_id=segment.context_id,
                locale=translation.target_locale,
                data=f"Translated {segment.order}",
                tool_name=tool_name,
                last_translated_by=user,
                has_error=has_error,
            )
            for segment in segments
        ]

    return _translate_segments


@pytest.fixture
def translate_stale_segment():
    """A string translation for a string and context the translation's source no longer has."""

    def _translate_stale_segment(translation):
        string = String.from_value(translation.source.locale, StringValue.from_plaintext("Removed paragraph"))
        context, _ = TranslationContext.objects.get_or_create(object_id=translation.source.object_id, path="content.removed")
        return StringTranslation.objects.create(translation_of=string, context=context, locale=translation.target_locale, data="Supprimé")

    return _translate_stale_segment


@pytest.fixture
def smartling_api():
    """Mocks the Smartling API calls `Project.get_current()` makes."""
    Project.get_current.cache_clear()
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        mock.post(
            smartling_url("/auth-api/v2/authenticate"),
            json={
                "response": {
                    "code": "SUCCESS",
                    "data": {
                        "accessToken": "access",
                        "refreshToken": "refresh",
                        "expiresIn": 480,
                        "refreshExpiresIn": 3660,
                        "tokenType": "Bearer",
                    },
                }
            },
        )
        mock.get(
            smartling_project_details_url(),
            json={
                "response": {
                    "code": "SUCCESS",
                    "data": {
                        "accountUid": SMARTLING_ACCOUNT_UID,
                        "archived": False,
                        "projectId": smartling_settings.PROJECT_ID,
                        "projectName": "Test project",
                        "projectTypeCode": "APPLICATION_RESOURCES",
                        "sourceLocaleDescription": "English (United States)",
                        "sourceLocaleId": "en-US",
                        "targetLocales": [],
                    },
                }
            },
        )
        yield mock
    Project.get_current.cache_clear()


def _login(client, user):
    client.force_login(user, backend="django.contrib.auth.backends.ModelBackend")
    return client


def create_user(username, permissions, page_tree_permissions=()):
    user = WagtailUserFactory(username=username)
    group = Group.objects.create(name=f"{username} group")
    group.permissions.add(*permissions)
    # Every root: page factories without a parent start a tree of their own.
    for root in Page.get_root_nodes():
        for codename in page_tree_permissions:
            GroupPagePermission.objects.create(
                group=group, page=root, permission=Permission.objects.get(content_type__app_label="wagtailcore", codename=codename)
            )
    user.groups.add(group)
    return user


def admin_access():
    return Permission.objects.get(content_type__app_label="wagtailadmin", codename="access_admin")


def submit_translation():
    return Permission.objects.get(content_type__app_label="wagtail_localize", codename="submit_translation")


@pytest.fixture
def login_as(client):
    """Logs `client` in with the ModelBackend; the project's default SSO backend redirects admin requests."""
    with override_settings(AUTHENTICATION_BACKENDS=("django.contrib.auth.backends.ModelBackend",), USE_SSO_AUTH=False):
        yield lambda user: _login(client, user)


@pytest.fixture
def translator(minimal_site):
    return create_user("translator", [admin_access(), submit_translation()], page_tree_permissions=["add_page", "change_page", "publish_page"])


@pytest.fixture
def translator_client(login_as, translator):
    return login_as(translator)


@pytest.fixture
def editor_without_submit_translation_client(minimal_site, login_as):
    return login_as(create_user("editor", [admin_access()], page_tree_permissions=["add_page", "change_page", "publish_page"]))


@pytest.fixture
def submitter_without_page_rights_client(db, login_as):
    return login_as(create_user("submitter", [admin_access(), submit_translation()]))
