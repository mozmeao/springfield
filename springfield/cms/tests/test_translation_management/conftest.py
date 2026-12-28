# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from collections.abc import Callable
from typing import NamedTuple
from urllib.parse import urljoin

from django.contrib.auth.models import Group, Permission
from django.contrib.messages import get_messages
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

import pytest
import responses
from bs4 import BeautifulSoup, Tag
from wagtail.models import GroupPagePermission, Locale, Page
from wagtail_localize.models import String, StringSegment, StringTranslation, Translation, TranslationContext, TranslationSource
from wagtail_localize.strings import StringValue
from wagtail_localize_smartling.api.types import JobStatus
from wagtail_localize_smartling.models import Job, JobFile, Order, OrderItem, Project
from wagtail_localize_smartling.settings import settings as smartling_settings
from wagtail_localize_smartling.utils import compute_content_hash

from springfield.cms.tests.factories import LocaleFactory, SimpleRichTextPageFactory, WagtailUserFactory

SMARTLING_ACCOUNT_UID = "test-account"
SMARTLING_API_URL = {"production": "https://api.smartling.com", "staging": "https://api.stg.smartling.net"}


class TranslatedPage(NamedTuple):
    page: Page
    source: TranslationSource
    translations: dict[str, Translation]


def get_smartling_url(path: str) -> str:
    return urljoin(SMARTLING_API_URL[smartling_settings.ENVIRONMENT], path)


def get_smartling_project_details_url() -> str:
    return get_smartling_url(f"/projects-api/v2/projects/{smartling_settings.PROJECT_ID}")


def get_manage_url(page: Page) -> str:
    return reverse("wagtail_localize_dashboard:manage_translations", args=[page.pk])


def get_or_create_locale(language_code: str) -> Locale:
    return Locale.objects.filter(language_code=language_code).first() or LocaleFactory(language_code=language_code)


def create_translated_page(parent: Page, slug: str, language_codes: list[str]) -> TranslatedPage:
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
    return TranslatedPage(page=page, source=source, translations=translations)


def create_unsynced_revision(page: Page) -> None:
    page.title = f"{page.title} (edited)"
    page.save_revision()


def get_current_content_hash(source: TranslationSource) -> str:
    return compute_content_hash(source.export_po())


def create_untracked_page(page: Page, language_code: str) -> Page:
    """A copy of `page` in another locale made outside wagtail-localize, so it has no Translation."""
    return page.copy_for_translation(get_or_create_locale(language_code), copy_parents=True)


def get_or_create_smartling_project() -> Project:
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


def create_smartling_job(translation: Translation, status: JobStatus, content_hash: str) -> Job:
    synced = status != JobStatus.UNSYNCED
    user = WagtailUserFactory(username="job-owner")
    # Submitted, so the order is not a draft holding the translation back by itself.
    order = Order.objects.create(name="Test order", created_by=user, submitted_at=timezone.now())
    order_item = OrderItem.objects.create(order=order, translation_source=translation.source, added_by=user)
    order_item.translations.add(translation)
    job = Job.objects.create(
        order=order,
        user=user,
        # Job names are unique within a project.
        name=f"Job {order.pk} for {translation.target_locale.language_code}",
        reference_number=order.reference_number,
        status=status,
        project=get_or_create_smartling_project(),
        translation_job_uid="job-uid" if synced else "",
        first_synced_at=timezone.now() if synced else None,
        last_synced_at=timezone.now() if synced else None,
    )
    job.translations.add(translation)
    JobFile.objects.create(job=job, translation_source=translation.source, content_hash=content_hash, file_uri=f"job-{job.pk}.po" if synced else "")
    return job


def create_draft_order(translations: list[Translation]) -> Order:
    """An unsubmitted order holding each translation's page, added the way the submit views add it."""
    user = WagtailUserFactory(username="order-owner")
    order = Order(name="Test order", created_by=user)
    for translation in translations:
        Job.get_or_create_from_source_and_translation_data(translation.source, [translation], user=user, due_date=None, order=order)
    return order


def build_job_creator(
    language_code: str, status: JobStatus, content_hash: str | None = None, on_other_page: bool = False
) -> Callable[[TranslatedPage, TranslatedPage | None], Job]:
    """A parametrize value: a function creating a Smartling job for one translation; `content_hash` defaults to the source's current hash."""

    def create_job(translated_page: TranslatedPage, other_translated_page: TranslatedPage | None = None) -> Job:
        owner = other_translated_page if on_other_page else translated_page
        job_content_hash = get_current_content_hash(owner.source) if content_hash is None else content_hash
        return create_smartling_job(owner.translations[language_code], status, content_hash=job_content_hash)

    return create_job


def create_segment_translations(
    translation: Translation, count: int, tool_name: str = "", user=None, has_error: bool = False, offset: int = 0
) -> list[StringTranslation]:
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


def create_stale_segment_translation(translation: Translation) -> StringTranslation:
    """A string translation for a string and context the translation's source no longer has."""
    string = String.from_value(translation.source.locale, StringValue.from_plaintext("Removed paragraph"))
    context, _ = TranslationContext.objects.get_or_create(object_id=translation.source.object_id, path="content.removed")
    return StringTranslation.objects.create(translation_of=string, context=context, locale=translation.target_locale, data="Supprimé")


def get_messages_contents(response) -> list[str]:
    return [str(message) for message in get_messages(response.wsgi_request)]


def parse_html(response) -> BeautifulSoup:
    return BeautifulSoup(response.content, "html.parser")


def get_translation_row(response, translation: Translation) -> Tag:
    """The manage view's table row for `translation`, found by its checkbox's label id."""
    return parse_html(response).select_one(f"tr:has(#translation_{translation.pk}_title)")


def get_locale_row(response, locale_name: str) -> Tag:
    """The manage view's table row whose Locale cell starts with `locale_name` (untracked rows have no id)."""
    locale_cells = parse_html(response).select("tbody tr > td:nth-of-type(2)")
    [row] = [cell.parent for cell in locale_cells if cell.get_text(strip=True).startswith(locale_name)]
    return row


def get_translated_via_cell(row: Tag) -> Tag:
    """The last cell of a manage view row: the Translated via column."""
    return row.select_one("td:last-of-type")


def create_user(username: str, permissions: list[Permission], page_tree_permissions: tuple[str, ...] = ()):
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


def get_access_admin_permission() -> Permission:
    return Permission.objects.get(content_type__app_label="wagtailadmin", codename="access_admin")


def get_submit_translation_permission() -> Permission:
    return Permission.objects.get(content_type__app_label="wagtail_localize", codename="submit_translation")


def log_in(client, user):
    client.force_login(user, backend="django.contrib.auth.backends.ModelBackend")
    return client


PAGE_EDITING_PERMISSIONS = ("add_page", "change_page", "publish_page")


@pytest.fixture
def page_with_translations(minimal_site) -> TranslatedPage:
    return create_translated_page(minimal_site.root_page, "download-firefox", ["fr", "de", "en-CA", "cy"])


@pytest.fixture
def other_page_with_translations(minimal_site) -> TranslatedPage:
    return create_translated_page(minimal_site.root_page, "switch-to-firefox", ["fr", "de"])


@pytest.fixture
def smartling_api():
    """Mocks the Smartling API calls `Project.get_current()` makes."""
    Project.get_current.cache_clear()
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        mock.post(
            get_smartling_url("/auth-api/v2/authenticate"),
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
            get_smartling_project_details_url(),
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


@pytest.fixture
def login_as(client):
    """Logs `client` in with the ModelBackend; the project's default SSO backend redirects admin requests."""
    with override_settings(AUTHENTICATION_BACKENDS=("django.contrib.auth.backends.ModelBackend",), USE_SSO_AUTH=False):
        yield lambda user: log_in(client, user)


@pytest.fixture
def translator(minimal_site):
    return create_user(
        "translator", [get_access_admin_permission(), get_submit_translation_permission()], page_tree_permissions=PAGE_EDITING_PERMISSIONS
    )


@pytest.fixture
def translator_client(login_as, translator):
    return login_as(translator)


@pytest.fixture
def editor_without_submit_translation_client(minimal_site, login_as):
    return login_as(create_user("editor", [get_access_admin_permission()], page_tree_permissions=PAGE_EDITING_PERMISSIONS))


@pytest.fixture
def submitter_without_page_rights_client(db, login_as):
    return login_as(create_user("submitter", [get_access_admin_permission(), get_submit_translation_permission()]))
