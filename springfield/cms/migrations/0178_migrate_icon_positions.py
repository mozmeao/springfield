# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

# Buttons, nav links and the Roadmap button stored their icon position as "left"/"right";
# they now store "before"/"after", which tags already used.

import json
from collections.abc import MutableSequence

from django.db import migrations

ICON_POSITION_KEYS = ("icon_position", "secondary_button_icon_position")
NEW_ICON_POSITIONS = {"left": "before", "right": "after"}
OLD_ICON_POSITIONS = {new: old for old, new in NEW_ICON_POSITIONS.items()}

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
    ("cms", "BannerSnippet"): ["buttons"],
    ("cms", "SyncedBlockSnippet"): ["content"],
    ("cms", "PencilBannerSnippet"): ["settings"],
    ("cms", "NavigationSnippet"): ["items", "logo_link", "cta_button"],
    ("blog", "BlogIndexPage"): ["page_heading", "featured_articles", "featured_topics", "feed_exclusions", "article_sections"],
    ("blog", "BlogTopicPage"): ["page_heading", "featured_articles"],
    ("blog", "BlogArticlePage"): ["hero_video", "content", "bottom_banner", "related_articles"],
}


def is_tag(value):
    # Tags have always stored before/after, so a reverse run must leave them alone. TagBlock is the
    # only block with both a title and an icon_position; its color can be missing from stored JSON.
    return "title" in value


def convert_icon_positions(data, positions):
    """Rewrite every icon position found in the stream data. Returns True when anything changed.

    Positions are found at any depth, under any key:

    >>> section = {"type": "section", "value": {"cta": [{"type": "button", "value": {"settings": {"icon_position": "left"}}}]}}
    >>> convert_icon_positions(section, NEW_ICON_POSITIONS)
    True
    >>> section["value"]["cta"][0]["value"]["settings"]
    {'icon_position': 'before'}

    The Roadmap's secondary button converts both ways, although its item has a title like a tag:

    >>> item = {"title": "Sync", "secondary_button_icon": "forward", "secondary_button_icon_position": "right", "tags": ["privacy"]}
    >>> convert_icon_positions(item, NEW_ICON_POSITIONS)
    True
    >>> item["secondary_button_icon_position"]
    'after'
    >>> convert_icon_positions(item, OLD_ICON_POSITIONS)
    True
    >>> item["secondary_button_icon_position"], item["tags"]
    ('right', ['privacy'])

    A reverse run leaves tags alone, including a tag stored without a color:

    >>> tags = [
    ...     {"type": "item", "id": "tag-1", "value": {"title": "New", "icon": "lock", "icon_position": "after", "color": "purple"}},
    ...     {"type": "item", "id": "tag-2", "value": {"title": "New", "icon": "lock", "icon_position": "after"}},
    ... ]
    >>> convert_icon_positions(tags, OLD_ICON_POSITIONS)
    False
    >>> [tag["value"]["icon_position"] for tag in tags]
    ['after', 'after']
    """
    changed = False
    if isinstance(data, dict):
        for key in ICON_POSITION_KEYS:
            if key == "icon_position" and is_tag(data):
                continue
            if data.get(key) in positions:
                data[key] = positions[data[key]]
                changed = True
        for value in data.values():
            changed |= convert_icon_positions(value, positions)
    elif isinstance(data, (list, MutableSequence)):
        for item in data:
            changed |= convert_icon_positions(item, positions)
    return changed


def load_stream(value):
    """Revision and TranslationSource content keep each StreamField as a JSON string."""
    if isinstance(value, str):
        return json.loads(value) if value else [], True
    return value or [], False


def convert_serialized_content(content, field_names, positions):
    changed = False
    for field_name in field_names:
        if not content.get(field_name):
            continue
        stream, is_json = load_stream(content[field_name])
        if convert_icon_positions(stream, positions):
            content[field_name] = json.dumps(stream) if is_json else stream
            changed = True
    return changed


def get_stream_fields_by_content_type(apps):
    """Map the content type id of each model to its StreamField names, skipping missing content types."""
    ContentType = apps.get_model("contenttypes", "ContentType")
    fields_by_content_type = {}
    for (app_label, model_name), field_names in STREAM_FIELDS_BY_MODEL.items():
        content_type = ContentType.objects.filter(app_label=app_label, model=model_name.lower()).first()
        if content_type:
            fields_by_content_type[content_type.pk] = field_names
    return fields_by_content_type


def convert_pages(apps, positions):
    for (app_label, model_name), field_names in STREAM_FIELDS_BY_MODEL.items():
        model = apps.get_model(app_label, model_name)
        # A later migration may drop a field, and this one still runs on later models in tests.
        present_fields = [field_name for field_name in field_names if field_name in {field.name for field in model._meta.get_fields()}]
        for pk in model._base_manager.values_list("pk", flat=True).iterator():
            # Locked so an edit saved while this runs isn't overwritten with the copy read here.
            instance = model._base_manager.select_for_update().get(pk=pk)
            changed_fields = {}
            for field_name in present_fields:
                stream_value = getattr(instance, field_name)
                if stream_value and convert_icon_positions(stream_value.raw_data, positions):
                    changed_fields[field_name] = stream_value
            if changed_fields:
                model._base_manager.filter(pk=instance.pk).update(**changed_fields)


def convert_revisions(apps, positions):
    Revision = apps.get_model("wagtailcore", "Revision")
    fields_by_content_type = get_stream_fields_by_content_type(apps)
    for revision in Revision.objects.filter(content_type_id__in=fields_by_content_type).iterator():
        try:
            changed = convert_serialized_content(revision.content, fields_by_content_type[revision.content_type_id], positions)
        except (json.JSONDecodeError, TypeError):
            continue
        if changed:
            revision.save(update_fields=["content"])


def convert_translation_sources(apps, positions):
    # Translations are built from the source's stored copy, so it has to match the live page.
    TranslationSource = apps.get_model("wagtail_localize", "TranslationSource")
    fields_by_content_type = get_stream_fields_by_content_type(apps)
    sources = TranslationSource.objects.filter(specific_content_type_id__in=fields_by_content_type)
    for pk in sources.values_list("pk", flat=True).iterator():
        source = TranslationSource.objects.select_for_update().get(pk=pk)
        try:
            content = json.loads(source.content_json)
            changed = convert_serialized_content(content, fields_by_content_type[source.specific_content_type_id], positions)
        except (json.JSONDecodeError, TypeError):
            continue
        if changed:
            source.content_json = json.dumps(content)
            source.save(update_fields=["content_json"])


def convert_everything(apps, positions):
    convert_pages(apps, positions)
    convert_revisions(apps, positions)
    convert_translation_sources(apps, positions)


def forwards(apps, schema_editor):
    convert_everything(apps, NEW_ICON_POSITIONS)


def backwards(apps, schema_editor):
    convert_everything(apps, OLD_ICON_POSITIONS)


class Migration(migrations.Migration):
    dependencies = [
        ("cms", "0177_synced_block_snippet_block_type"),
        ("blog", "0008_link_blog_topic_translations"),
        ("wagtailcore", "0098_apitoken"),
        ("wagtail_localize", "0016_rename_page_revision_translationlog_revision"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
