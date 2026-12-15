# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

# The text under a Button Row, at the end of a Tab and under the comparison tables was stored as
# help_text, note and fine_print; it is now supporting_text.

import json
import uuid
from collections.abc import MutableSequence

from django.db import migrations

# Keys renamed inside the value of each block, found by the block's StreamField key.
KEY_RENAMES_BY_BLOCK_TYPE = {
    "button_row": {"help_text": "supporting_text"},
    # Card content stores its Button Row under "buttons", where other blocks keep a plain list.
    "buttons": {"help_text": "supporting_text"},
    "comparison_table": {"fine_print": "supporting_text"},
    "browser_comparison_table": {"fine_print": "supporting_text"},
}
# Keys renamed inside each tab of a Tabs block, whose tabs are ListBlock items.
TAB_KEY_RENAMES = {"note": "supporting_text"}

STREAM_FIELDS_BY_MODEL = {
    ("cms", "HomePage"): ["upper_content", "lower_content"],
    ("cms", "DownloadPage"): ["content"],
    ("cms", "ThanksPage"): ["notification", "content"],
    ("cms", "ArticleDetailPage"): ["hero", "landing_content", "content", "related_articles", "closing_cta"],
    ("cms", "ArticleThemePage"): ["upper_content", "content"],
    ("cms", "FreeFormPage2026"): ["upper_content", "content"],
    ("cms", "WhatsNewPage2026"): ["upper_content", "content"],
    ("cms", "SmartWindowPage"): ["content"],
    ("cms", "SmartWindowExplainerPage"): ["upper_content", "content"],
    ("cms", "RoadmapPage"): ["intro", "content"],
    ("cms", "ContactPage"): ["intro", "form_fields"],
    ("cms", "ReferralHubPage"): ["upper_content", "lower_content", "extra_content"],
    ("cms", "ReferralGetFirefoxPage"): ["upper_content", "lower_content"],
    ("cms", "ShareFirefoxPage"): ["upper_content", "lower_content"],
    ("cms", "SyncedBlockSnippet"): ["content"],
    ("blog", "BlogIndexPage"): ["page_heading", "featured_articles", "featured_topics", "feed_exclusions", "article_sections"],
    ("blog", "BlogTopicPage"): ["page_heading", "featured_articles"],
    ("blog", "BlogArticlePage"): ["hero_video", "content", "bottom_banner", "related_articles"],
}

# wagtail-localize's namespace for TranslationContext.path_id.
TRANSLATION_CONTEXT_PATH_NAMESPACE = uuid.UUID("fcab004a-2b50-11ea-978f-2e728ce88125")


def get_reversed_renames(renames):
    return {block_type: {new: old for old, new in keys.items()} for block_type, keys in renames.items()}


def join_path(path, component):
    if path is None or not component:
        return None
    return f"{path}.{component}"


def rename_keys(value, key_renames, path, renamed_paths):
    """Move each old key to its new name, recording the translation path of each move."""
    changed = False
    for old, new in key_renames.items():
        if old in value and new not in value:
            value[new] = value.pop(old)
            changed = True
            if path is not None:
                renamed_paths.append((f"{path}.{old}", f"{path}.{new}"))
    return changed


def convert_stream(data, path, key_renames_by_block_type, tab_key_renames, renamed_paths):
    """Rename keys throughout the stream data. Returns True when anything changed.

    Paths follow wagtail-localize: a stream or list item contributes its id, a struct child its name.

    A Tab's note moves, and the move's translation path is recorded:

    >>> renamed_paths = []
    >>> tabs = [{"type": "tabs", "id": "tabs-1", "value": {"tabs": [{"type": "item", "id": "tab-1", "value": {"note": "<p>Small</p>"}}]}}]
    >>> convert_stream(tabs, "content", KEY_RENAMES_BY_BLOCK_TYPE, TAB_KEY_RENAMES, renamed_paths)
    True
    >>> tabs[0]["value"]["tabs"][0]["value"]
    {'supporting_text': '<p>Small</p>'}
    >>> renamed_paths
    [('content.tabs-1.tabs.tab-1.note', 'content.tabs-1.tabs.tab-1.supporting_text')]

    So does the note of a tab stored in ListBlock's older format, without an item wrapper:

    >>> tabs = [{"type": "tabs", "id": "tabs-1", "value": {"tabs": [{"tab_name": "One", "note": "<p>Small</p>"}]}}]
    >>> convert_stream(tabs, "content", KEY_RENAMES_BY_BLOCK_TYPE, TAB_KEY_RENAMES, [])
    True
    >>> tabs[0]["value"]["tabs"][0]
    {'tab_name': 'One', 'supporting_text': '<p>Small</p>'}

    And a comparison table's fine print:

    >>> table = [{"type": "comparison_table", "id": "table-1", "value": {"fine_print": "<p>Small</p>"}}]
    >>> convert_stream(table, "content", KEY_RENAMES_BY_BLOCK_TYPE, TAB_KEY_RENAMES, [])
    True
    >>> table[0]["value"]
    {'supporting_text': '<p>Small</p>'}

    A Card stores its Button Row under "buttons", the key other blocks use for a plain list of buttons.
    Only the Button Row's help text moves:

    >>> card_buttons = {"type": "buttons", "id": "card-row", "value": {"buttons": [], "help_text": "<p>Small</p>"}}
    >>> intro_buttons = {"type": "buttons", "id": "intro-buttons", "value": [{"type": "button", "id": "b1", "value": {"help_text": "x"}}]}
    >>> convert_stream([card_buttons, intro_buttons], "content", KEY_RENAMES_BY_BLOCK_TYPE, TAB_KEY_RENAMES, [])
    True
    >>> card_buttons["value"]
    {'buttons': [], 'supporting_text': '<p>Small</p>'}
    >>> intro_buttons["value"][0]["value"]
    {'help_text': 'x'}
    """
    changed = False
    if isinstance(data, dict) and "type" in data and "value" in data:
        item_path = join_path(path, data.get("id"))
        value = data["value"]
        if isinstance(value, dict):
            changed |= rename_keys(value, key_renames_by_block_type.get(data["type"], {}), item_path, renamed_paths)
            if data["type"] == "tabs":
                for tab in value.get("tabs") or []:
                    if not isinstance(tab, dict):
                        continue
                    if isinstance(tab.get("value"), dict):
                        tab_path = join_path(join_path(item_path, "tabs"), tab.get("id"))
                        changed |= rename_keys(tab["value"], tab_key_renames, tab_path, renamed_paths)
                    elif "type" not in tab:
                        # ListBlock's older format stores a tab bare, without an id for a path.
                        changed |= rename_keys(tab, tab_key_renames, None, renamed_paths)
        changed |= convert_stream(value, item_path, key_renames_by_block_type, tab_key_renames, renamed_paths)
    elif isinstance(data, dict):
        for key, child in data.items():
            changed |= convert_stream(child, join_path(path, key), key_renames_by_block_type, tab_key_renames, renamed_paths)
    elif isinstance(data, (list, MutableSequence)):
        for item in data:
            changed |= convert_stream(item, path, key_renames_by_block_type, tab_key_renames, renamed_paths)
    return changed


def get_renamed_path(path, renamed_paths):
    for old, new in renamed_paths:
        if path == old or path.startswith(f"{old}."):
            path = new + path[len(old) :]
    return path


def load_stream(value):
    """Revision and TranslationSource content keep each StreamField as a JSON string."""
    if isinstance(value, str):
        return json.loads(value) if value else [], True
    return value or [], False


def get_stream_fields_by_content_type(apps):
    """Map the content type id of each model to its StreamField names, skipping missing content types."""
    ContentType = apps.get_model("contenttypes", "ContentType")
    fields_by_content_type = {}
    for (app_label, model_name), field_names in STREAM_FIELDS_BY_MODEL.items():
        content_type = ContentType.objects.filter(app_label=app_label, model=model_name.lower()).first()
        if content_type:
            fields_by_content_type[content_type.pk] = field_names
    return fields_by_content_type


def is_page_model(model):
    # Only pages carry editor comments, which are keyed by page id.
    return any(field.name == "url_path" for field in model._meta.get_fields())


def get_page_content_type_ids(apps):
    ContentType = apps.get_model("contenttypes", "ContentType")
    content_type_ids = set()
    for app_label, model_name in STREAM_FIELDS_BY_MODEL:
        content_type = ContentType.objects.filter(app_label=app_label, model=model_name.lower()).first()
        if content_type and is_page_model(apps.get_model(app_label, model_name)):
            content_type_ids.add(content_type.pk)
    return content_type_ids


class Converter:
    def __init__(self, apps, key_renames_by_block_type, tab_key_renames):
        self.apps = apps
        self.key_renames_by_block_type = key_renames_by_block_type
        self.tab_key_renames = tab_key_renames
        self.renamed_paths_by_object = {}
        self.renamed_paths_by_page = {}

    def record(self, renamed_paths, translation_key, page_id):
        """Remember renamed paths for the object's translation contexts and the page's comments."""
        for key, store in ((translation_key, self.renamed_paths_by_object), (page_id, self.renamed_paths_by_page)):
            if key and renamed_paths:
                known = store.setdefault(str(key), [])
                known.extend(renamed for renamed in renamed_paths if renamed not in known)

    def convert_serialized_content(self, content, field_names, renamed_paths):
        changed = False
        for field_name in field_names:
            if not content.get(field_name):
                continue
            stream, is_json = load_stream(content[field_name])
            if convert_stream(stream, field_name, self.key_renames_by_block_type, self.tab_key_renames, renamed_paths):
                content[field_name] = json.dumps(stream) if is_json else stream
                changed = True
        return changed

    def convert_pages(self):
        for (app_label, model_name), field_names in STREAM_FIELDS_BY_MODEL.items():
            model = self.apps.get_model(app_label, model_name)
            # A later migration may drop a field, and this one still runs on later models in tests.
            model_field_names = {field.name for field in model._meta.get_fields()}
            present_fields = [field_name for field_name in field_names if field_name in model_field_names]
            is_page = is_page_model(model)
            for pk in model._base_manager.values_list("pk", flat=True).iterator():
                # Locked so an edit saved while this runs isn't overwritten with the copy read here.
                instance = model._base_manager.select_for_update().get(pk=pk)
                changed_fields = {}
                renamed_paths = []
                for field_name in present_fields:
                    stream_value = getattr(instance, field_name)
                    keys = self.key_renames_by_block_type, self.tab_key_renames
                    if stream_value and convert_stream(stream_value.raw_data, field_name, *keys, renamed_paths):
                        changed_fields[field_name] = stream_value
                self.record(renamed_paths, instance.translation_key, pk if is_page else None)
                if changed_fields:
                    model._base_manager.filter(pk=pk).update(**changed_fields)

    def convert_revisions(self):
        Revision = self.apps.get_model("wagtailcore", "Revision")
        fields_by_content_type = get_stream_fields_by_content_type(self.apps)
        page_content_types = get_page_content_type_ids(self.apps)
        for revision in Revision.objects.filter(content_type_id__in=fields_by_content_type).iterator():
            renamed_paths = []
            try:
                field_names = fields_by_content_type[revision.content_type_id]
                changed = self.convert_serialized_content(revision.content, field_names, renamed_paths)
            except (json.JSONDecodeError, TypeError):
                continue
            # A block that only survives in an old revision still has translations under its old
            # path, so a restored revision needs those contexts renamed too.
            is_page = revision.content_type_id in page_content_types
            self.record(renamed_paths, revision.content.get("translation_key"), revision.object_id if is_page else None)
            for comment in revision.content.get("wagtail_admin_comments") or []:
                new_path = get_renamed_path(comment.get("contentpath", ""), renamed_paths)
                if new_path != comment.get("contentpath", ""):
                    comment["contentpath"] = new_path
                    changed = True
            if changed:
                revision.save(update_fields=["content"])

    def convert_translation_sources(self):
        TranslationSource = self.apps.get_model("wagtail_localize", "TranslationSource")
        fields_by_content_type = get_stream_fields_by_content_type(self.apps)
        sources = TranslationSource.objects.filter(specific_content_type_id__in=fields_by_content_type)
        for pk in sources.values_list("pk", flat=True).iterator():
            source = TranslationSource.objects.select_for_update().get(pk=pk)
            renamed_paths = []
            try:
                content = json.loads(source.content_json)
                field_names = fields_by_content_type[source.specific_content_type_id]
                changed = self.convert_serialized_content(content, field_names, renamed_paths)
            except (json.JSONDecodeError, TypeError):
                continue
            self.record(renamed_paths, source.object_id, None)
            if changed:
                source.content_json = json.dumps(content)
                source.save(update_fields=["content_json"])

    def rename_translation_contexts(self):
        # Updating the rows in place keeps their StringTranslations, so translated pages keep the
        # translations of the renamed fields.
        TranslationContext = self.apps.get_model("wagtail_localize", "TranslationContext")
        for object_id, renamed_paths in self.renamed_paths_by_object.items():
            contexts = list(TranslationContext.objects.filter(object_id=object_id))
            existing_paths = {context.path for context in contexts}
            for context in contexts:
                new_path = get_renamed_path(context.path, renamed_paths)
                if new_path == context.path:
                    continue
                if new_path in existing_paths:
                    raise ValueError(f"TranslationContext {new_path!r} already exists for object {object_id}.")
                context.path = new_path
                context.path_id = uuid.uuid5(TRANSLATION_CONTEXT_PATH_NAMESPACE, new_path)
                context.field_path = ""
                context.save(update_fields=["path", "path_id", "field_path"])

    def rename_comments(self):
        # Editor comments are anchored to the same paths, and Wagtail hides a comment whose path no
        # longer resolves.
        Comment = self.apps.get_model("wagtailcore", "Comment")
        for page_id, renamed_paths in self.renamed_paths_by_page.items():
            for comment in Comment.objects.filter(page_id=page_id):
                new_path = get_renamed_path(comment.contentpath, renamed_paths)
                if new_path != comment.contentpath:
                    Comment.objects.filter(pk=comment.pk).update(contentpath=new_path)

    def run(self):
        self.convert_pages()
        self.convert_revisions()
        self.convert_translation_sources()
        self.rename_translation_contexts()
        self.rename_comments()


def forwards(apps, schema_editor):
    Converter(apps, KEY_RENAMES_BY_BLOCK_TYPE, TAB_KEY_RENAMES).run()


def backwards(apps, schema_editor):
    Converter(apps, get_reversed_renames(KEY_RENAMES_BY_BLOCK_TYPE), {new: old for old, new in TAB_KEY_RENAMES.items()}).run()


class Migration(migrations.Migration):
    dependencies = [
        ("cms", "0178_migrate_icon_positions"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
