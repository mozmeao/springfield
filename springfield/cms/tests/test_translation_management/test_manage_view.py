# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from django.urls import reverse

import pytest
from bs4 import Tag
from wagtail.models import Locale
from wagtail_localize.models import Translation

from springfield.cms.tests.test_translation_management.conftest import (
    TranslatedPage,
    create_translated_page,
    create_untracked_page,
    get_locale_row,
    get_manage_url,
    get_or_create_locale,
    get_translation_row,
    parse_html,
)

pytestmark = pytest.mark.django_db

SELECT_ALL_EXCEPT_ALIASES = "Select all except aliases"


def get_badge_texts(row: Tag) -> list[str]:
    return [badge.get_text() for badge in row.select("span.w-status.w-status--label.locale-role-badge")]


def create_translation_without_target(translated_page: TranslatedPage, language_code: str) -> Translation:
    """Adds a syncing Translation of `translated_page.page` whose target page isn't created yet."""
    translation = Translation.objects.create(source=translated_page.source, target_locale=get_or_create_locale(language_code), enabled=True)
    translated_page.translations[language_code] = translation
    return translation


def create_translation(translated_page: TranslatedPage, language_code: str) -> Translation:
    """Adds a syncing Translation of `translated_page.page` with its target saved as a draft page."""
    translation = create_translation_without_target(translated_page, language_code)
    translation.save_target(publish=False)
    return translation


def create_alias_translation(translated_page: TranslatedPage, language_code: str) -> Translation:
    """Adds a syncing Translation of `translated_page.page` with its target created as a Wagtail alias page."""
    translation = create_translation_without_target(translated_page, language_code)
    translated_page.page.copy_for_translation(translation.target_locale, copy_parents=True, alias=True)
    return translation


@pytest.fixture
def page_without_translations(minimal_site) -> TranslatedPage:
    return create_translated_page(minimal_site.root_page, "no-translations", [])


def test_manage_view_renders_rows_and_send_to_smartling_action(admin_client, page_with_translations):
    response = admin_client.get(get_manage_url(page_with_translations.page))

    assert response.status_code == 200
    for translation in page_with_translations.translations.values():
        locale_name = translation.target_locale.get_display_name()
        row_text = get_translation_row(response, translation).get_text()
        assert locale_name in row_text
    page = parse_html(response)
    assert "Send to Smartling" in page.get_text()
    expected_action_url = reverse("wagtail_bulk_action", args=["wagtail_localize", "translation", "send_to_smartling"])
    assert page.select(f'a[href^="{expected_action_url}"]')


@pytest.mark.parametrize(
    "create_en_ca_translation",
    [create_translation, create_alias_translation, create_translation_without_target],
    ids=["translation", "wagtail_alias_page", "target_not_created"],
)
def test_alias_translation_row_shows_fallback_badge(admin_client, create_en_ca_translation, page_without_translations):
    translation = create_en_ca_translation(page_without_translations, "en-CA")

    row = get_translation_row(admin_client.get(get_manage_url(page_without_translations.page)), translation)

    assert get_badge_texts(row) == ["alias → en-US"]
    assert "(alias)" not in row.get_text()


def test_untracked_alias_page_row_shows_fallback_badge(admin_client, page_with_translations):
    create_untracked_page(page_with_translations.page, "es-AR")

    response = admin_client.get(get_manage_url(page_with_translations.page))

    es_ar_row = get_locale_row(response, Locale.objects.get(language_code="es-AR").get_display_name())
    assert get_badge_texts(es_ar_row) == ["alias → es-MX"]


def test_non_alias_locale_row_has_no_badge(admin_client, page_with_translations):
    response = admin_client.get(get_manage_url(page_with_translations.page))

    fr_row = get_translation_row(response, page_with_translations.translations["fr"])
    assert get_badge_texts(fr_row) == []


def test_wagtail_alias_page_in_non_fallback_locale_has_no_alias_suffix(admin_client, page_without_translations):
    translation = create_alias_translation(page_without_translations, "fr")

    row = get_translation_row(admin_client.get(get_manage_url(page_without_translations.page)), translation)

    assert "(alias)" not in row.get_text()
    assert get_badge_texts(row) == []


def test_alias_locale_name_links_to_page_with_title_id(admin_client, page_with_translations):
    translation = page_with_translations.translations["en-CA"]

    row = get_translation_row(admin_client.get(get_manage_url(page_with_translations.page)), translation)

    en_ca_page = translation.get_target_instance()
    locale_link = row.select_one(f"a#translation_{translation.pk}_title")
    assert locale_link["href"] == reverse("wagtailadmin_pages:edit", args=[en_ca_page.pk])


def test_select_all_except_aliases_shown_with_alias_and_non_alias_translations(admin_client, page_with_translations):
    response = admin_client.get(get_manage_url(page_with_translations.page))

    assert SELECT_ALL_EXCEPT_ALIASES in parse_html(response).get_text()


def add_only_alias_translations(translated_page: TranslatedPage) -> None:
    create_translation(translated_page, "en-CA")
    create_translation(translated_page, "en-GB")


def add_only_non_alias_translations(translated_page: TranslatedPage) -> None:
    create_translation(translated_page, "fr")
    create_translation(translated_page, "de")


def add_alias_only_as_untracked_page(translated_page: TranslatedPage) -> None:
    create_translation(translated_page, "fr")
    create_untracked_page(translated_page.page, "es-AR")


def add_wagtail_alias_page_in_non_fallback_locale(translated_page: TranslatedPage) -> None:
    create_alias_translation(translated_page, "fr")
    create_translation(translated_page, "de")


def add_no_translations(translated_page: TranslatedPage) -> None:
    pass


@pytest.mark.parametrize(
    "add_translations",
    [
        add_only_alias_translations,
        add_only_non_alias_translations,
        add_alias_only_as_untracked_page,
        add_wagtail_alias_page_in_non_fallback_locale,
        add_no_translations,
    ],
    ids=lambda add_translations: add_translations.__name__,
)
def test_select_all_except_aliases_not_rendered_without_both_alias_and_non_alias_translations(
    add_translations, admin_client, page_without_translations
):
    add_translations(page_without_translations)

    response = admin_client.get(get_manage_url(page_without_translations.page))

    assert response.status_code == 200
    assert SELECT_ALL_EXCEPT_ALIASES not in parse_html(response).get_text()
