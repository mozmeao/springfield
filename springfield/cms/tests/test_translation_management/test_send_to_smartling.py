# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from unittest import mock
from urllib.parse import urlencode

from django.http import HttpResponse
from django.urls import reverse

import pytest
import requests
import responses
from wagtail import hooks
from wagtail_localize.models import Translation, TranslationSource
from wagtail_localize_smartling import models
from wagtail_localize_smartling.api.client import SmartlingAPIError
from wagtail_localize_smartling.api.types import JobStatus
from wagtail_localize_smartling.models import Job

from springfield.cms.models import Tag
from springfield.cms.tests.test_translation_management.conftest import (
    build_job_creator,
    create_draft_order,
    create_smartling_job,
    create_unsynced_revision,
    get_current_content_hash,
    get_manage_url,
    get_messages_contents,
    get_smartling_project_details_url,
    parse_html,
)

pytestmark = pytest.mark.django_db

UNSYNCED_WARNING = "last synced"
OLDER_CONTENT_HASH = "older-content-hash"
PENDING_STATUSES = [JobStatus.UNSYNCED, JobStatus.DRAFT, JobStatus.AWAITING_AUTHORIZATION, JobStatus.IN_PROGRESS]
SEND_TO_SMARTLING_URL_ARGS = ["wagtail_localize", "translation", "send_to_smartling"]


@pytest.fixture
def next_url(page_with_translations) -> str:
    return get_manage_url(page_with_translations.page)


@pytest.fixture
def get_send_to_smartling_url(next_url):
    def _get_send_to_smartling_url(translations: list[Translation]) -> str:
        query = urlencode([("next", next_url), *(("id", translation.pk) for translation in translations)])
        return reverse("wagtail_bulk_action", args=SEND_TO_SMARTLING_URL_ARGS) + f"?{query}"

    return _get_send_to_smartling_url


def assert_confirmation_lists(confirmation, *, eligible: set[str], no_access: set[str], ineligible: set[str]) -> None:
    """Asserts the language codes of the translations a confirmation page lists as eligible, without access and ineligible."""
    context = confirmation.context
    eligible_codes = {item["item"].target_locale.language_code for item in context["items"]}
    no_access_codes = {translation.target_locale.language_code for translation in context.get("items_with_no_access", [])}
    ineligible_codes = {translation.target_locale.language_code for translation in context.get("items_ineligible", [])}
    assert eligible_codes == eligible
    assert no_access_codes == no_access
    assert ineligible_codes == ineligible


def stop_syncing(translation: Translation) -> None:
    translation.enabled = False
    translation.save(update_fields=["enabled"])


def get_job_language_codes(job: Job) -> set[str]:
    return {translation.target_locale.language_code for translation in job.translations.all()}


# Confirmation


def test_confirmation_lists_eligible_locales_without_creating_a_job(admin_client, get_send_to_smartling_url, page_with_translations):
    translations = page_with_translations.translations

    response = admin_client.get(get_send_to_smartling_url([translations["fr"], translations["de"]]))

    assert response.status_code == 200
    assert_confirmation_lists(response, eligible={"fr", "de"}, no_access=set(), ineligible=set())
    assert not Job.objects.exists()


@pytest.mark.parametrize("language_code", ["cy", "en-CA"], ids=["welsh", "alias"])
def test_confirmation_sets_aside_welsh_or_alias_translation(admin_client, get_send_to_smartling_url, language_code, page_with_translations):
    translations = page_with_translations.translations

    response = admin_client.get(get_send_to_smartling_url([translations["fr"], translations[language_code]]))

    assert_confirmation_lists(response, eligible={"fr"}, no_access=set(), ineligible={language_code})


def test_confirmation_sets_aside_translation_not_syncing(admin_client, get_send_to_smartling_url, page_with_translations):
    translations = page_with_translations.translations
    stop_syncing(translations["de"])

    response = admin_client.get(get_send_to_smartling_url([translations["fr"], translations["de"]]))

    assert_confirmation_lists(response, eligible={"fr"}, no_access=set(), ineligible={"de"})


@pytest.mark.parametrize("status", PENDING_STATUSES)
def test_confirmation_sets_aside_translation_with_pending_job(admin_client, get_send_to_smartling_url, page_with_translations, status):
    translations = page_with_translations.translations
    create_smartling_job(translations["de"], status, content_hash=get_current_content_hash(page_with_translations.source))

    response = admin_client.get(get_send_to_smartling_url([translations["fr"], translations["de"]]))

    assert_confirmation_lists(response, eligible={"fr"}, no_access=set(), ineligible={"de"})


@pytest.mark.parametrize(
    "create_some_job",
    [
        pytest.param(build_job_creator("fr", JobStatus.IN_PROGRESS, content_hash=OLDER_CONTENT_HASH), id="pending_job_for_older_content"),
        pytest.param(build_job_creator("fr", JobStatus.COMPLETED), id="completed_job"),
        pytest.param(build_job_creator("fr", JobStatus.CLOSED), id="closed_job"),
        pytest.param(build_job_creator("fr", JobStatus.CANCELLED), id="cancelled_job"),
        pytest.param(build_job_creator("fr", JobStatus.DELETED), id="deleted_job"),
        pytest.param(build_job_creator("de", JobStatus.IN_PROGRESS), id="pending_job_for_other_locale"),
        pytest.param(build_job_creator("fr", JobStatus.IN_PROGRESS, on_other_page=True), id="pending_job_for_other_page"),
    ],
)
def test_confirmation_lists_translation_as_eligible_without_pending_job_for_its_current_content(
    admin_client, create_some_job, get_send_to_smartling_url, other_page_with_translations, page_with_translations
):
    create_some_job(page_with_translations, other_page_with_translations)

    response = admin_client.get(get_send_to_smartling_url([page_with_translations.translations["fr"]]))

    assert_confirmation_lists(response, eligible={"fr"}, no_access=set(), ineligible=set())


def test_confirmation_sets_aside_translation_carried_by_a_submitted_orders_job(
    admin_client, get_send_to_smartling_url, other_page_with_translations, page_with_translations, smartling_api
):
    translations = page_with_translations.translations
    order = create_draft_order([translations["fr"], other_page_with_translations.translations["fr"]])
    order.submit(user=order.created_by)

    response = admin_client.get(get_send_to_smartling_url([translations["fr"], translations["de"]]))

    assert_confirmation_lists(response, eligible={"de"}, no_access=set(), ineligible={"fr"})


def test_confirmation_sets_aside_translation_waiting_in_a_draft_order(admin_client, get_send_to_smartling_url, page_with_translations, smartling_api):
    translations = page_with_translations.translations
    create_draft_order([translations["fr"]])

    response = admin_client.get(get_send_to_smartling_url([translations["fr"], translations["de"]]))

    assert_confirmation_lists(response, eligible={"de"}, no_access=set(), ineligible={"fr"})


def test_confirmation_lists_translation_as_eligible_when_its_pending_job_belongs_to_another_smartling_project(
    admin_client, get_send_to_smartling_url, page_with_translations, smartling_api
):
    fr = page_with_translations.translations["fr"]
    job = create_smartling_job(fr, JobStatus.IN_PROGRESS, content_hash=get_current_content_hash(page_with_translations.source))
    models.Project.objects.filter(pk=job.project_id).update(project_id="another-project")

    response = admin_client.get(get_send_to_smartling_url([fr]))

    assert_confirmation_lists(response, eligible={"fr"}, no_access=set(), ineligible=set())


def test_confirmation_lists_translation_as_eligible_when_its_blocked_job_never_reached_smartling(
    admin_client, get_send_to_smartling_url, page_with_translations, smartling_api
):
    fr = page_with_translations.translations["fr"]
    job = create_smartling_job(fr, JobStatus.UNSYNCED, content_hash=get_current_content_hash(page_with_translations.source))
    Job.objects.filter(pk=job.pk).update(sync_blocked=True)

    response = admin_client.get(get_send_to_smartling_url([fr]))

    assert_confirmation_lists(response, eligible={"fr"}, no_access=set(), ineligible=set())


def test_confirmation_judges_each_page_of_a_blocked_job_by_that_pages_file(
    admin_client, get_send_to_smartling_url, other_page_with_translations, page_with_translations, smartling_api
):
    uploaded_fr = page_with_translations.translations["fr"]
    never_uploaded_fr = other_page_with_translations.translations["fr"]
    job = create_smartling_job(uploaded_fr, JobStatus.DRAFT, content_hash=get_current_content_hash(page_with_translations.source))
    job.translations.add(never_uploaded_fr)
    job.files.create(
        translation_source=other_page_with_translations.source,
        content_hash=get_current_content_hash(other_page_with_translations.source),
    )
    # Smartling took the first page's file, then the push blocked before the second page's.
    Job.objects.filter(pk=job.pk).update(sync_blocked=True)

    uploaded_response = admin_client.get(get_send_to_smartling_url([uploaded_fr]))
    never_uploaded_response = admin_client.get(get_send_to_smartling_url([never_uploaded_fr]))

    assert_confirmation_lists(uploaded_response, eligible=set(), no_access=set(), ineligible={"fr"})
    assert_confirmation_lists(never_uploaded_response, eligible={"fr"}, no_access=set(), ineligible=set())


def test_send_without_eligible_translations_offers_only_go_back_and_creates_no_job(
    admin_client, get_send_to_smartling_url, page_with_translations, smartling_api
):
    translations = page_with_translations.translations
    url = get_send_to_smartling_url([translations["cy"], translations["en-CA"]])

    confirmation = admin_client.get(url)
    admin_client.post(url)

    assert_confirmation_lists(confirmation, eligible=set(), no_access=set(), ineligible={"cy", "en-CA"})
    page = parse_html(confirmation)
    assert page.select_one(f'form[action="{confirmation.context["submit_url"]}"]') is None
    link_texts = [link.get_text(strip=True) for link in page.select("a")]
    assert "Go back" in link_texts
    assert not Job.objects.exists()


def test_confirmation_warns_when_source_has_unsynced_changes(admin_client, get_send_to_smartling_url, page_with_translations):
    create_unsynced_revision(page_with_translations.page)

    response = admin_client.get(get_send_to_smartling_url([page_with_translations.translations["fr"]]))

    assert UNSYNCED_WARNING in parse_html(response).get_text().lower()


def test_confirmation_warns_when_one_of_two_sources_has_unsynced_changes(
    admin_client, get_send_to_smartling_url, other_page_with_translations, page_with_translations
):
    create_unsynced_revision(other_page_with_translations.page)
    selected = [page_with_translations.translations["fr"], other_page_with_translations.translations["fr"]]

    response = admin_client.get(get_send_to_smartling_url(selected))

    assert UNSYNCED_WARNING in parse_html(response).get_text().lower()


def test_confirmation_has_no_unsynced_warning_when_source_is_synced(admin_client, get_send_to_smartling_url, page_with_translations):
    response = admin_client.get(get_send_to_smartling_url([page_with_translations.translations["fr"]]))

    assert response.status_code == 200
    assert UNSYNCED_WARNING not in parse_html(response).get_text().lower()


def test_confirmation_has_no_unsynced_warning_when_source_has_no_syncing_translations(
    admin_client, get_send_to_smartling_url, page_with_translations
):
    create_unsynced_revision(page_with_translations.page)
    for translation in page_with_translations.translations.values():
        stop_syncing(translation)

    response = admin_client.get(get_send_to_smartling_url([page_with_translations.translations["fr"]]))

    assert response.status_code == 200
    assert UNSYNCED_WARNING not in parse_html(response).get_text().lower()


# Permission


def test_user_without_submit_translation_cannot_send(
    editor_without_submit_translation_client, get_send_to_smartling_url, page_with_translations, smartling_api
):
    translations = page_with_translations.translations
    url = get_send_to_smartling_url([translations["fr"], translations["cy"]])

    confirmation = editor_without_submit_translation_client.get(url)
    editor_without_submit_translation_client.post(url)

    assert_confirmation_lists(confirmation, eligible=set(), no_access={"fr"}, ineligible={"cy"})
    assert not Job.objects.exists()


def test_user_without_page_edit_rights_cannot_send(
    get_send_to_smartling_url, page_with_translations, smartling_api, submitter_without_page_rights_client
):
    url = get_send_to_smartling_url([page_with_translations.translations["fr"]])

    confirmation = submitter_without_page_rights_client.get(url)
    submitter_without_page_rights_client.post(url)

    assert_confirmation_lists(confirmation, eligible=set(), no_access={"fr"}, ineligible=set())
    assert not Job.objects.exists()


@pytest.fixture
def snippet_translation(page_with_translations) -> Translation:
    tag = Tag.objects.create(name="Privacy", slug="privacy", locale=page_with_translations.page.locale)
    source, _ = TranslationSource.get_or_create_from_instance(tag)
    return Translation.objects.create(source=source, target_locale=page_with_translations.translations["fr"].target_locale, enabled=True)


def test_user_without_snippet_change_rights_cannot_send_its_translation(get_send_to_smartling_url, snippet_translation, translator_client):
    response = translator_client.get(get_send_to_smartling_url([snippet_translation]))

    assert_confirmation_lists(response, eligible=set(), no_access={"fr"}, ineligible=set())


def test_user_with_snippet_change_rights_can_send_its_translation(admin_client, get_send_to_smartling_url, snippet_translation):
    response = admin_client.get(get_send_to_smartling_url([snippet_translation]))

    assert_confirmation_lists(response, eligible={"fr"}, no_access=set(), ineligible=set())


def test_send_with_id_all_creates_no_job(next_url, page_with_translations, smartling_api, translator_client):
    url = reverse("wagtail_bulk_action", args=SEND_TO_SMARTLING_URL_ARGS)

    translator_client.post(f"{url}?{urlencode({'next': next_url, 'id': 'all'})}")

    assert not Job.objects.exists()


# Execution


def test_send_creates_unsynced_job_for_eligible_translations(
    get_send_to_smartling_url, page_with_translations, smartling_api, translator, translator_client
):
    translations = page_with_translations.translations

    translator_client.post(get_send_to_smartling_url([translations["fr"], translations["de"]]))

    job = Job.objects.get()
    assert job.status == JobStatus.UNSYNCED
    assert job.user == translator
    job_file = job.files.get()
    assert job_file.translation_source == page_with_translations.source
    assert job_file.content_hash == get_current_content_hash(page_with_translations.source)
    assert get_job_language_codes(job) == {"fr", "de"}
    assert job.due_date is None


def test_send_adds_locales_to_unsynced_job_for_current_content(get_send_to_smartling_url, page_with_translations, smartling_api, translator_client):
    translations = page_with_translations.translations
    existing_job = create_smartling_job(translations["de"], JobStatus.UNSYNCED, content_hash=get_current_content_hash(page_with_translations.source))

    translator_client.post(get_send_to_smartling_url([translations["fr"]]))

    assert list(Job.objects.all()) == [existing_job]
    assert get_job_language_codes(existing_job) == {"de", "fr"}


def test_send_leaves_out_ineligible_translations(
    get_send_to_smartling_url, other_page_with_translations, page_with_translations, smartling_api, translator_client
):
    translations = page_with_translations.translations
    stop_syncing(translations["de"])
    other_fr = other_page_with_translations.translations["fr"]
    other_hash = get_current_content_hash(other_page_with_translations.source)
    in_progress_job = create_smartling_job(other_fr, JobStatus.IN_PROGRESS, content_hash=other_hash)
    selected = [translations["fr"], translations["cy"], translations["en-CA"], translations["de"], other_fr]

    response = translator_client.post(get_send_to_smartling_url(selected), follow=True)

    new_job = Job.objects.exclude(pk=in_progress_job.pk).get()
    assert get_job_language_codes(new_job) == {"fr"}
    assert new_job.files.get().translation_source == page_with_translations.source
    assert list(in_progress_job.translations.all()) == [other_fr]
    assert "1 translation sent to Smartling" in get_messages_contents(response)


def test_send_creates_job_for_last_synced_content_without_syncing_source(
    get_send_to_smartling_url, page_with_translations, smartling_api, translator_client
):
    source = page_with_translations.source
    synced_hash = get_current_content_hash(source)
    synced_content = source.content_json
    create_unsynced_revision(page_with_translations.page)

    translator_client.post(get_send_to_smartling_url([page_with_translations.translations["fr"]]))

    source.refresh_from_db()
    assert Job.objects.get().files.get().content_hash == synced_hash
    assert source.content_json == synced_content


def test_send_creates_one_job_per_source(
    get_send_to_smartling_url, other_page_with_translations, page_with_translations, smartling_api, translator_client
):
    fr = page_with_translations.translations["fr"]
    other_fr = other_page_with_translations.translations["fr"]

    response = translator_client.post(get_send_to_smartling_url([fr, other_fr]), follow=True)

    assert Job.objects.count() == 2
    page_job = Job.objects.get(files__translation_source=page_with_translations.source)
    other_page_job = Job.objects.get(files__translation_source=other_page_with_translations.source)
    assert list(page_job.translations.all()) == [fr]
    assert list(other_page_job.translations.all()) == [other_fr]
    assert "2 translations sent to Smartling" in get_messages_contents(response)


@pytest.mark.parametrize(
    ("language_codes", "message"),
    [(["fr"], "1 translation sent to Smartling"), (["fr", "de"], "2 translations sent to Smartling")],
    ids=["one", "two"],
)
def test_send_reports_success_and_redirects_to_next(
    get_send_to_smartling_url, language_codes, message, next_url, page_with_translations, smartling_api, translator_client
):
    selected = [page_with_translations.translations[code] for code in language_codes]

    response = translator_client.post(get_send_to_smartling_url(selected), follow=True)

    final_url, _status_code = response.redirect_chain[-1]
    assert final_url == next_url
    assert message in get_messages_contents(response)


def test_send_when_smartling_is_unreachable_creates_no_job(
    caplog, get_send_to_smartling_url, next_url, page_with_translations, smartling_api, translator_client
):
    smartling_api.replace(responses.GET, get_smartling_project_details_url(), body=requests.ConnectionError("Smartling is unreachable"))

    response = translator_client.post(get_send_to_smartling_url([page_with_translations.translations["fr"]]), follow=True)

    assert not Job.objects.exists()
    final_url, _status_code = response.redirect_chain[-1]
    assert final_url == next_url
    [message] = [message.lower() for message in get_messages_contents(response)]
    assert "couldn't create the smartling job" in message
    assert "nothing was sent" in message
    assert any(record.exc_info for record in caplog.records)


def test_send_failure_for_second_source_keeps_first_sources_job(
    get_send_to_smartling_url, other_page_with_translations, page_with_translations, smartling_api, translator_client
):
    create_job = Job.get_or_create_from_source_and_translation_data

    def refuse_job(*args, **kwargs):
        raise SmartlingAPIError("Smartling refused the job")

    job_creators_in_call_order = iter([create_job, refuse_job])

    def create_first_job_then_refuse(*args, **kwargs):
        return next(job_creators_in_call_order)(*args, **kwargs)

    selected = [page_with_translations.translations["fr"], other_page_with_translations.translations["fr"]]

    with mock.patch.object(Job, "get_or_create_from_source_and_translation_data", side_effect=create_first_job_then_refuse) as create:
        response = translator_client.post(get_send_to_smartling_url(selected), follow=True)

    assert create.call_count == 2
    # Both are fr, so either source can go first.
    [job] = Job.objects.all()
    assert job.translations.get() in selected
    [message] = get_messages_contents(response)
    assert "1 was sent" in message


def test_send_failure_adding_locales_to_synced_job_keeps_those_smartling_accepted(
    get_send_to_smartling_url, page_with_translations, smartling_api, translator_client
):
    translations = page_with_translations.translations
    draft_job = create_smartling_job(translations["en-CA"], JobStatus.DRAFT, content_hash=get_current_content_hash(page_with_translations.source))

    # de is added first (by language code), then Smartling refuses fr.
    with mock.patch.object(models.client, "add_locale_to_job", side_effect=[None, SmartlingAPIError("Smartling refused fr")]) as add:
        response = translator_client.post(get_send_to_smartling_url([translations["fr"], translations["de"]]), follow=True)

    assert add.call_count == 2
    assert get_job_language_codes(draft_job) == {"en-CA", "de"}
    [message] = get_messages_contents(response)
    assert "1 was sent" in message
    assert "nothing was sent" not in message


def test_before_bulk_action_hook_creates_no_job_if_send_is_blocked(
    get_send_to_smartling_url, page_with_translations, smartling_api, translator_client
):
    def block_bulk_action(request, action_type, objects, action_class_instance):
        return HttpResponse("Blocked", status=403)

    with hooks.register_temporarily("before_bulk_action", block_bulk_action):
        response = translator_client.post(get_send_to_smartling_url([page_with_translations.translations["fr"]]))

    assert response.status_code == 403
    assert not Job.objects.exists()


def test_send_runs_after_bulk_action_hook_with_sent_translations(get_send_to_smartling_url, page_with_translations, smartling_api, translator_client):
    fr = page_with_translations.translations["fr"]
    after_bulk_action = mock.Mock(return_value=None)

    with hooks.register_temporarily("after_bulk_action", after_bulk_action):
        translator_client.post(get_send_to_smartling_url([fr]))

    after_bulk_action.assert_called_once()
    _request, action_type, objects, _action = after_bulk_action.call_args.args
    assert action_type == "send_to_smartling"
    assert list(objects) == [fr]
