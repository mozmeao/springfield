# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from collections import Counter
from pathlib import Path

from django.apps import apps
from django.contrib.contenttypes.models import ContentType
from django.core import serializers
from django.core.management.base import BaseCommand

from wagtail.models import DraftStateMixin, Page

from springfield.base.published_export import EXPORT_RULES, ExportContext, build_export_context, is_exported, iter_export_objects


class Command(BaseCommand):
    help = "Write the published content of the site to a JSONL file, for the public SQLite export."

    def add_arguments(self, parser):
        parser.add_argument("--output", required=True, help="Path of the JSONL file to write.")

    def handle(self, *args, output, **options):
        context = build_export_context()
        exported_counts = Counter()

        def count_while_streaming():
            for obj in iter_export_objects(context):
                exported_counts[type(obj)] += 1
                yield obj

        output_file = open(output, "w", encoding="utf-8")
        try:
            with output_file:
                serializers.serialize("jsonl", count_while_streaming(), stream=output_file)
        except BaseException:
            Path(output).unlink(missing_ok=True)
            raise
        self.write_report(context, exported_counts)

    def write_report(self, context: ExportContext, exported_counts: Counter) -> None:
        stub_pages = Page.objects.filter(pk__in=context.stub_page_ids).select_related("content_type").order_by("pk")
        for stub_page in stub_pages:
            content_type = stub_page.content_type
            self.stdout.write(f"Stub page {stub_page.pk} {stub_page.url_path} ({content_type.app_label}.{content_type.model})")
        self.stdout.write(f"View-restricted pages dropped: {context.restricted_page_count}")
        stub_pages_per_field = Counter(context.stub_fields_kept)
        for field_label, page_count in sorted(stub_pages_per_field.items()):
            self.stdout.write(f"Kept required field on stub: {field_label} ({page_count} pages)")
        for snippet_model, snippet_ids in context.unpublished_snippet_ids_kept_for_stubs.items():
            for snippet_id in sorted(snippet_ids):
                self.stdout.write(f"Kept unpublished snippet for stub: {snippet_model._meta.label} {snippet_id}")
        for model_label in sorted(EXPORT_RULES):
            model = apps.get_model(model_label)
            total_count = model._base_manager.count()
            if exported_counts[model] < total_count:
                self.stdout.write(f"{model_label}: exported {exported_counts[model]} of {total_count}")
        self.stdout.write(f"Dangling content references: {count_dangling_references(context)}")


def count_dangling_references(context: ExportContext) -> int:
    """Count references from exported content to pages and draft-capable snippets that are not exported."""
    dangling_count = 0
    for content_type_id, object_ids in context.referenced_object_ids.items():
        model = ContentType.objects.get_for_id(content_type_id).model_class()
        if model is None or not issubclass(model, (Page, DraftStateMixin)):
            continue
        dangling_count += sum(1 for object_id in object_ids if not is_exported(model, int(object_id), context))
    return dangling_count
