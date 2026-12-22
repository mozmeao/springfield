# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from django.db import migrations


def migrate_video_block_sources(apps, schema_editor):
    # Disabled: this already ran in production.
    return


class Migration(migrations.Migration):
    dependencies = [
        ("cms", "0183_download_page_heading_and_android_options"),
        # Ordering kept from when this migration read blog's StreamFields and wagtail_localize's snapshots.
        ("blog", "0008_link_blog_topic_translations"),
        ("wagtail_localize", "0016_rename_page_revision_translationlog_revision"),
    ]

    operations = [
        migrations.RunPython(migrate_video_block_sources, reverse_code=migrations.RunPython.noop),
    ]
