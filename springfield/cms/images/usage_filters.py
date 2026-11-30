# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Narrow images by how they are used, computed at query time from Wagtail's ReferenceIndex."""

import re

from django.contrib.contenttypes.models import ContentType
from django.db.models import CharField, Q
from django.db.models.functions import Cast
from django.utils.translation import gettext_lazy

from wagtail.admin.widgets import AdminPageChooser
from wagtail.images import get_image_model
from wagtail.models import Locale, Page, ReferenceIndex, TranslatableMixin

# The last path component of a dark mode reference, e.g. `dark_mode_image` or `featured_image_dark_mode_mobile`.
DARK_PATH_PATTERN = r"(^|\.)([^.]*_dark_mode(_mobile)?|dark_mode(_mobile)?_image)$"


MODE_CHOICES = [("dark", gettext_lazy("Dark")), ("light", gettext_lazy("Light"))]


class FilterPageChooser(AdminPageChooser):
    """A page chooser for filter forms, where a non-numeric page id in the URL means no page instead of an error."""

    def get_instance(self, value):
        try:
            return super().get_instance(value)
        except (ValueError, TypeError):
            return None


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
    return filter_images_referenced_by(images, matching)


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
    tree = Q(pk__in=[])
    translation_keys = [page.translation_key for page in pages]
    for path in Page.objects.filter(translation_key__in=translation_keys).values_list("path", flat=True):
        tree |= Q(path__startswith=path)
    page_ids = Page.objects.filter(tree).annotate(pk_text=Cast("pk", CharField())).values("pk_text")
    references = get_image_references().filter(base_content_type=ContentType.objects.get_for_model(Page), object_id__in=page_ids)
    return filter_images_referenced_by(images, references)
