# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from django.urls import reverse
from django.utils import timezone

import pytest
from bs4 import Tag
from wagtail.models import Locale
from wagtail_localize_smartling.api.types import JobStatus
from wagtail_localize_smartling.models import Job, Order

from springfield.cms.tests.factories import WagtailUserFactory
from springfield.cms.tests.test_translation_management.conftest import (
    TranslatedPage,
    build_job_creator,
    create_draft_order,
    create_segment_translations,
    create_smartling_job,
    create_stale_segment_translation,
    create_untracked_page,
    get_current_content_hash,
    get_locale_row,
    get_manage_url,
    get_translated_via_cell,
    get_translation_row,
)

pytestmark = pytest.mark.django_db

NOT_TRANSLATED_YET = "Not translated yet"
OUTDATED = "Source changed since last sent to Smartling"
DRAFT_ORDER_LINK_TEXT = "Smartling: Waiting in unsubmitted order '{order_name}'"
OLDER_CONTENT_HASH = "older-content-hash"
PENDING_STATUSES = [JobStatus.UNSYNCED, JobStatus.DRAFT, JobStatus.AWAITING_AUTHORIZATION, JobStatus.IN_PROGRESS]
FINISHED_STATUSES = [JobStatus.COMPLETED, JobStatus.CLOSED, JobStatus.CANCELLED, JobStatus.DELETED]


@pytest.fixture
def request_translated_via_cell(admin_client, page_with_translations):
    """Requests the manage view and returns the Translated via cell of one translation's row."""

    def _request_translated_via_cell(language_code: str) -> Tag:
        response = admin_client.get(get_manage_url(page_with_translations.page))
        return get_translated_via_cell(get_translation_row(response, page_with_translations.translations[language_code]))

    return _request_translated_via_cell


def get_inspect_url(job: Job) -> str:
    return reverse("wagtail_localize_smartling_jobs:inspect", args=[job.order_id])


def get_edit_url(order: Order) -> str:
    return reverse("wagtail_localize_smartling_jobs:edit", args=[order.pk])


def get_draft_order_link_text(order: Order) -> str:
    return DRAFT_ORDER_LINK_TEXT.format(order_name=order.name)


def get_list_item_texts(cell: Tag) -> list[str]:
    return [item.get_text(strip=True) for item in cell.select("li")]


def get_links(cell: Tag) -> dict[str, str]:
    """The cell's links as {href: text}."""
    return {link["href"]: link.get_text(strip=True) for link in cell.select("a")}


def get_pending_job_link_text(job: Job) -> str:
    return f"Smartling: {JobStatus(job.status).label}"


# Counts


def create_no_job(translated_page: TranslatedPage) -> None:
    pass


@pytest.mark.parametrize(
    ("create_fr_job", "labels"),
    [
        pytest.param(create_no_job, ["Manual (1)", "Other tool (1)", "PO File (1)"], id="no_job"),
        pytest.param(build_job_creator("fr", JobStatus.COMPLETED), ["Manual (1)", "PO File (1)", "Smartling (1)"], id="completed_job"),
    ],
)
def test_translated_via_lists_string_counts_by_tool_alphabetically(create_fr_job, labels, page_with_translations, request_translated_via_cell):
    fr = page_with_translations.translations["fr"]
    create_segment_translations(fr, 1, tool_name="PO File")
    create_segment_translations(fr, 1, user=WagtailUserFactory(username="translator"), offset=1)
    create_segment_translations(fr, 1, offset=2)
    create_fr_job(page_with_translations)

    cell = request_translated_via_cell("fr")

    assert get_list_item_texts(cell) == labels


@pytest.mark.parametrize("status", [JobStatus.COMPLETED, JobStatus.CLOSED])
def test_strings_without_tool_or_translator_counted_as_smartling_with_completed_or_closed_job(
    page_with_translations, request_translated_via_cell, status
):
    fr = page_with_translations.translations["fr"]
    create_segment_translations(fr, 2)
    create_smartling_job(fr, status, content_hash=get_current_content_hash(page_with_translations.source))

    cell = request_translated_via_cell("fr")

    assert "Smartling (2)" in get_list_item_texts(cell)
    assert "Other tool" not in cell.get_text()


@pytest.mark.parametrize(
    "create_some_job",
    [
        pytest.param(build_job_creator("fr", JobStatus.IN_PROGRESS), id="in_progress_job"),
        pytest.param(build_job_creator("fr", JobStatus.CANCELLED), id="cancelled_job"),
        pytest.param(build_job_creator("fr", JobStatus.DELETED), id="deleted_job"),
        pytest.param(build_job_creator("de", JobStatus.COMPLETED), id="completed_job_for_other_locale"),
        pytest.param(build_job_creator("fr", JobStatus.COMPLETED, on_other_page=True), id="completed_job_for_other_page"),
    ],
)
def test_strings_without_tool_or_translator_counted_as_other_tool_without_completed_or_closed_job_for_translation(
    create_some_job, other_page_with_translations, page_with_translations, request_translated_via_cell
):
    create_segment_translations(page_with_translations.translations["fr"], 1)
    create_some_job(page_with_translations, other_page_with_translations)

    cell = request_translated_via_cell("fr")

    assert "Other tool (1)" in get_list_item_texts(cell)
    assert "Smartling (" not in cell.get_text()


def translate_fr_segment_with_error(translated_page: TranslatedPage) -> None:
    create_segment_translations(translated_page.translations["fr"], 1, has_error=True)


def translate_fr_stale_segment(translated_page: TranslatedPage) -> None:
    create_stale_segment_translation(translated_page.translations["fr"])


def translate_de_segment(translated_page: TranslatedPage) -> None:
    create_segment_translations(translated_page.translations["de"], 1)


@pytest.mark.parametrize(
    "translate_ignored_string",
    [translate_fr_segment_with_error, translate_fr_stale_segment, translate_de_segment],
    ids=lambda translate_ignored_string: translate_ignored_string.__name__,
)
def test_translated_via_ignores_errored_stale_and_other_locale_strings(page_with_translations, request_translated_via_cell, translate_ignored_string):
    fr = page_with_translations.translations["fr"]
    create_smartling_job(fr, JobStatus.COMPLETED, content_hash=get_current_content_hash(page_with_translations.source))
    translate_ignored_string(page_with_translations)

    assert NOT_TRANSLATED_YET in request_translated_via_cell("fr").get_text()


def test_untranslated_row_without_jobs_shows_not_translated_yet(request_translated_via_cell):
    assert NOT_TRANSLATED_YET in request_translated_via_cell("fr").get_text()


def test_untracked_page_row_shows_dash(admin_client, page_with_translations):
    create_untracked_page(page_with_translations.page, "es-AR")

    response = admin_client.get(get_manage_url(page_with_translations.page))

    es_ar_row = get_locale_row(response, Locale.objects.get(language_code="es-AR").get_display_name())
    assert get_translated_via_cell(es_ar_row).get_text(strip=True) == "-"


# Pending job links


@pytest.mark.parametrize("status", PENDING_STATUSES)
def test_pending_job_links_to_inspect_view(page_with_translations, request_translated_via_cell, status):
    fr = page_with_translations.translations["fr"]
    job = create_smartling_job(fr, status, content_hash=get_current_content_hash(page_with_translations.source))

    cell = request_translated_via_cell("fr")

    expected_links = {get_inspect_url(job): get_pending_job_link_text(job)}
    assert get_links(cell) == expected_links
    assert NOT_TRANSLATED_YET not in cell.get_text()


@pytest.mark.parametrize("status", FINISHED_STATUSES)
def test_finished_job_has_no_pending_job_link(page_with_translations, request_translated_via_cell, status):
    fr = page_with_translations.translations["fr"]
    job = create_smartling_job(fr, status, content_hash=get_current_content_hash(page_with_translations.source))

    cell = request_translated_via_cell("fr")

    assert get_inspect_url(job) not in get_links(cell)
    assert "Smartling: " not in cell.get_text()


def test_every_pending_job_is_linked(page_with_translations, request_translated_via_cell):
    fr = page_with_translations.translations["fr"]
    in_progress_job = create_smartling_job(fr, JobStatus.IN_PROGRESS, content_hash=OLDER_CONTENT_HASH)
    unsynced_job = create_smartling_job(fr, JobStatus.UNSYNCED, content_hash=get_current_content_hash(page_with_translations.source))

    links = get_links(request_translated_via_cell("fr"))

    assert get_inspect_url(in_progress_job) in links
    assert get_inspect_url(unsynced_job) in links


def test_pending_job_link_shown_below_counts(page_with_translations, request_translated_via_cell):
    fr = page_with_translations.translations["fr"]
    create_segment_translations(fr, 1, tool_name="PO File")
    job = create_smartling_job(fr, JobStatus.IN_PROGRESS, content_hash=get_current_content_hash(page_with_translations.source))

    cell = request_translated_via_cell("fr")

    counts_and_links = [element.get_text(strip=True) for element in cell.select("li, a")]
    assert counts_and_links == ["PO File (1)", get_pending_job_link_text(job)]


def test_pending_job_link_shows_only_on_its_translation_row(page_with_translations, request_translated_via_cell):
    de = page_with_translations.translations["de"]
    job = create_smartling_job(de, JobStatus.IN_PROGRESS, content_hash=get_current_content_hash(page_with_translations.source))

    assert get_inspect_url(job) not in get_links(request_translated_via_cell("fr"))
    assert get_inspect_url(job) in get_links(request_translated_via_cell("de"))


def test_job_link_points_at_the_order_the_job_belongs_to(page_with_translations, request_translated_via_cell, smartling_api):
    # An earlier order keeps the job's pk and its order's pk apart.
    Order.objects.create(name="Earlier order", created_by=WagtailUserFactory(username="earlier-order-owner"))
    order = create_draft_order([page_with_translations.translations["fr"]])
    job = order.submit(user=order.created_by)
    assert job.pk != order.pk

    links = get_links(request_translated_via_cell("fr"))

    assert list(links) == [reverse("wagtail_localize_smartling_jobs:inspect", args=[order.pk])]


def test_job_without_an_order_is_not_linked(page_with_translations, request_translated_via_cell):
    fr = page_with_translations.translations["fr"]
    job = create_smartling_job(fr, JobStatus.IN_PROGRESS, content_hash=get_current_content_hash(page_with_translations.source))
    Job.objects.filter(pk=job.pk).update(order=None)

    assert get_links(request_translated_via_cell("fr")) == {}


def test_page_in_an_unsubmitted_order_links_to_that_order(page_with_translations, request_translated_via_cell):
    order = create_draft_order([page_with_translations.translations["fr"]])

    cell = request_translated_via_cell("fr")

    assert get_links(cell) == {get_edit_url(order): get_draft_order_link_text(order)}
    assert NOT_TRANSLATED_YET not in cell.get_text()


def test_every_unsubmitted_order_holding_the_translation_is_linked_by_name(page_with_translations, request_translated_via_cell):
    fr = page_with_translations.translations["fr"]
    first_order = create_draft_order([fr])
    second_order = create_draft_order([fr])
    second_order.name = "Second order"
    second_order.save(update_fields=["name"])

    links = get_links(request_translated_via_cell("fr"))

    assert list(links.items()) == [
        (get_edit_url(first_order), get_draft_order_link_text(first_order)),
        (get_edit_url(second_order), get_draft_order_link_text(second_order)),
    ]
    assert len(set(links.values())) == 2


def test_unsubmitted_order_links_only_on_the_translations_it_holds(page_with_translations, request_translated_via_cell):
    order = create_draft_order([page_with_translations.translations["de"]])

    assert get_edit_url(order) not in get_links(request_translated_via_cell("fr"))
    assert get_edit_url(order) in get_links(request_translated_via_cell("de"))


def test_submitted_order_is_linked_once_by_its_job(page_with_translations, request_translated_via_cell, smartling_api):
    order = create_draft_order([page_with_translations.translations["fr"]])
    job = order.submit(user=order.created_by)

    cell = request_translated_via_cell("fr")

    links = [(link["href"], link.get_text(strip=True)) for link in cell.select("a")]
    assert links == [(get_inspect_url(job), get_pending_job_link_text(job))]


def test_unsubmitted_order_is_linked_after_the_outdated_job(page_with_translations, request_translated_via_cell):
    fr = page_with_translations.translations["fr"]
    outdated_job = create_smartling_job(fr, JobStatus.COMPLETED, content_hash=OLDER_CONTENT_HASH)
    order = create_draft_order([fr])

    links = get_links(request_translated_via_cell("fr"))

    assert list(links.items()) == [
        (get_inspect_url(outdated_job), OUTDATED),
        (get_edit_url(order), get_draft_order_link_text(order)),
    ]


# Outdated job


@pytest.mark.parametrize("status", FINISHED_STATUSES)
def test_outdated_job_links_to_inspect_view(page_with_translations, request_translated_via_cell, status):
    fr = page_with_translations.translations["fr"]
    create_segment_translations(fr, 1, tool_name="PO File")
    job = create_smartling_job(fr, status, content_hash=OLDER_CONTENT_HASH)

    cell = request_translated_via_cell("fr")

    assert get_links(cell) == {get_inspect_url(job): OUTDATED}


def test_outdated_link_replaces_not_translated_yet(page_with_translations, request_translated_via_cell):
    create_smartling_job(page_with_translations.translations["fr"], JobStatus.COMPLETED, content_hash=OLDER_CONTENT_HASH)

    cell = request_translated_via_cell("fr")

    assert OUTDATED in cell.get_text()
    assert NOT_TRANSLATED_YET not in cell.get_text()


def test_outdated_newer_job_is_flagged_and_older_job_is_not_linked(page_with_translations, request_translated_via_cell):
    fr = page_with_translations.translations["fr"]
    older_job = create_smartling_job(fr, JobStatus.COMPLETED, content_hash=get_current_content_hash(page_with_translations.source))
    newer_job = create_smartling_job(fr, JobStatus.COMPLETED, content_hash=OLDER_CONTENT_HASH)

    links = get_links(request_translated_via_cell("fr"))

    assert links.get(get_inspect_url(newer_job)) == OUTDATED
    assert get_inspect_url(older_job) not in links


def test_current_newer_job_hides_outdated_older_job(page_with_translations, request_translated_via_cell):
    fr = page_with_translations.translations["fr"]
    older_job = create_smartling_job(fr, JobStatus.COMPLETED, content_hash=OLDER_CONTENT_HASH)
    newer_job = create_smartling_job(fr, JobStatus.COMPLETED, content_hash=get_current_content_hash(page_with_translations.source))

    links = get_links(request_translated_via_cell("fr"))

    assert get_inspect_url(newer_job) not in links
    assert get_inspect_url(older_job) not in links


@pytest.mark.parametrize(
    ("this_page_is_stale", "expected_link_texts"),
    [pytest.param(True, [OUTDATED], id="this_pages_file_stale"), pytest.param(False, [], id="other_pages_file_stale")],
)
def test_outdated_marker_reads_this_pages_file_in_a_job_carrying_several_pages(
    this_page_is_stale, expected_link_texts, other_page_with_translations, page_with_translations, request_translated_via_cell, smartling_api
):
    fr = page_with_translations.translations["fr"]
    # The other page goes in first, so this page's file is not the job's first one.
    order = create_draft_order([other_page_with_translations.translations["fr"], fr])
    job = order.submit(user=order.created_by)
    Job.objects.filter(pk=job.pk).update(
        status=JobStatus.COMPLETED, translation_job_uid="job-uid", first_synced_at=timezone.now(), last_synced_at=timezone.now()
    )
    assert [job_file.translation_source for job_file in job.files.all()] == [other_page_with_translations.source, page_with_translations.source]
    stale_source = page_with_translations.source if this_page_is_stale else other_page_with_translations.source
    job.files.filter(translation_source=stale_source).update(content_hash=OLDER_CONTENT_HASH)

    links = get_links(request_translated_via_cell("fr"))

    assert list(links.values()) == expected_link_texts


@pytest.mark.parametrize(
    "create_some_job",
    [
        pytest.param(build_job_creator("fr", JobStatus.COMPLETED), id="hash_matches_source"),
        pytest.param(build_job_creator("fr", JobStatus.COMPLETED, content_hash=""), id="empty_hash"),
        pytest.param(build_job_creator("fr", JobStatus.IN_PROGRESS, content_hash=OLDER_CONTENT_HASH), id="in_progress_job_with_stale_hash"),
        pytest.param(build_job_creator("de", JobStatus.COMPLETED, content_hash=OLDER_CONTENT_HASH), id="stale_job_on_other_translation"),
    ],
)
def test_outdated_job_link_not_shown(create_some_job, page_with_translations, request_translated_via_cell):
    create_some_job(page_with_translations)

    assert OUTDATED not in request_translated_via_cell("fr").get_text()
