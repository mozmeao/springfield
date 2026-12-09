# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from django.urls import reverse

import pytest
from wagtail.models import Locale
from wagtail_localize.models import Translation

from springfield.cms.tests.test_translation_management.conftest import (
    add_untracked_page,
    build_translated_page,
    get_or_create_locale,
    locale_row,
    parse,
    table_row,
)

pytestmark = pytest.mark.django_db

SELECT_ALL_EXCEPT_ALIASES = "Select all except aliases"


def get_badges(row):
    return [badge.get_text() for badge in row.select("span.w-status.w-status--label.locale-role-badge")]


def add_translation(translated, language_code, target="page"):
    """Adds a syncing Translation of `translated.page`, with its target saved as a draft page,
    created as a Wagtail alias page ("alias"), or not created yet ("none")."""
    locale = get_or_create_locale(language_code)
    translation = Translation.objects.create(source=translated.source, target_locale=locale, enabled=True)
    {
        "page": lambda: translation.save_target(publish=False),
        "alias": lambda: translated.page.copy_for_translation(locale, copy_parents=True, alias=True),
        "none": lambda: None,
    }[target]()
    translated.translations[language_code] = translation
    return translation


@pytest.fixture
def page_without_translations(minimal_site):
    return build_translated_page(minimal_site.root_page, "no-translations", [])


def test_manage_view_renders_rows_and_send_to_smartling_action(admin_client, manage_url, page_with_translations):
    response = admin_client.get(manage_url(page_with_translations.page))

    assert response.status_code == 200
    for translation in page_with_translations.translations.values():
        assert translation.target_locale.get_display_name() in table_row(response, translation).get_text()
    page = parse(response)
    assert "Send to Smartling" in page.get_text()
    expected_action_url = reverse("wagtail_bulk_action", args=["wagtail_localize", "translation", "send_to_smartling"])
    assert page.select(f'a[href^="{expected_action_url}"]')


@pytest.mark.parametrize("target", ["page", "alias", "none"], ids=["translation", "wagtail_alias_page", "target_not_created"])
def test_alias_translation_row_shows_fallback_badge(admin_client, manage_url, page_without_translations, target):
    translation = add_translation(page_without_translations, "en-CA", target=target)

    row = table_row(admin_client.get(manage_url(page_without_translations.page)), translation)

    assert get_badges(row) == ["alias → en-US"]
    assert "(alias)" not in row.get_text()


def test_untracked_alias_page_row_shows_fallback_badge(admin_client, manage_url, page_with_translations):
    add_untracked_page(page_with_translations.page, "es-AR")

    response = admin_client.get(manage_url(page_with_translations.page))

    es_ar_row = locale_row(response, Locale.objects.get(language_code="es-AR").get_display_name())
    assert get_badges(es_ar_row) == ["alias → es-MX"]


def test_non_alias_locale_row_has_no_badge(admin_client, manage_url, page_with_translations):
    response = admin_client.get(manage_url(page_with_translations.page))

    fr_row = table_row(response, page_with_translations.translations["fr"])
    assert get_badges(fr_row) == []


def test_wagtail_alias_page_in_non_fallback_locale_has_no_alias_suffix(admin_client, manage_url, page_without_translations):
    translation = add_translation(page_without_translations, "fr", target="alias")

    row = table_row(admin_client.get(manage_url(page_without_translations.page)), translation)

    assert "(alias)" not in row.get_text()
    assert get_badges(row) == []


def test_alias_locale_name_links_to_page_with_title_id(admin_client, manage_url, page_with_translations):
    translation = page_with_translations.translations["en-CA"]

    row = table_row(admin_client.get(manage_url(page_with_translations.page)), translation)

    en_ca_page = translation.get_target_instance()
    locale_link = row.select_one(f"a#translation_{translation.pk}_title")
    assert locale_link["href"] == reverse("wagtailadmin_pages:edit", args=[en_ca_page.pk])


def test_select_all_except_aliases_shown_with_alias_and_non_alias_translations(admin_client, manage_url, page_with_translations):
    response = admin_client.get(manage_url(page_with_translations.page))

    assert SELECT_ALL_EXCEPT_ALIASES in parse(response).get_text()


def only_alias_translations(translated):
    add_translation(translated, "en-CA")
    add_translation(translated, "en-GB")


def no_alias_translations(translated):
    add_translation(translated, "fr")
    add_translation(translated, "de")


def alias_only_as_untracked_page(translated):
    add_translation(translated, "fr")
    add_untracked_page(translated.page, "es-AR")


def wagtail_alias_page_in_non_fallback_locale(translated):
    add_translation(translated, "fr", target="alias")
    add_translation(translated, "de")


def no_translations(translated):
    pass


@pytest.mark.parametrize(
    "add_rows",
    [only_alias_translations, no_alias_translations, alias_only_as_untracked_page, wagtail_alias_page_in_non_fallback_locale, no_translations],
    ids=lambda add_rows: add_rows.__name__,
)
def test_select_all_except_aliases_not_rendered_without_both_alias_and_non_alias_translations(
    add_rows, admin_client, manage_url, page_without_translations
):
    add_rows(page_without_translations)

    response = admin_client.get(manage_url(page_without_translations.page))

    assert response.status_code == 200
    assert SELECT_ALL_EXCEPT_ALIASES not in parse(response).get_text()
