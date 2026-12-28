# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

# ruff: noqa: E501

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("cms", "0171_synced_block_snippet"),
    ]

    operations = [
        migrations.AlterField(
            model_name="smartwindowpage",
            name="show_smart_window_button",
            field=models.CharField(
                choices=[
                    ("all", "Show to all users"),
                    ("allowed_territories", "US, Canada, France, and UK only"),
                    ("never", "Never show to any users"),
                ],
                default="allowed_territories",
                help_text="Controls whether the 'Try Smart Window' button is shown on the page. When not available, the Waitlist form is shown instead.",
                max_length=20,
            ),
        ),
    ]
