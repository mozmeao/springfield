# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from django.db import migrations

from springfield.cms.stream_renames import stream_rename_operation


class Migration(migrations.Migration):
    dependencies = [
        ("cms", "0170_migrate_icon_positions"),
    ]

    operations = [
        stream_rename_operation("0170_rename_note_fields"),
    ]
