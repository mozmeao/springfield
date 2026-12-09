# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Narrow images by how they are used, computed at query time from Wagtail's ReferenceIndex."""

import re

from django.contrib.contenttypes.models import ContentType
from django.db.models import CharField
from django.db.models.functions import Cast
from django.utils.translation import gettext_lazy

from wagtail.images import get_image_model
from wagtail.models import Locale, Page, ReferenceIndex, TranslatableMixin

# The last path component of a dark mode reference, e.g. `dark_mode_image`, `featured_image_dark_mode_mobile` or `logo_dark`.
DARK_PATH_PATTERN = r"(^|\.)([^.]*_dark(_mode(_mobile)?)?|dark_mode(_mobile)?_image)$"


MODE_CHOICES = [("dark", gettext_lazy("Dark")), ("light", gettext_lazy("Light"))]

MODE_HELP_TEXT = gettext_lazy("Dark: images used as the dark mode version of another image. Light: images that have a dark mode alternative.")

USED_UNDER_HELP_TEXT = gettext_lazy("Images used by pages whose title contains this text, their translations, or any page below them.")

LANGUAGE_HELP_TEXT = gettext_lazy(
    "Images a translated page or snippet uses in place of its English version's image. Images shared with the English version are not included."
)


def get_non_default_locales():
    """The locales a translated page can be in other than the default one."""
    return Locale.objects.exclude(pk=Locale.get_default().pk)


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
    if last.endswith("_dark"):
        return prefix + last.removesuffix("_dark")
    return prefix + last.removesuffix("_dark_mode")


def get_image_references():
    return ReferenceIndex.objects.filter(to_content_type=ContentType.objects.get_for_model(get_image_model()))


def filter_images_by_mode(images, mode):
    """Keep images used in dark mode ("dark") or at the light counterpart of a dark mode use ("light")."""
    dark_references = get_image_references().filter(content_path__regex=DARK_PATH_PATTERN)
    if mode == "dark":
        return filter_images_referenced_by(images, dark_references)
    light_keys = {
        (content_type_id, object_id, get_light_counterpart_path(content_path))
        for content_type_id, object_id, content_path in dark_references.values_list("base_content_type_id", "object_id", "content_path")
    }
    # Paired in Python, as one condition per dark reference outgrows the database's expression limits.
    candidates = get_image_references().filter(content_path__in={content_path for _, _, content_path in light_keys})
    image_ids = {
        int(image_id)
        for content_type_id, object_id, content_path, image_id in candidates.values_list(
            "base_content_type_id", "object_id", "content_path", "to_object_id"
        )
        if (content_type_id, object_id, content_path) in light_keys
    }
    return images.filter(pk__in=list(image_ids))


def filter_images_referenced_by(images, references):
    # A list, as Wagtail's search backend can't handle a Cast annotation; ceiling: a very large IN list.
    return images.filter(pk__in=[int(image_id) for image_id in references.values_list("to_object_id", flat=True).distinct()])


def get_image_translation_keys(references, model, locale_id):
    """The (image id, translation key) pairs for `model` sources in one locale that `references` point from."""
    references = references.filter(base_content_type=ContentType.objects.get_for_model(model))
    translation_keys = dict(
        model._base_manager.annotate(pk_text=Cast("pk", CharField()))
        .filter(pk_text__in=references.values("object_id"), locale_id=locale_id)
        .values_list("pk_text", "translation_key")
    )
    return {
        (image_id, translation_keys[object_id])
        for image_id, object_id in references.values_list("to_object_id", "object_id")
        if object_id in translation_keys
    }


def filter_images_by_locale(images, locale):
    """Keep images used by pages or translatable snippets in `locale` that their default-locale version doesn't use."""
    references = get_image_references()
    default_locale_id = Locale.get_default().pk
    image_ids = set()
    for content_type_id in references.values_list("base_content_type_id", flat=True).distinct():
        model = ContentType.objects.get_for_id(content_type_id).model_class()
        if model is None or not issubclass(model, TranslatableMixin):
            continue
        used_in_locale = get_image_translation_keys(references, model, locale.pk)
        used_in_default = get_image_translation_keys(references, model, default_locale_id)
        image_ids.update(image_id for image_id, _ in used_in_locale - used_in_default)
    return images.filter(pk__in=[int(image_id) for image_id in image_ids])


def filter_images_under_pages(images, pages):
    """Keep images used by any of `pages`, their translations, or any of their descendants."""
    tree_paths = set(Page.objects.filter(translation_key__in=[page.translation_key for page in pages]).values_list("path", flat=True))
    page_references = get_image_references().filter(base_content_type=ContentType.objects.get_for_model(Page))
    referencing_pages = (
        Page.objects.annotate(pk_text=Cast("pk", CharField())).filter(pk_text__in=page_references.values("object_id")).values_list("pk_text", "path")
    )
    # Matched in Python against each path's ancestors, as one condition per matching page outgrows the database's expression limits.
    page_ids = [
        page_id
        for page_id, path in referencing_pages
        if any(path[:length] in tree_paths for length in range(Page.steplen, len(path) + 1, Page.steplen))
    ]
    return filter_images_referenced_by(images, page_references.filter(object_id__in=page_ids))
