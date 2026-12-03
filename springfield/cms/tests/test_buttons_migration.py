# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

# Covers the 0176 data migration, which moves Section, Showcase and Card Gallery's cta to buttons,
# and copies the navigation's cta_button to its new buttons field.

import json
from importlib import import_module

from django.apps import apps

import pytest
from wagtail.models import Locale
from wagtail_localize.models import String, StringSegment, StringTranslation, TranslationContext, TranslationSource
from wagtail_localize.strings import StringValue

from springfield.cms.models.snippets import NavigationSnippet

icon_migration = import_module("springfield.cms.migrations.0174_migrate_icon_positions")
supporting_text_migration = import_module("springfield.cms.migrations.0175_rename_supporting_text_fields")
migration = import_module("springfield.cms.migrations.0176_rename_cta_fields_to_buttons")


def button(icon_position="after"):
    return {"type": "button", "id": "btn-1", "value": {"settings": {"icon_position": icon_position}, "custom_label": "Go"}}


def section_with_cta(icon_position="after"):
    return [{"type": "section", "id": "section-1", "value": {"heading": {}, "content": [], "cta": [button(icon_position)], "settings": {}}}]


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


def test_section_cta_is_renamed_to_buttons_with_its_translation_path():
    stream = section_with_cta()
    renamed_paths = []

    migration.convert_stream(stream, "content", migration.KEY_RENAMES_BY_BLOCK_TYPE, migration.TAB_KEY_RENAMES, renamed_paths)

    assert stream[0]["value"]["buttons"][0]["value"]["custom_label"] == "Go"
    assert renamed_paths == [("content.section-1.cta", "content.section-1.buttons")]


def test_reverse_renames_put_the_section_buttons_back_under_cta():
    stream = section_with_cta()
    migration.convert_stream(stream, "content", migration.KEY_RENAMES_BY_BLOCK_TYPE, {}, [])

    migration.convert_stream(stream, "content", migration.reversed_renames(migration.KEY_RENAMES_BY_BLOCK_TYPE), {}, [])

    assert stream[0]["value"]["cta"][0]["value"]["custom_label"] == "Go"


def test_full_rollback_restores_icon_positions_under_the_old_section_key():
    stream = section_with_cta(icon_position="left")
    icon_migration.convert_icon_positions(stream, icon_migration.NEW_ICON_POSITIONS)
    migration.convert_stream(stream, "content", migration.KEY_RENAMES_BY_BLOCK_TYPE, {}, [])

    migration.convert_stream(stream, "content", migration.reversed_renames(migration.KEY_RENAMES_BY_BLOCK_TYPE), {}, [])
    icon_migration.convert_icon_positions(stream, icon_migration.OLD_ICON_POSITIONS)

    assert icon_positions(stream[0]["value"]["cta"]) == ["left"]


@pytest.mark.django_db
class TestNavigationButtonsCopy:
    @pytest.fixture
    def snippet(self):
        snippet = NavigationSnippet.objects.create(locale=Locale.get_default(), name="Nav", items=[])
        # Written straight to the column, as the code before this change stored it.
        NavigationSnippet.objects.filter(pk=snippet.pk).update(cta_button=[{"type": "button", "id": "nav-1", "value": [button()]}])
        snippet.refresh_from_db()
        return snippet

    def test_copies_cta_button_to_buttons_and_keeps_cta_button(self, snippet):
        migration.forwards(apps, None)

        snippet.refresh_from_db()
        assert list(snippet.buttons.raw_data) == list(snippet.cta_button.raw_data)
        assert icon_positions(list(snippet.buttons.raw_data)) == ["after"]

    def test_copies_the_field_in_a_draft_revision(self, snippet):
        revision = snippet.save_revision()
        revision.content.pop("buttons", None)
        revision.save(update_fields=["content"])

        migration.forwards(apps, None)

        revision.refresh_from_db()
        assert revision.content["buttons"] == revision.content["cta_button"]

    def test_copies_the_field_in_the_translation_source(self, snippet):
        source, _ = TranslationSource.get_or_create_from_instance(snippet)
        content = json.loads(source.content_json)
        content.pop("buttons", None)
        TranslationSource.objects.filter(pk=source.pk).update(content_json=json.dumps(content))

        migration.forwards(apps, None)

        source.refresh_from_db()
        content = json.loads(source.content_json)
        assert content["buttons"] == content["cta_button"]

    def old_field_context(self, snippet, translated_text="Aller"):
        """A context, segment and French translation for the button label, as made before the migration."""
        source, _ = TranslationSource.get_or_create_from_instance(snippet)
        context = TranslationContext.objects.create(object_id=snippet.translation_key, path="cta_button.nav-1.btn-1.custom_label")
        string = String.from_value(Locale.get_default(), StringValue.from_plaintext("Go"))
        StringSegment.objects.create(source=source, context=context, string=string, order=0, attrs="{}")
        french, _ = Locale.objects.get_or_create(language_code="fr")
        StringTranslation.objects.create(translation_of=string, locale=french, context=context, data=translated_text)
        return context, string, french

    def test_moves_translation_contexts_to_the_new_field(self, snippet):
        context, string, french = self.old_field_context(snippet)

        migration.forwards(apps, None)

        context.refresh_from_db()
        assert context.path == "buttons.nav-1.btn-1.custom_label"
        assert StringSegment.objects.get(string=string).context_id == context.pk
        assert StringTranslation.objects.get(translation_of=string, locale=french).context_id == context.pk

    def test_reverse_moves_translation_contexts_back(self, snippet):
        context, string, french = self.old_field_context(snippet)
        migration.forwards(apps, None)

        migration.backwards(apps, None)

        context.refresh_from_db()
        assert context.path == "cta_button.nav-1.btn-1.custom_label"
        assert StringSegment.objects.get(string=string).context_id == context.pk

    def test_reverse_merges_into_a_context_the_old_field_already_has_again(self, snippet):
        context, string, french = self.old_field_context(snippet, translated_text="Aller (new)")
        migration.forwards(apps, None)
        # A sync on the previous release during the deploy recreates a context under the old path.
        recreated = TranslationContext.objects.create(object_id=snippet.translation_key, path="cta_button.nav-1.btn-1.custom_label")
        StringTranslation.objects.create(translation_of=string, locale=french, context=recreated, data="Aller (old)")

        migration.backwards(apps, None)

        assert not TranslationContext.objects.filter(pk=context.pk).exists()
        assert StringSegment.objects.get(string=string).context_id == recreated.pk
        assert StringTranslation.objects.get(translation_of=string, locale=french, context=recreated).data == "Aller (new)"

    def test_reverse_keeps_a_cleared_button_cleared(self, snippet):
        migration.forwards(apps, None)
        NavigationSnippet.objects.filter(pk=snippet.pk).update(buttons=[])

        migration.backwards(apps, None)

        snippet.refresh_from_db()
        assert list(snippet.cta_button.raw_data) == []

    def test_reverse_copies_edits_back_to_cta_button(self, snippet):
        migration.forwards(apps, None)
        NavigationSnippet.objects.filter(pk=snippet.pk).update(buttons=[{"type": "button", "id": "nav-2", "value": [button("before")]}])

        migration.backwards(apps, None)

        snippet.refresh_from_db()
        assert list(snippet.cta_button.raw_data)[0]["id"] == "nav-2"

    def test_full_rollback_restores_icon_positions_in_cta_button(self, snippet):
        NavigationSnippet.objects.filter(pk=snippet.pk).update(cta_button=[{"type": "button", "id": "nav-1", "value": [button("right")]}])
        for step in (icon_migration, supporting_text_migration, migration):
            step.forwards(apps, None)

        for step in (migration, supporting_text_migration, icon_migration):
            step.backwards(apps, None)

        snippet.refresh_from_db()
        assert icon_positions(list(snippet.cta_button.raw_data)) == ["right"]
