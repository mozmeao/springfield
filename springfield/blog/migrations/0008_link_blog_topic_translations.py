# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
Links French and German blog topics to the en-US topic with the same slug.

They were created directly in each locale, so they don't share the en-US topic's
translation_key and wagtail-localize has no TranslationSource for them. This gives
them the en-US translation_key, then creates the TranslationSource, an enabled
Translation per locale and the name's StringTranslation, so "Sync translated
snippets" works. Topics with a known translation get that name; the others keep
the name they have.
"""

from django.db import migrations

from wagtail_localize.models import StringSegment, StringTranslation, Translation, TranslationSource

from springfield.blog.models.snippets import BlogTopic

SOURCE_LANGUAGE_CODE = "en-US"
TARGET_LANGUAGE_CODES = ["fr", "de"]

# French and German names. French Privacy & security uses the name from the French edition
# of blog.mozilla.org; Extensions and Features match the site's navigation strings.
TRANSLATED_NAMES = {
    ("ai", "fr"): "IA",
    ("ai", "de"): "KI",
    ("community-culture", "fr"): "Communauté et culture",
    ("community-culture", "de"): "Community und Kultur",
    ("extensions", "fr"): "Extensions",
    ("extensions", "de"): "Erweiterungen",
    ("features", "fr"): "Fonctionnalités",
    ("features", "de"): "Funktionen",
    ("news", "fr"): "Actualités",
    ("news", "de"): "Neuigkeiten",
    ("privacy-security", "fr"): "Confidentialité et sécurité",
    ("privacy-security", "de"): "Datenschutz und Sicherheit",
    ("tips-and-tricks", "fr"): "Trucs et astuces",
    ("tips-and-tricks", "de"): "Tipps und Tricks",
}


def link_blog_topic_translations(apps, schema_editor):
    HistoricalBlogTopic = apps.get_model("blog", "BlogTopic")

    source_topics_by_slug = {topic.slug: topic for topic in HistoricalBlogTopic.objects.filter(locale__language_code=SOURCE_LANGUAGE_CODE)}
    target_topics = HistoricalBlogTopic.objects.filter(
        locale__language_code__in=TARGET_LANGUAGE_CODES, slug__in=source_topics_by_slug
    ).select_related("locale")

    linked_target_ids_by_source_id = {}
    for target_topic in target_topics:
        source_topic = source_topics_by_slug[target_topic.slug]
        if target_topic.translation_key != source_topic.translation_key:
            # Another topic in this locale already carries the en-US key; re-keying would break uniqueness.
            if HistoricalBlogTopic.objects.filter(translation_key=source_topic.translation_key, locale_id=target_topic.locale_id).exists():
                print(f"\n  Skipping {target_topic.slug} ({target_topic.locale_id}): another topic in its locale is already linked")
                continue
            target_topic.translation_key = source_topic.translation_key
        target_topic.name = TRANSLATED_NAMES.get((target_topic.slug, target_topic.locale.language_code), target_topic.name)
        target_topic.save(update_fields=["translation_key", "name"])
        linked_target_ids_by_source_id.setdefault(source_topic.pk, []).append(target_topic.pk)

    # wagtail-localize needs the real model to extract segments. Only reached when
    # topics exist, so a fresh database never queries the current schema.
    for source_id, target_ids in linked_target_ids_by_source_id.items():
        translation_source, _ = TranslationSource.get_or_create_from_instance(BlogTopic.objects.get(pk=source_id))
        source_segments = StringSegment.objects.filter(source=translation_source).select_related("string", "context")
        for target_topic in BlogTopic.objects.filter(pk__in=target_ids).select_related("locale"):
            translation, _ = Translation.objects.update_or_create(
                source=translation_source, target_locale=target_topic.locale, defaults={"enabled": True}
            )
            for segment in source_segments:
                if segment.context.path != "name":
                    continue
                StringTranslation.objects.update_or_create(
                    translation_of=segment.string,
                    locale=target_topic.locale,
                    context=segment.context,
                    defaults={"data": target_topic.name, "translation_type": StringTranslation.TRANSLATION_TYPE_MANUAL},
                )


class Migration(migrations.Migration):
    dependencies = [
        ("blog", "0007_backfill_image_alt_text"),
        ("wagtail_localize", "0016_rename_page_revision_translationlog_revision"),
    ]

    operations = [
        migrations.RunPython(link_blog_topic_translations, migrations.RunPython.noop),
    ]
