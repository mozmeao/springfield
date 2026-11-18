# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

# Covers the 0174 data migration, which stores icon positions as before/after instead of
# left/right. A value it misses renders no icon, since the components only match before/after.

import json
from importlib import import_module

from django.apps import apps
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

import pytest
from wagtail.models import Locale, Site
from wagtail_localize.models import TranslationSource

from springfield.cms.models.pages import FreeFormPage2026
from springfield.cms.models.snippets import NavigationSnippet
from springfield.cms.tests.factories import FreeFormPage2026Factory

migration = import_module("springfield.cms.migrations.0174_migrate_icon_positions")

pytestmark = [pytest.mark.django_db]


def button(icon_position, button_id="btn-1"):
    return {
        "type": "button",
        "id": button_id,
        "value": {
            "settings": {"theme": "", "size": "", "icon": "forward", "icon_position": icon_position, "analytics_id": ""},
            "pretranslated_label": None,
            "custom_label": "Go",
            "link": {
                "link_to": "custom_url",
                "page": None,
                "file": None,
                "custom_url": "https://www.firefox.com/",
                "anchor": "",
                "email": "",
                "phone": "",
                "new_window": False,
                "relative_url": "",
            },
        },
    }


def button_row(*buttons):
    value = {"orientation": "horizontal", "spacing": "", "alignment": "", "auto_width_buttons": False, "buttons": list(buttons), "help_text": ""}
    return [{"type": "button_row", "id": "row-1", "value": value}]


def icon_positions(data):
    found = []
    if isinstance(data, dict):
        if "icon_position" in data:
            found.append(data["icon_position"])
        for child in data.values():
            found.extend(icon_positions(child))
    elif isinstance(data, list):
        for child in data:
            found.extend(icon_positions(child))
    return found


@pytest.fixture
def page():
    page = FreeFormPage2026Factory(parent=Site.objects.get(is_default_site=True).root_page)
    # Written straight to the column, as the code before this change stored it.
    FreeFormPage2026.objects.filter(pk=page.pk).update(upper_content=button_row(button("left")))
    page.refresh_from_db()
    return page


def stored_icon_positions(page):
    page.refresh_from_db()
    return icon_positions(list(page.upper_content.raw_data))


def test_converts_the_live_page(page):
    migration.forwards(apps, None)

    assert stored_icon_positions(page) == ["before"]


def test_converts_a_translated_page(page):
    french, _ = Locale.objects.get_or_create(language_code="fr")
    translated_page = page.copy_for_translation(french, copy_parents=True)
    FreeFormPage2026.objects.filter(pk=translated_page.pk).update(upper_content=button_row(button("right")))

    migration.forwards(apps, None)

    assert stored_icon_positions(translated_page) == ["after"]


def test_converts_a_draft_revision(page):
    revision = page.save_revision()
    revision.content["upper_content"] = json.dumps(button_row(button("right")))
    revision.save(update_fields=["content"])

    migration.forwards(apps, None)

    revision.refresh_from_db()
    assert icon_positions(json.loads(revision.content["upper_content"])) == ["after"]


def test_converts_the_translation_source(page):
    source, _ = TranslationSource.get_or_create_from_instance(page)

    migration.forwards(apps, None)

    source.refresh_from_db()
    assert icon_positions(json.loads(json.loads(source.content_json)["upper_content"])) == ["before"]


def historical_apps():
    """The models as the migration sees them, before any later migration changes them."""
    return MigrationExecutor(connection).loader.project_state(("cms", "0174_migrate_icon_positions")).apps


def test_converts_links_inside_navigation_folders():
    folder = {
        "type": "folder",
        "id": "folder-1",
        "value": {
            "custom_label": "Products",
            "sub_items": [
                {
                    "type": "item",
                    "id": "column-1",
                    "value": [{"type": "link", "id": "link-1", "value": {"icon": "forward", "icon_position": "right", "has_button_style": False}}],
                }
            ],
        },
    }
    snippet = NavigationSnippet.objects.create(locale=Locale.get_default(), name="Nav", items=[])
    NavigationSnippet.objects.filter(pk=snippet.pk).update(items=[folder])

    migration.forwards(historical_apps(), None)

    snippet.refresh_from_db()
    assert icon_positions(list(snippet.items.raw_data)) == ["after"]


def test_converts_the_roadmap_secondary_button():
    item = {"title": "Sync", "secondary_button_icon": "forward", "secondary_button_icon_position": "right", "tags": []}

    migration.convert_icon_positions(item, migration.NEW_ICON_POSITIONS)

    assert item["secondary_button_icon_position"] == "after"


def test_a_second_run_changes_nothing(page):
    migration.forwards(apps, None)
    migration.forwards(apps, None)

    assert stored_icon_positions(page) == ["before"]


def test_reverse_restores_left_and_right(page):
    migration.forwards(apps, None)

    migration.backwards(apps, None)

    assert stored_icon_positions(page) == ["left"]


def test_reverse_leaves_tags_alone():
    tags = [{"type": "item", "id": "tag-1", "value": {"title": "New", "icon": "lock", "icon_position": "after", "color": "purple"}}]

    migration.convert_icon_positions(tags, migration.OLD_ICON_POSITIONS)

    assert tags[0]["value"]["icon_position"] == "after"


def test_reverse_leaves_a_tag_without_a_stored_color_alone():
    tag = {"type": "item", "id": "tag-2", "value": {"title": "New", "icon": "lock", "icon_position": "after"}}

    migration.convert_icon_positions([tag], migration.OLD_ICON_POSITIONS)

    assert tag["value"]["icon_position"] == "after"
