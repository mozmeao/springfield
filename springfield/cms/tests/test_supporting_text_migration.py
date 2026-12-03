# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

# Covers the 0175 data migration, which moves help_text, fine_print and Tab note to
# supporting_text. Wagtail ignores a key its block no longer declares, so a miss loses the text.

import json
from importlib import import_module

from django.apps import apps
from django.contrib.auth import get_user_model

import pytest
from wagtail.models import Comment, Locale, Site
from wagtail_localize.models import StringSegment, StringTranslation, TranslationContext, TranslationSource

from springfield.cms.models.pages import FreeFormPage2026
from springfield.cms.tests.factories import FreeFormPage2026Factory

migration = import_module("springfield.cms.migrations.0175_rename_supporting_text_fields")

pytestmark = [pytest.mark.django_db]

SUPPORTING_TEXT_HTML = '<p data-block-key="note1">Not ready yet?</p>'


def button_row(supporting_text_key="supporting_text"):
    value = {"orientation": "horizontal", "spacing": "", "alignment": "", "auto_width_buttons": False, "buttons": []}
    value[supporting_text_key] = SUPPORTING_TEXT_HTML
    return [{"type": "button_row", "id": "row-1", "value": value}]


def as_stored_before_the_rename(text):
    # TranslationSource keeps each StreamField as a JSON string inside its JSON, so the key is escaped there.
    return (
        text.replace('"supporting_text":', '"help_text":')
        .replace('\\"supporting_text\\":', '\\"help_text\\":')
        .replace("upper_content.row-1.supporting_text", "upper_content.row-1.help_text")
    )


def convert(stream):
    migration.convert_stream(stream, "content", migration.KEY_RENAMES_BY_BLOCK_TYPE, migration.TAB_KEY_RENAMES, [])
    return stream


def test_renames_the_tab_note():
    tabs = [{"type": "tabs", "id": "tabs-1", "value": {"tabs": [{"type": "item", "id": "tab-1", "value": {"note": "<p>Small</p>"}}]}}]
    renamed_paths = []

    migration.convert_stream(tabs, "content", migration.KEY_RENAMES_BY_BLOCK_TYPE, migration.TAB_KEY_RENAMES, renamed_paths)

    assert tabs[0]["value"]["tabs"][0]["value"] == {"supporting_text": "<p>Small</p>"}
    assert renamed_paths == [("content.tabs-1.tabs.tab-1.note", "content.tabs-1.tabs.tab-1.supporting_text")]


def test_renames_the_comparison_table_fine_print():
    table = [{"type": "comparison_table", "id": "table-1", "value": {"fine_print": "<p>Small</p>"}}]

    assert convert(table)[0]["value"] == {"supporting_text": "<p>Small</p>"}


def test_renames_a_card_button_row_but_not_a_plain_buttons_list():
    card_buttons = {"type": "buttons", "id": "card-row", "value": {"buttons": [], "help_text": "<p>Small</p>"}}
    intro_buttons = {"type": "buttons", "id": "intro-buttons", "value": [{"type": "button", "id": "b1", "value": {"help_text": "x"}}]}

    convert([card_buttons, intro_buttons])

    assert card_buttons["value"]["supporting_text"] == "<p>Small</p>"
    assert intro_buttons["value"][0]["value"] == {"help_text": "x"}


class TestRenameOnStoredContent:
    """The page, its TranslationSource and its contexts are built with today's names, then put
    back to the names the code used before the rename, as production data will be."""

    @pytest.fixture
    def page(self):
        page = FreeFormPage2026Factory(parent=Site.objects.get(is_default_site=True).root_page)
        FreeFormPage2026.objects.filter(pk=page.pk).update(upper_content=button_row())
        page.refresh_from_db()
        return page

    @pytest.fixture
    def source(self, page):
        source, _ = TranslationSource.get_or_create_from_instance(page)
        FreeFormPage2026.objects.filter(pk=page.pk).update(upper_content=button_row("help_text"))
        TranslationSource.objects.filter(pk=source.pk).update(content_json=as_stored_before_the_rename(source.content_json))
        for context in TranslationContext.objects.filter(object_id=source.object_id):
            context.path = as_stored_before_the_rename(context.path)
            context.path_id = TranslationContext._get_path_id(context.path)
            context.field_path = ""
            context.save()
        source.refresh_from_db()
        page.refresh_from_db()
        return source

    def stored_value(self, page):
        page.refresh_from_db()
        return list(page.upper_content.raw_data)[0]["value"]

    def test_renames_the_stored_key(self, page, source):
        migration.forwards(apps, None)

        assert self.stored_value(page)["supporting_text"] == SUPPORTING_TEXT_HTML

    def test_converts_a_draft_revision(self, page, source):
        revision = page.save_revision()
        revision.content["upper_content"] = json.dumps(button_row("help_text"))
        revision.save(update_fields=["content"])

        migration.forwards(apps, None)

        revision.refresh_from_db()
        assert json.loads(revision.content["upper_content"])[0]["value"]["supporting_text"] == SUPPORTING_TEXT_HTML

    def test_keeps_the_translation_of_a_renamed_field(self, page, source):
        context = TranslationContext.objects.get(object_id=source.object_id, path="upper_content.row-1.help_text")
        string = StringSegment.objects.get(source=source, context=context).string
        french, _ = Locale.objects.get_or_create(language_code="fr")
        StringTranslation.objects.create(translation_of=string, locale=french, context=context, data="Pas encore prêt ?")

        migration.forwards(apps, None)

        context.refresh_from_db()
        assert context.path == "upper_content.row-1.supporting_text"
        assert StringTranslation.objects.get(translation_of=string, locale=french).context_id == context.pk
        source.refresh_from_db()
        stored_row = json.loads(json.loads(source.content_json)["upper_content"])[0]["value"]
        assert stored_row["supporting_text"] == SUPPORTING_TEXT_HTML

        # A later sync re-extracts segments from the renamed page and must reuse the same context.
        source.update_from_db()
        segment = StringSegment.objects.get(source=source, context__path="upper_content.row-1.supporting_text")
        assert segment.context_id == context.pk
        assert StringTranslation.objects.get(translation_of=segment.string, locale=french, context=segment.context).data == "Pas encore prêt ?"

    def test_a_second_run_changes_nothing(self, page, source):
        migration.forwards(apps, None)
        migration.forwards(apps, None)

        assert self.stored_value(page)["supporting_text"] == SUPPORTING_TEXT_HTML

    def test_reverse_restores_the_key_and_the_context_path(self, page, source):
        migration.forwards(apps, None)

        migration.backwards(apps, None)

        assert self.stored_value(page)["help_text"] == SUPPORTING_TEXT_HTML
        assert TranslationContext.objects.filter(object_id=source.object_id, path="upper_content.row-1.help_text").exists()

    def test_renames_the_context_of_a_block_that_only_a_revision_still_has(self, page, source):
        revision = page.save_revision()
        removed_row = button_row("help_text")[0]
        removed_row["id"] = "row-9"
        revision.content["upper_content"] = json.dumps([removed_row])
        revision.save(update_fields=["content"])
        context = TranslationContext.objects.create(object_id=source.object_id, path="upper_content.row-9.help_text")

        migration.forwards(apps, None)

        context.refresh_from_db()
        assert context.path == "upper_content.row-9.supporting_text"

    def test_renames_comment_anchors(self, page, source):
        user = get_user_model().objects.create(username="editor")
        comment = Comment.objects.create(page=page, user=user, text="Shorter?", contentpath="upper_content.row-1.help_text")
        revision = page.save_revision()
        revision.content["wagtail_admin_comments"] = [{"text": "Shorter?", "contentpath": "upper_content.row-1.help_text"}]
        revision.save(update_fields=["content"])

        migration.forwards(apps, None)

        comment.refresh_from_db()
        assert comment.contentpath == "upper_content.row-1.supporting_text"
        revision.refresh_from_db()
        assert revision.content["wagtail_admin_comments"][0]["contentpath"] == "upper_content.row-1.supporting_text"


def test_renames_a_tab_stored_without_an_item_wrapper():
    tabs = [{"type": "tabs", "id": "tabs-1", "value": {"tabs": [{"tab_name": "One", "note": "<p>Small</p>"}]}}]

    convert(tabs)

    assert tabs[0]["value"]["tabs"][0] == {"tab_name": "One", "supporting_text": "<p>Small</p>"}
