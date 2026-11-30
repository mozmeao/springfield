# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Narrow images by how they are used, computed at query time from Wagtail's ReferenceIndex."""

import re

from django.contrib.contenttypes.models import ContentType
from django.db.models import CharField, Q
from django.db.models.functions import Cast

from wagtail.images import get_image_model
from wagtail.models import ReferenceIndex

# The last path component of a dark mode reference, e.g. `dark_mode_image` or `featured_image_dark_mode_mobile`.
DARK_PATH_PATTERN = r"(^|\.)([^.]*_dark_mode(_mobile)?|dark_mode(_mobile)?_image)$"


def is_dark_path(content_path):
    return re.search(DARK_PATH_PATTERN, content_path) is not None


def get_light_counterpart_path(dark_content_path):
    """The content path where the light twin of a dark mode image is chosen."""
    prefix, dot, last = dark_content_path.rpartition(".")
    prefix += dot
    if last == "dark_mode_image":
        # ImageVariantsBlock keeps the dark image in `settings`, next to the light `image`.
        return prefix.removesuffix("settings.") + "image" if prefix.endswith(".settings.") else prefix + "image"
    if last == "dark_mode_mobile_image":
        return prefix + "mobile_image"
    if last.endswith("_dark_mode_mobile"):
        return prefix + last.removesuffix("_dark_mode_mobile") + "_mobile"
    return prefix + last.removesuffix("_dark_mode")


def get_image_references():
    return ReferenceIndex.objects.filter(to_content_type=ContentType.objects.get_for_model(get_image_model()))


def filter_images_by_mode(images, mode):
    """Keep images used in dark mode ("dark") or at the light counterpart of a dark mode use ("light")."""
    dark_references = get_image_references().filter(content_path__regex=DARK_PATH_PATTERN)
    if mode == "dark":
        matching = dark_references
    else:
        light_keys = Q(pk__in=[])
        for content_type_id, object_id, content_path in dark_references.values_list("base_content_type_id", "object_id", "content_path").distinct():
            light_keys |= Q(base_content_type_id=content_type_id, object_id=object_id, content_path=get_light_counterpart_path(content_path))
        matching = get_image_references().filter(light_keys)
    # to_object_id is text: cast the pk to text rather than the text to an integer.
    return images.annotate(pk_text=Cast("pk", CharField())).filter(pk_text__in=matching.values("to_object_id"))
