# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

# Stores each synced block's block type so the chooser can filter on it. The
# backfill reads the raw stream data because historical models do not run the
# model's own save(), and a raw read keeps working if a block definition changes.

from django.db import migrations, models


def set_block_type_from_content(apps, schema_editor):
    SyncedBlockSnippet = apps.get_model("cms", "SyncedBlockSnippet")
    snippets = list(SyncedBlockSnippet.objects.all())
    for snippet in snippets:
        raw_data = snippet.content.raw_data
        snippet.block_type = raw_data[0]["type"] if raw_data else ""
    SyncedBlockSnippet.objects.bulk_update(snippets, ["block_type"])


class Migration(migrations.Migration):
    dependencies = [
        ("cms", "0176_freeformpage2026_type_scale"),
    ]

    operations = [
        migrations.AddField(
            model_name="syncedblocksnippet",
            name="block_type",
            field=models.CharField(blank=True, default="", editable=False, max_length=255),
            preserve_default=False,
        ),
        migrations.RunPython(set_block_type_from_content, migrations.RunPython.noop),
    ]
