# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from importlib import import_module

from django.db import migrations

# 0174 tags every image from the current ratio list and skips tags it already has,
# so re-running it tags existing 5:4, 4:5, 20:17 and 17:20 images and leaves every other image as it is.
tag_aspect_ratios = import_module("springfield.cms.migrations.0174_tag_image_aspect_ratios").tag_aspect_ratios


class Migration(migrations.Migration):
    dependencies = [
        ("cms", "0179_rename_supporting_text_fields"),
    ]

    operations = [
        migrations.RunPython(tag_aspect_ratios, migrations.RunPython.noop),
    ]
