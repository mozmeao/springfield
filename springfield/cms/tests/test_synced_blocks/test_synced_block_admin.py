# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import json
from urllib.parse import urlencode

from django.urls import reverse
from django.utils import translation

import pytest
from bs4 import BeautifulSoup

from springfield.cms.models import SyncedBlockSnippet
from springfield.cms.tests.test_synced_blocks.conftest import (
    cards_list_item,
    collapse_whitespace,
    comparison_table_item,
    get_locale,
    section_item,
    synced_block_item,
)

pytestmark = [pytest.mark.django_db]

LISTING_URL_NAME = "wagtailsnippets_cms_syncedblocksnippet:list"
CHOOSE_URL_NAME = "wagtailsnippetchoosers_cms_syncedblocksnippet:choose"
CHOOSE_RESULTS_URL_NAME = "wagtailsnippetchoosers_cms_syncedblocksnippet:choose_results"


def listing_row(response, snippet_name):
    soup = BeautifulSoup(response.content, "html.parser")
    return soup.find(lambda tag: tag.name == "tr" and snippet_name in tag.get_text())


def keep_published(snippet):
    return snippet


def unpublish(snippet):
    snippet.unpublish()
    return snippet


def save_draft_edit(snippet):
    snippet.content = [comparison_table_item()]
    snippet.save_revision()
    return snippet


@pytest.mark.parametrize(
    "change_state, expected_status",
    [
        pytest.param(keep_published, "live", id="live"),
        pytest.param(unpublish, "draft", id="draft"),
        pytest.param(save_draft_edit, "live + draft", id="live_with_draft"),
    ],
)
def test_listing_shows_name_block_type_locale_and_status(admin_client, change_state, expected_status, synced_block_factory):
    snippet = change_state(synced_block_factory(comparison_table_item(), name="Enterprise support tiers"))

    response = admin_client.get(reverse(LISTING_URL_NAME), follow=True)

    assert response.status_code == 200
    row_text = collapse_whitespace(listing_row(response, "Enterprise support tiers").get_text(" ")).lower()
    assert "comparison table" in row_text
    assert snippet.locale.get_display_name().lower() in row_text
    assert expected_status in row_text


def used_on_two_pages(freeform_page_factory, snippet):
    freeform_page_factory(content=[synced_block_item(snippet)])
    freeform_page_factory(content=[synced_block_item(snippet)])


def used_twice_on_one_page(freeform_page_factory, snippet):
    freeform_page_factory(content=[synced_block_item(snippet), synced_block_item(snippet)])


@pytest.mark.parametrize(
    "place_snippet, expected_usage",
    [
        pytest.param(used_on_two_pages, "Used 2 times", id="two_pages"),
        pytest.param(used_twice_on_one_page, "Used 1 time", id="twice_on_one_page"),
    ],
)
def test_listing_usage_count_counts_pages(admin_client, expected_usage, freeform_page_factory, place_snippet, synced_block_factory):
    snippet = synced_block_factory(section_item(), name="Shared section")
    place_snippet(freeform_page_factory, snippet)

    response = admin_client.get(reverse(LISTING_URL_NAME), follow=True)

    usage_link = listing_row(response, "Shared section").find("a", string=lambda text: text and expected_usage in collapse_whitespace(text))
    assert usage_link["href"] == reverse("wagtailsnippets_cms_syncedblocksnippet:usage", args=[snippet.pk])


@pytest.mark.parametrize(
    "make_block",
    [
        pytest.param(comparison_table_item, id="comparison_table"),
        pytest.param(cards_list_item, id="cards_list"),
        pytest.param(section_item, id="section"),
    ],
)
def test_preview_renders_block_as_on_page(freeform_page_factory, make_block, rf, serve_page, synced_block_factory):
    block = make_block()
    snippet = synced_block_factory(block)
    # A page can't start with a block without a heading. A notification may, and leaves the block its heading level.
    page = freeform_page_factory(content=[{"type": "notification", "value": {"message": "<p>Notice</p>"}}, block])
    block_html = BeautifulSoup(serve_page(page).content, "html.parser").find("div", class_="fl-main").find_all(recursive=False)[1]

    with translation.override("en-US"):
        preview_response = snippet.serve_preview(rf.get("/"), snippet.default_preview_mode)
        preview_response.render()

    preview_html = BeautifulSoup(preview_response.content, "html.parser")
    # Store links carry the page's campaign, but the preview has no page to take that campaign from.
    for store_link in [*block_html.select(".fl-store-button"), *preview_html.select(".fl-store-button")]:
        store_link.decompose()
    # The preview shows the block on its own, so it numbers the block 1 where the page, after the notification, numbers it 2.
    assert collapse_whitespace(block_html).replace("block-2-", "block-1-") in collapse_whitespace(preview_html)


def english_snippet_with_french_translation(synced_block_factory, synced_block_translation_factory):
    english = synced_block_factory(section_item("English"), name="Shared section")
    french = synced_block_translation_factory(english, get_locale("fr"), section_item("Français"))
    french.name = "Section partagée"
    french.save()
    return english, french


def test_listing_usage_counts_pages_using_any_translation(
    admin_client, freeform_page_factory, synced_block_factory, synced_block_translation_factory
):
    """Translated pages reference the English snippet, so each translation's row counts them too."""
    english, french = english_snippet_with_french_translation(synced_block_factory, synced_block_translation_factory)
    # Creates the English page and its French translation, both referencing the English snippet.
    freeform_page_factory(content=[synced_block_item(english)], locale=get_locale("fr"))

    response = admin_client.get(reverse(LISTING_URL_NAME), {"locale": "fr"}, follow=True)

    usage_link = listing_row(response, "Section partagée").find("a", string=lambda text: text and "Used 2 times" in collapse_whitespace(text))
    assert usage_link["href"] == reverse("wagtailsnippets_cms_syncedblocksnippet:usage", args=[english.pk])


def delete_url(snippet):
    return reverse("wagtailsnippets_cms_syncedblocksnippet:delete", args=[snippet.pk])


@pytest.mark.parametrize("method", ["get", "post"])
def test_deleting_a_used_synced_block_is_blocked(admin_client, freeform_page_factory, method, synced_block_factory):
    snippet = synced_block_factory(section_item(), name="Shared section")
    freeform_page_factory(content=[synced_block_item(snippet)])

    response = getattr(admin_client, method)(delete_url(snippet), follow=True)

    assert SyncedBlockSnippet.objects.filter(pk=snippet.pk).exists()
    messages = [str(message) for message in response.context["messages"]]
    expected_message = '"Shared section" is used on 1 page. Remove it from those pages before deleting it.'
    assert expected_message in messages


def test_deleting_a_translation_of_a_used_synced_block_warns(
    admin_client, freeform_page_factory, synced_block_factory, synced_block_translation_factory
):
    english, french = english_snippet_with_french_translation(synced_block_factory, synced_block_translation_factory)
    freeform_page_factory(content=[synced_block_item(english)], locale=get_locale("fr"))

    response = admin_client.get(delete_url(french))

    assert response.status_code == 200
    messages = [str(message) for message in response.context["messages"]]
    expected_message = 'Pages in French that show "Section partagée" will fall back to another language once it is deleted.'
    assert expected_message in messages


def test_deleting_a_translation_of_a_used_synced_block_is_permitted(
    admin_client, freeform_page_factory, synced_block_factory, synced_block_translation_factory
):
    english, french = english_snippet_with_french_translation(synced_block_factory, synced_block_translation_factory)
    freeform_page_factory(content=[synced_block_item(english)], locale=get_locale("fr"))

    admin_client.post(delete_url(french))

    assert not SyncedBlockSnippet.objects.filter(pk=french.pk).exists()


def test_deleting_an_unused_synced_block_is_allowed(admin_client, synced_block_factory):
    snippet = synced_block_factory(section_item())

    admin_client.post(delete_url(snippet))

    assert not SyncedBlockSnippet.objects.filter(pk=snippet.pk).exists()


def unpublish_url(snippet):
    return reverse("wagtailsnippets_cms_syncedblocksnippet:unpublish", args=[snippet.pk])


def is_live(snippet):
    return SyncedBlockSnippet.objects.get(pk=snippet.pk).live


def test_unpublishing_a_synced_block_used_on_a_live_page_is_blocked(admin_client, freeform_page_factory, synced_block_factory):
    snippet = synced_block_factory(section_item(), name="Shared section")
    freeform_page_factory(content=[synced_block_item(snippet)])

    response = admin_client.post(unpublish_url(snippet), follow=True)

    assert is_live(snippet)
    messages = [str(message) for message in response.context["messages"]]
    expected_message = '"Shared section" is used on 1 published page. Remove it from those pages before unpublishing it.'
    assert expected_message in messages


def test_unpublishing_a_synced_block_used_only_on_draft_pages_is_allowed(admin_client, freeform_page_factory, synced_block_factory):
    snippet = synced_block_factory(section_item())
    freeform_page_factory(content=[synced_block_item(snippet)]).unpublish()

    admin_client.post(unpublish_url(snippet))

    assert not is_live(snippet)


def test_unpublishing_an_unused_synced_block_is_allowed(admin_client, synced_block_factory):
    snippet = synced_block_factory(section_item())

    admin_client.post(unpublish_url(snippet))

    assert not is_live(snippet)


def test_unpublishing_a_translation_shown_on_a_live_page_is_blocked(
    admin_client, freeform_page_factory, synced_block_factory, synced_block_translation_factory
):
    """Translated pages reference the English snippet but show the translation, and lose the block without it."""
    english, french = english_snippet_with_french_translation(synced_block_factory, synced_block_translation_factory)
    # Creates the English page and its French translation, both referencing the English snippet.
    freeform_page_factory(content=[synced_block_item(english)], locale=get_locale("fr"))

    response = admin_client.post(unpublish_url(french), follow=True)

    assert is_live(french)
    messages = [str(message) for message in response.context["messages"]]
    expected_message = '"Section partagée" is used on 1 published page. Remove it from those pages before unpublishing it.'
    assert expected_message in messages


def test_unpublishing_a_translation_used_only_on_other_language_pages_is_allowed(
    admin_client, freeform_page_factory, synced_block_factory, synced_block_translation_factory
):
    english, french = english_snippet_with_french_translation(synced_block_factory, synced_block_translation_factory)
    freeform_page_factory(content=[synced_block_item(english)])

    admin_client.post(unpublish_url(french))

    assert not is_live(french)


def field_block_definition(response, field_name):
    """The block definition the page editor initialises the ``field_name`` StreamField widget with."""
    soup = BeautifulSoup(response.content, "html.parser")
    widget = soup.find("div", id=field_name, attrs={"data-controller": "w-block"})
    return json.loads(widget["data-w-block-data-value"])


def edit_page_url(freeform_page_factory, index_page):
    return reverse("wagtailadmin_pages:edit", args=[freeform_page_factory().pk])


def add_page_url(freeform_page_factory, index_page):
    return reverse("wagtailadmin_pages:add", args=["cms", "freeformpage2026", index_page.pk])


@pytest.mark.parametrize("field_name", ["upper_content", "content"])
@pytest.mark.parametrize(
    "page_url",
    [
        pytest.param(edit_page_url, id="edit"),
        pytest.param(add_page_url, id="add"),
    ],
)
def test_page_editor_renders_content_fields_as_syncable_stream_blocks(admin_client, field_name, freeform_page_factory, index_page, page_url):
    response = admin_client.get(page_url(freeform_page_factory, index_page))

    assert response.status_code == 200
    definition = field_block_definition(response, field_name)
    assert definition["_type"] == "springfield.cms.SyncableStreamBlock"
    meta = definition["_args"][-1]
    assert meta["syncableTypes"] == ["comparison_table", "cards_list", "section"]


def chooser_modal_html(response):
    return json.loads(response.content)["html"]


def chooser_results_html(response):
    return response.content


def chooser_snippet_names(html):
    soup = BeautifulSoup(html, "html.parser")
    return {collapse_whitespace(link.get_text()) for link in soup.select("a[data-chooser-modal-choice]")}


@pytest.fixture
def mixed_synced_blocks(synced_block_factory):
    return {
        "section": synced_block_factory(section_item(), name="Synced section"),
        "cards_list": synced_block_factory(cards_list_item(), name="Synced cards list"),
        "comparison_table": synced_block_factory(comparison_table_item(), name="Synced comparison table"),
    }


def test_chooser_without_filter_lists_every_type(admin_client, mixed_synced_blocks):
    response = admin_client.get(reverse(CHOOSE_URL_NAME))

    assert chooser_snippet_names(chooser_modal_html(response)) == {snippet.name for snippet in mixed_synced_blocks.values()}


@pytest.mark.parametrize(
    "change_state, is_listed",
    [
        pytest.param(keep_published, True, id="live"),
        pytest.param(save_draft_edit, True, id="live_with_draft"),
        pytest.param(unpublish, False, id="unpublished"),
    ],
)
def test_chooser_lists_only_live_synced_blocks(admin_client, change_state, is_listed, synced_block_factory):
    change_state(synced_block_factory(section_item(), name="Synced section"))
    synced_block_factory(section_item(), name="Never published", publish=False)

    response = admin_client.get(reverse(CHOOSE_URL_NAME))

    assert chooser_snippet_names(chooser_modal_html(response)) == ({"Synced section"} if is_listed else set())


@pytest.mark.parametrize("block_type", ["section", "cards_list", "comparison_table"])
@pytest.mark.parametrize(
    "url_name, extract_html",
    [
        pytest.param(CHOOSE_URL_NAME, chooser_modal_html, id="chooser"),
        pytest.param(CHOOSE_RESULTS_URL_NAME, chooser_results_html, id="results"),
    ],
)
def test_chooser_filtered_by_block_type_lists_only_that_type(admin_client, block_type, extract_html, mixed_synced_blocks, url_name):
    response = admin_client.get(reverse(url_name), {"block_type": block_type})

    assert chooser_snippet_names(extract_html(response)) == {mixed_synced_blocks[block_type].name}


@pytest.mark.parametrize(
    "block_type",
    [
        pytest.param("banner", id="banner"),
        pytest.param("", id="empty"),
    ],
)
def test_chooser_filtered_by_unrecognised_block_type_lists_nothing(admin_client, block_type, mixed_synced_blocks):
    response = admin_client.get(reverse(CHOOSE_URL_NAME), {"block_type": block_type})

    assert response.status_code == 200
    assert chooser_snippet_names(chooser_modal_html(response)) == set()


def chooser_filter_form(html):
    """The action URL and field values of the chooser modal's filter form, as the modal JS submits it."""
    form = BeautifulSoup(html, "html.parser").find("form", attrs={"data-chooser-modal-search": True})
    fields = {field["name"]: field.get("value", "") for field in form.select("input[name]")}
    for select in form.select("select[name]"):
        # A browser submits the first option when none is marked selected.
        option = select.select_one("option[selected]") or select.select_one("option")
        fields[select["name"]] = option["value"]
    return form["action"], fields


@pytest.mark.parametrize("block_type", ["section", "cards_list", "comparison_table"])
def test_filtering_inside_a_filtered_chooser_stays_filtered(admin_client, block_type, mixed_synced_blocks):
    modal = admin_client.get(reverse(CHOOSE_URL_NAME), {"block_type": block_type})
    action, fields = chooser_filter_form(chooser_modal_html(modal))

    # The modal JS appends the form fields to the action's own query string; the test client would replace it.
    query_separator = "&" if "?" in action else "?"
    response = admin_client.get(f"{action}{query_separator}{urlencode({**fields, 'q': mixed_synced_blocks[block_type].name})}")

    assert chooser_snippet_names(chooser_results_html(response)) == {mixed_synced_blocks[block_type].name}
