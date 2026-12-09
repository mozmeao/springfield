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
    add_job,
    current_hash,
    get_messages_contents,
    make_source_behind,
    parse,
    smartling_project_details_url,
)

pytestmark = pytest.mark.django_db

UNSYNCED_WARNING = "last synced"
PENDING_STATUSES = [JobStatus.UNSYNCED, JobStatus.DRAFT, JobStatus.AWAITING_AUTHORIZATION, JobStatus.IN_PROGRESS]


@pytest.fixture
def next_url(manage_url, page_with_translations):
    return manage_url(page_with_translations.page)


@pytest.fixture
def send_to_smartling_url(next_url):
    def _send_to_smartling_url(translations):
        query = urlencode([("next", next_url), *(("id", translation.pk) for translation in translations)])
        return reverse("wagtail_bulk_action", args=["wagtail_localize", "translation", "send_to_smartling"]) + f"?{query}"

    return _send_to_smartling_url


def listed(response):
    """Language codes of the translations a confirmation page lists as eligible, without access and ineligible."""
    context = response.context
    return (
        {item["item"].target_locale.language_code for item in context["items"]},
        {translation.target_locale.language_code for translation in context.get("items_with_no_access", [])},
        {translation.target_locale.language_code for translation in context.get("items_ineligible", [])},
    )


def stop_syncing(translation):
    translation.enabled = False
    translation.save(update_fields=["enabled"])


def job_locales(job):
    return {translation.target_locale.language_code for translation in job.translations.all()}


# Confirmation


def test_confirmation_lists_eligible_locales_without_creating_a_job(admin_client, page_with_translations, send_to_smartling_url):
    translations = page_with_translations.translations

    response = admin_client.get(send_to_smartling_url([translations["fr"], translations["de"]]))

    assert response.status_code == 200
    assert listed(response) == ({"fr", "de"}, set(), set())
    assert not Job.objects.exists()


def welsh(translated, smartling_job):
    return translated.translations["cy"]


def alias(translated, smartling_job):
    return translated.translations["en-CA"]


def not_syncing(translated, smartling_job):
    stop_syncing(translated.translations["de"])
    return translated.translations["de"]


@pytest.mark.parametrize(
    "make_ineligible",
    [
        pytest.param(welsh, id="welsh"),
        pytest.param(alias, id="alias"),
        pytest.param(not_syncing, id="not_syncing"),
        *(pytest.param(add_job("de", status), id=f"queued_{status.lower()}") for status in PENDING_STATUSES),
    ],
)
def test_confirmation_sets_aside_ineligible_translation(admin_client, make_ineligible, page_with_translations, send_to_smartling_url, smartling_job):
    ineligible = make_ineligible(page_with_translations, smartling_job)

    response = admin_client.get(send_to_smartling_url([page_with_translations.translations["fr"], ineligible]))

    assert listed(response) == ({"fr"}, set(), {ineligible.target_locale.language_code})


@pytest.mark.parametrize(
    "add_fr_job",
    [
        pytest.param(add_job("fr", JobStatus.IN_PROGRESS, content_hash="older-content-hash"), id="pending_job_for_older_content"),
        pytest.param(add_job("fr", JobStatus.COMPLETED), id="completed_job"),
        pytest.param(add_job("fr", JobStatus.CLOSED), id="closed_job"),
        pytest.param(add_job("fr", JobStatus.CANCELLED), id="cancelled_job"),
        pytest.param(add_job("fr", JobStatus.DELETED), id="deleted_job"),
        pytest.param(add_job("de", JobStatus.IN_PROGRESS), id="pending_job_for_other_locale"),
        pytest.param(add_job("fr", JobStatus.IN_PROGRESS, on_other_page=True), id="pending_job_for_other_page"),
    ],
)
def test_confirmation_lists_translation_as_eligible_without_pending_job_for_its_current_content(
    add_fr_job, admin_client, other_page_with_translations, page_with_translations, send_to_smartling_url, smartling_job
):
    add_fr_job(page_with_translations, smartling_job, other_page_with_translations)

    response = admin_client.get(send_to_smartling_url([page_with_translations.translations["fr"]]))

    assert listed(response) == ({"fr"}, set(), set())


def test_send_without_eligible_translations_offers_only_go_back_and_creates_no_job(
    admin_client, page_with_translations, send_to_smartling_url, smartling_api
):
    translations = page_with_translations.translations
    url = send_to_smartling_url([translations["cy"], translations["en-CA"]])

    confirmation = admin_client.get(url)
    admin_client.post(url)

    assert listed(confirmation) == (set(), set(), {"cy", "en-CA"})
    page = parse(confirmation)
    assert page.select_one(f'form[action="{confirmation.context["submit_url"]}"]') is None
    assert "Go back" in [link.get_text(strip=True) for link in page.select("a")]
    assert not Job.objects.exists()


def single_source_behind(translated, other_translated):
    make_source_behind(translated.page)
    return [translated.translations["fr"]]


def one_of_two_sources_behind(translated, other_translated):
    make_source_behind(other_translated.page)
    return [translated.translations["fr"], other_translated.translations["fr"]]


@pytest.mark.parametrize("select_behind", [single_source_behind, one_of_two_sources_behind], ids=lambda select_behind: select_behind.__name__)
def test_confirmation_warns_when_source_has_unsynced_changes(
    admin_client, other_page_with_translations, page_with_translations, select_behind, send_to_smartling_url
):
    selected = select_behind(page_with_translations, other_page_with_translations)

    response = admin_client.get(send_to_smartling_url(selected))

    assert UNSYNCED_WARNING in parse(response).get_text().lower()


def source_synced(translated):
    pass


def behind_but_no_enabled_translations(translated):
    make_source_behind(translated.page)
    for translation in translated.translations.values():
        stop_syncing(translation)


@pytest.mark.parametrize("prepare", [source_synced, behind_but_no_enabled_translations], ids=lambda prepare: prepare.__name__)
def test_confirmation_has_no_unsynced_warning(admin_client, page_with_translations, prepare, send_to_smartling_url):
    prepare(page_with_translations)

    response = admin_client.get(send_to_smartling_url([page_with_translations.translations["fr"]]))

    assert response.status_code == 200
    assert UNSYNCED_WARNING not in parse(response).get_text().lower()


# Permission


def test_user_without_submit_translation_cannot_send(
    editor_without_submit_translation_client, page_with_translations, send_to_smartling_url, smartling_api
):
    translations = page_with_translations.translations
    url = send_to_smartling_url([translations["fr"], translations["cy"]])

    confirmation = editor_without_submit_translation_client.get(url)
    editor_without_submit_translation_client.post(url)

    assert listed(confirmation) == (set(), {"fr"}, {"cy"})
    assert not Job.objects.exists()


def test_user_without_page_edit_rights_cannot_send(
    page_with_translations, send_to_smartling_url, smartling_api, submitter_without_page_rights_client
):
    url = send_to_smartling_url([page_with_translations.translations["fr"]])

    confirmation = submitter_without_page_rights_client.get(url)
    submitter_without_page_rights_client.post(url)

    assert listed(confirmation) == (set(), {"fr"}, set())
    assert not Job.objects.exists()


@pytest.fixture
def snippet_translation(page_with_translations):
    tag = Tag.objects.create(name="Privacy", slug="privacy", locale=page_with_translations.page.locale)
    source, _ = TranslationSource.get_or_create_from_instance(tag)
    return Translation.objects.create(source=source, target_locale=page_with_translations.translations["fr"].target_locale, enabled=True)


def test_user_without_snippet_change_rights_cannot_send_its_translation(send_to_smartling_url, snippet_translation, translator_client):
    response = translator_client.get(send_to_smartling_url([snippet_translation]))

    assert listed(response) == (set(), {"fr"}, set())


def test_user_with_snippet_change_rights_can_send_its_translation(admin_client, send_to_smartling_url, snippet_translation):
    response = admin_client.get(send_to_smartling_url([snippet_translation]))

    assert listed(response) == ({"fr"}, set(), set())


def test_send_with_id_all_creates_no_job(next_url, page_with_translations, smartling_api, translator_client):
    url = reverse("wagtail_bulk_action", args=["wagtail_localize", "translation", "send_to_smartling"])

    translator_client.post(f"{url}?{urlencode({'next': next_url, 'id': 'all'})}")

    assert not Job.objects.exists()


# Execution


def test_send_creates_unsynced_job_for_eligible_translations(
    page_with_translations, send_to_smartling_url, smartling_api, translator, translator_client
):
    translations = page_with_translations.translations

    translator_client.post(send_to_smartling_url([translations["fr"], translations["de"]]))

    job = Job.objects.get()
    assert job.status == JobStatus.UNSYNCED
    assert job.user == translator
    assert job.translation_source == page_with_translations.source
    assert job.content_hash == current_hash(page_with_translations.source)
    assert job_locales(job) == {"fr", "de"}
    assert job.due_date is None


def test_send_adds_locales_to_unsynced_job_for_current_content(
    page_with_translations, send_to_smartling_url, smartling_api, smartling_job, translator_client
):
    translations = page_with_translations.translations
    existing = smartling_job(translations["de"], JobStatus.UNSYNCED, content_hash=current_hash(page_with_translations.source))

    translator_client.post(send_to_smartling_url([translations["fr"]]))

    assert list(Job.objects.all()) == [existing]
    assert job_locales(existing) == {"de", "fr"}


def test_send_leaves_out_ineligible_translations(
    other_page_with_translations, page_with_translations, send_to_smartling_url, smartling_api, smartling_job, translator_client
):
    translations = page_with_translations.translations
    stop_syncing(translations["de"])
    other_fr = other_page_with_translations.translations["fr"]
    in_progress = smartling_job(other_fr, JobStatus.IN_PROGRESS, content_hash=current_hash(other_page_with_translations.source))
    selected = [translations["fr"], translations["cy"], translations["en-CA"], translations["de"], other_fr]

    response = translator_client.post(send_to_smartling_url(selected), follow=True)

    new_job = Job.objects.exclude(pk=in_progress.pk).get()
    assert job_locales(new_job) == {"fr"}
    assert new_job.translation_source == page_with_translations.source
    assert list(in_progress.translations.all()) == [other_fr]
    assert "1 translation sent to Smartling" in get_messages_contents(response)


def test_send_creates_job_for_last_synced_content_without_syncing_source(
    page_with_translations, send_to_smartling_url, smartling_api, translator_client
):
    source = page_with_translations.source
    synced_hash = current_hash(source)
    synced_content = source.content_json
    make_source_behind(page_with_translations.page)

    translator_client.post(send_to_smartling_url([page_with_translations.translations["fr"]]))

    source.refresh_from_db()
    assert Job.objects.get().content_hash == synced_hash
    assert source.content_json == synced_content


def test_send_creates_one_job_per_source(
    other_page_with_translations, page_with_translations, send_to_smartling_url, smartling_api, translator_client
):
    fr = page_with_translations.translations["fr"]
    other_fr = other_page_with_translations.translations["fr"]

    response = translator_client.post(send_to_smartling_url([fr, other_fr]), follow=True)

    jobs_by_source = {job.translation_source: list(job.translations.all()) for job in Job.objects.all()}
    assert jobs_by_source == {page_with_translations.source: [fr], other_page_with_translations.source: [other_fr]}
    assert "2 translations sent to Smartling" in get_messages_contents(response)


@pytest.mark.parametrize(
    ("language_codes", "message"),
    [(["fr"], "1 translation sent to Smartling"), (["fr", "de"], "2 translations sent to Smartling")],
    ids=["one", "two"],
)
def test_send_reports_success_and_redirects_to_next(
    language_codes, message, next_url, page_with_translations, send_to_smartling_url, smartling_api, translator_client
):
    selected = [page_with_translations.translations[code] for code in language_codes]

    response = translator_client.post(send_to_smartling_url(selected), follow=True)

    assert response.redirect_chain[-1][0] == next_url
    assert message in get_messages_contents(response)


def test_send_when_smartling_is_unreachable_creates_no_job(
    caplog, next_url, page_with_translations, send_to_smartling_url, smartling_api, translator_client
):
    smartling_api.replace(responses.GET, smartling_project_details_url(), body=requests.ConnectionError("Smartling is unreachable"))

    response = translator_client.post(send_to_smartling_url([page_with_translations.translations["fr"]]), follow=True)

    assert not Job.objects.exists()
    assert response.redirect_chain[-1][0] == next_url
    [message] = [message.lower() for message in get_messages_contents(response)]
    assert "couldn't create the smartling job" in message
    assert "nothing was sent" in message
    assert any(record.exc_info for record in caplog.records)


def test_send_failure_for_second_source_keeps_first_sources_job(
    other_page_with_translations, page_with_translations, send_to_smartling_url, smartling_api, translator_client
):
    create_job = Job.get_or_create_from_source_and_translation_data

    def fail(*args, **kwargs):
        raise SmartlingAPIError("Smartling refused the job")

    calls = iter([create_job, fail])
    selected = [page_with_translations.translations["fr"], other_page_with_translations.translations["fr"]]

    with mock.patch.object(
        Job, "get_or_create_from_source_and_translation_data", side_effect=lambda *args, **kwargs: next(calls)(*args, **kwargs)
    ) as create:
        response = translator_client.post(send_to_smartling_url(selected), follow=True)

    assert create.call_count == 2
    # Both are fr, so either source can go first.
    [job] = Job.objects.all()
    assert job.translations.get() in selected
    [message] = get_messages_contents(response)
    assert "1 was sent" in message


def test_send_failure_adding_locales_to_synced_job_keeps_those_smartling_accepted(
    page_with_translations, send_to_smartling_url, smartling_api, smartling_job, translator_client
):
    translations = page_with_translations.translations
    draft = smartling_job(translations["en-CA"], JobStatus.DRAFT, content_hash=current_hash(page_with_translations.source))

    # de is added first (by language code), then Smartling refuses fr.
    with mock.patch.object(models.client, "add_locale_to_job", side_effect=[None, SmartlingAPIError("Smartling refused fr")]) as add:
        response = translator_client.post(send_to_smartling_url([translations["fr"], translations["de"]]), follow=True)

    assert add.call_count == 2
    assert job_locales(draft) == {"en-CA", "de"}
    [message] = get_messages_contents(response)
    assert "1 was sent" in message
    assert "nothing was sent" not in message


def test_before_bulk_action_hook_creates_no_job_if_send_is_blocked(page_with_translations, send_to_smartling_url, smartling_api, translator_client):
    def block(request, action_type, objects, action_class_instance):
        return HttpResponse("Blocked", status=403)

    with hooks.register_temporarily("before_bulk_action", block):
        response = translator_client.post(send_to_smartling_url([page_with_translations.translations["fr"]]))

    assert response.status_code == 403
    assert not Job.objects.exists()


def test_send_runs_after_bulk_action_hook_with_sent_translations(page_with_translations, send_to_smartling_url, smartling_api, translator_client):
    fr = page_with_translations.translations["fr"]
    after = mock.Mock(return_value=None)

    with hooks.register_temporarily("after_bulk_action", after):
        translator_client.post(send_to_smartling_url([fr]))

    after.assert_called_once()
    _request, action_type, objects, _action = after.call_args.args
    assert (action_type, list(objects)) == ("send_to_smartling", [fr])
