# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import os
import sys

from django.core.management import call_command
from django.db import migrations

from springfield.base.config_manager import config


def migrate_video_block_sources(apps, schema_editor):
    # Skip where there is nothing to move: test fixtures are already in the new shape, and the
    # sqlite export migrates an empty database before loaddata brings the content in.
    is_ci = os.environ.get("CI", "").lower() in ("1", "true", "yes")
    if "pytest" in sys.modules or is_ci or config("SQLITE_EXPORT_MODE", parser=bool, default="false"):
        return

    # The command walks django.apps.apps.get_models(), not the historical models this function
    # is handed.
    call_command("migrate_video_block_sources", verbosity=1)


class Migration(migrations.Migration):
    dependencies = [
        ("cms", "0183_download_page_heading_and_android_options"),
        # The command queries blog's StreamFields and wagtail_localize's snapshots.
        ("blog", "0008_link_blog_topic_translations"),
        ("wagtail_localize", "0016_rename_page_revision_translationlog_revision"),
    ]

    operations = [
        migrations.RunPython(migrate_video_block_sources, reverse_code=migrations.RunPython.noop),
    ]
