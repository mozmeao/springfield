# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from django.urls import reverse

import pytest
from wagtail.models import Locale
from wagtail_localize_smartling.api.types import JobStatus

from springfield.cms.tests.factories import WagtailUserFactory
from springfield.cms.tests.test_translation_management.conftest import (
    add_job,
    add_untracked_page,
    current_hash,
    locale_row,
    table_row,
    translated_via_cell,
)

pytestmark = pytest.mark.django_db

NOT_TRANSLATED_YET = "Not translated yet"
OUTDATED = "Source changed since last sent to Smartling"
PENDING_STATUSES = [JobStatus.UNSYNCED, JobStatus.DRAFT, JobStatus.AWAITING_AUTHORIZATION, JobStatus.IN_PROGRESS]
FINISHED_STATUSES = [JobStatus.COMPLETED, JobStatus.CLOSED, JobStatus.CANCELLED, JobStatus.DELETED]


@pytest.fixture
def translated_via(admin_client, manage_url, page_with_translations):
    """The Translated via cell of a translation's row on the manage view."""

    def _translated_via(language_code):
        response = admin_client.get(manage_url(page_with_translations.page))
        return translated_via_cell(table_row(response, page_with_translations.translations[language_code]))

    return _translated_via


def inspect_url(job):
    return reverse("wagtail_localize_smartling_jobs:inspect", args=[job.pk])


def list_items(cell):
    return [item.get_text(strip=True) for item in cell.select("li")]


def links(cell):
    """The cell's links as {href: text}."""
    return {link["href"]: link.get_text(strip=True) for link in cell.select("a")}


def pending_job_link_text(job):
    return f"Smartling: {JobStatus(job.status).label}"


# Counts


def no_job(translated, smartling_job):
    pass


@pytest.mark.parametrize(
    ("add_fr_job", "labels"),
    [
        pytest.param(no_job, ["Manual (1)", "Other tool (1)", "PO File (1)"], id="no_job"),
        pytest.param(add_job("fr", JobStatus.COMPLETED), ["Manual (1)", "PO File (1)", "Smartling (1)"], id="completed_job"),
    ],
)
def test_translated_via_lists_string_counts_by_tool_alphabetically(
    add_fr_job, labels, page_with_translations, smartling_job, translate_segments, translated_via
):
    fr = page_with_translations.translations["fr"]
    translate_segments(fr, 1, tool_name="PO File")
    translate_segments(fr, 1, user=WagtailUserFactory(username="translator"), offset=1)
    translate_segments(fr, 1, offset=2)
    add_fr_job(page_with_translations, smartling_job)

    cell = translated_via("fr")

    assert list_items(cell) == labels


@pytest.mark.parametrize("status", [JobStatus.COMPLETED, JobStatus.CLOSED])
def test_strings_without_tool_or_translator_counted_as_smartling_with_completed_or_closed_job(
    page_with_translations, smartling_job, status, translate_segments, translated_via
):
    fr = page_with_translations.translations["fr"]
    translate_segments(fr, 2)
    smartling_job(fr, status, content_hash=current_hash(page_with_translations.source))

    cell = translated_via("fr")

    assert "Smartling (2)" in list_items(cell)
    assert "Other tool" not in cell.get_text()


@pytest.mark.parametrize(
    "add_some_job",
    [
        pytest.param(add_job("fr", JobStatus.IN_PROGRESS), id="in_progress_job"),
        pytest.param(add_job("fr", JobStatus.CANCELLED), id="cancelled_job"),
        pytest.param(add_job("fr", JobStatus.DELETED), id="deleted_job"),
        pytest.param(add_job("de", JobStatus.COMPLETED), id="completed_job_for_other_locale"),
        pytest.param(add_job("fr", JobStatus.COMPLETED, on_other_page=True), id="completed_job_for_other_page"),
    ],
)
def test_strings_without_tool_or_translator_counted_as_other_tool_without_completed_or_closed_job_for_translation(
    add_some_job, other_page_with_translations, page_with_translations, smartling_job, translate_segments, translated_via
):
    translate_segments(page_with_translations.translations["fr"], 1)
    add_some_job(page_with_translations, smartling_job, other_page_with_translations)

    cell = translated_via("fr")

    assert "Other tool (1)" in list_items(cell)
    assert "Smartling (" not in cell.get_text()


def has_error(translated, translate_segments, translate_stale_segment):
    translate_segments(translated.translations["fr"], 1, has_error=True)


def stale_segment(translated, translate_segments, translate_stale_segment):
    translate_stale_segment(translated.translations["fr"])


def other_locale(translated, translate_segments, translate_stale_segment):
    translate_segments(translated.translations["de"], 1)


@pytest.mark.parametrize("add_string", [has_error, stale_segment, other_locale], ids=lambda add_string: add_string.__name__)
def test_translated_via_ignores_errored_stale_and_other_locale_strings(
    add_string, page_with_translations, smartling_job, translate_segments, translate_stale_segment, translated_via
):
    smartling_job(page_with_translations.translations["fr"], JobStatus.COMPLETED, content_hash=current_hash(page_with_translations.source))
    add_string(page_with_translations, translate_segments, translate_stale_segment)

    assert NOT_TRANSLATED_YET in translated_via("fr").get_text()


def test_untranslated_row_without_jobs_shows_not_translated_yet(translated_via):
    assert NOT_TRANSLATED_YET in translated_via("fr").get_text()


def test_untracked_page_row_shows_dash(admin_client, manage_url, page_with_translations):
    add_untracked_page(page_with_translations.page, "es-AR")

    response = admin_client.get(manage_url(page_with_translations.page))

    cell = translated_via_cell(locale_row(response, Locale.objects.get(language_code="es-AR").get_display_name()))
    assert cell.get_text(strip=True) == "-"


# Pending job links


@pytest.mark.parametrize("status", PENDING_STATUSES)
def test_pending_job_links_to_inspect_view(page_with_translations, smartling_job, status, translated_via):
    job = smartling_job(page_with_translations.translations["fr"], status, content_hash=current_hash(page_with_translations.source))

    cell = translated_via("fr")

    assert links(cell) == {inspect_url(job): pending_job_link_text(job)}
    assert NOT_TRANSLATED_YET not in cell.get_text()


@pytest.mark.parametrize("status", FINISHED_STATUSES)
def test_finished_job_has_no_pending_job_link(page_with_translations, smartling_job, status, translated_via):
    job = smartling_job(page_with_translations.translations["fr"], status, content_hash=current_hash(page_with_translations.source))

    cell = translated_via("fr")

    assert inspect_url(job) not in links(cell)
    assert "Smartling: " not in cell.get_text()


def test_every_pending_job_is_linked(page_with_translations, smartling_job, translated_via):
    fr = page_with_translations.translations["fr"]
    jobs = [
        smartling_job(fr, JobStatus.IN_PROGRESS, content_hash="older-content-hash"),
        smartling_job(fr, JobStatus.UNSYNCED, content_hash=current_hash(page_with_translations.source)),
    ]

    cell = translated_via("fr")

    assert [inspect_url(job) in links(cell) for job in jobs] == [True, True]


def test_pending_job_link_shown_below_counts(page_with_translations, smartling_job, translate_segments, translated_via):
    fr = page_with_translations.translations["fr"]
    translate_segments(fr, 1, tool_name="PO File")
    job = smartling_job(fr, JobStatus.IN_PROGRESS, content_hash=current_hash(page_with_translations.source))

    cell = translated_via("fr")

    counts_and_links = [element.get_text(strip=True) for element in cell.select("li, a")]
    assert counts_and_links == ["PO File (1)", pending_job_link_text(job)]


def test_pending_job_link_shows_only_on_its_translation_row(page_with_translations, smartling_job, translated_via):
    job = smartling_job(page_with_translations.translations["de"], JobStatus.IN_PROGRESS, content_hash=current_hash(page_with_translations.source))

    assert inspect_url(job) not in links(translated_via("fr"))
    assert inspect_url(job) in links(translated_via("de"))


# Outdated job


@pytest.mark.parametrize("status", FINISHED_STATUSES)
def test_outdated_job_links_to_inspect_view(page_with_translations, smartling_job, status, translate_segments, translated_via):
    fr = page_with_translations.translations["fr"]
    translate_segments(fr, 1, tool_name="PO File")
    job = smartling_job(fr, status, content_hash="older-content-hash")

    cell = translated_via("fr")

    assert links(cell) == {inspect_url(job): OUTDATED}


def test_outdated_link_replaces_not_translated_yet(page_with_translations, smartling_job, translated_via):
    smartling_job(page_with_translations.translations["fr"], JobStatus.COMPLETED, content_hash="older-content-hash")

    cell = translated_via("fr")

    assert OUTDATED in cell.get_text()
    assert NOT_TRANSLATED_YET not in cell.get_text()


@pytest.mark.parametrize(
    ("hashes", "flagged"),
    [(["current", "older"], True), (["older", "current"], False)],
    ids=["newer_job_stale", "newer_job_current"],
)
def test_outdated_job_judged_by_latest_job(flagged, hashes, page_with_translations, smartling_job, translated_via):
    fr = page_with_translations.translations["fr"]
    content_hashes = {"current": current_hash(page_with_translations.source), "older": "older-content-hash"}
    older_job, newer_job = (smartling_job(fr, JobStatus.COMPLETED, content_hash=content_hashes[key]) for key in hashes)

    cell = translated_via("fr")

    has_outdated_text = links(cell).get(inspect_url(newer_job)) == OUTDATED
    assert has_outdated_text is flagged
    assert inspect_url(older_job) not in links(cell)


@pytest.mark.parametrize(
    "add_some_job",
    [
        pytest.param(add_job("fr", JobStatus.COMPLETED), id="hash_matches_source"),
        pytest.param(add_job("fr", JobStatus.COMPLETED, content_hash=""), id="empty_hash"),
        pytest.param(add_job("fr", JobStatus.IN_PROGRESS, content_hash="older-content-hash"), id="in_progress_job_with_stale_hash"),
        pytest.param(add_job("de", JobStatus.COMPLETED, content_hash="older-content-hash"), id="stale_job_on_other_translation"),
    ],
)
def test_outdated_job_link_not_shown(add_some_job, page_with_translations, smartling_job, translated_via):
    add_some_job(page_with_translations, smartling_job)

    assert OUTDATED not in translated_via("fr").get_text()
