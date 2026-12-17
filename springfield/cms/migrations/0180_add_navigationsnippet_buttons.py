# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

# Adding the column takes a lock that blocks reads of the navigation table until the migration
# commits, so it gets its own migration and 0181's data copy runs without holding it.

from django.db import migrations

import springfield.cms.fields


class Migration(migrations.Migration):
    dependencies = [
        ("cms", "0179_rename_supporting_text_fields"),
    ]

    operations = [
        migrations.AddField(
            model_name="navigationsnippet",
            name="buttons",
            field=springfield.cms.fields.StreamField(
                blank=True,
                block_lookup={},
                help_text="Override the header download button. Falls back to the default Firefox download button if empty.",
                null=True,
            ),
        ),
        migrations.AlterField(
            model_name="navigationsnippet",
            name="cta_button",
            field=springfield.cms.fields.StreamField(blank=True, block_lookup={}, editable=False),
        ),
    ]
