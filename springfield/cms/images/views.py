# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from django import forms
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import prefetch_related_objects
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.functional import cached_property
from django.utils.translation import gettext as _, gettext_lazy
from django.views.decorators.http import require_POST

import django_filters
from taggit.models import Tag
from wagtail.admin.modal_workflow import render_modal_workflow
from wagtail.admin.ui.tables import BaseColumn
from wagtail.admin.widgets import AdminTagWidget
from wagtail.images import get_image_model
from wagtail.images.views.chooser import ImageUploadView
from wagtail.images.views.images import ImagesFilterSet, IndexView
from wagtail.log_actions import log
from wagtail.models import Locale, Page
from wagtail.permissions import policy_registry

from springfield.cms.images.forms import InlineImageForm
from springfield.cms.images.usage import NO_USAGE, get_image_usages
from springfield.cms.images.usage_filters import (
    LANGUAGE_HELP_TEXT,
    MODE_CHOICES,
    MODE_HELP_TEXT,
    USED_UNDER_HELP_TEXT,
    filter_images_by_locale,
    filter_images_by_mode,
    filter_images_under_pages,
    get_non_default_locales,
)


@require_POST
def inline_edit_image(request, image_id):
    """Save an image's title, description, decorative flag and tags from its row in the image
    listing, and return the row's editable cells re-rendered. Responds 400, with nothing saved,
    when the form is invalid.
    """
    image = get_object_or_404(get_image_model(), pk=image_id)
    image_permission_policy = policy_registry.get_by_type(get_image_model())
    if not image_permission_policy.user_has_permission_for_instance(request.user, "change", image):
        raise PermissionDenied

    form = InlineImageForm(request.POST, instance=image)
    is_saved = form.is_valid()
    if is_saved:
        with transaction.atomic():
            form.save()
            log(instance=image, action="wagtail.edit", content_changed=form.has_changed())
        # Show the tags as stored, which can differ from the submitted ones by the ratio tag.
        form = InlineImageForm(instance=image)

    return TemplateResponse(
        request,
        "springfield_images/inline_edit_cells.html",
        {"instance": image, "form": form, "status_message": _("Saved") if is_saved else _("Not saved")},
        status=200 if is_saved else 400,
    )


class InlineFieldColumn(BaseColumn):
    """A listing cell holding one field of the image's inline form."""

    cell_template_name = "springfield_images/inline_field_cell.html"

    def get_cell_context_data(self, instance, parent_context):
        context = super().get_cell_context_data(instance, parent_context)
        context["field_name"] = self.name
        context["field"] = instance.inline_form[self.name]
        return context


class InlineTagsColumn(InlineFieldColumn):
    """Adds custom help text to header."""

    header_template_name = "springfield_images/inline_tags_header.html"

    def __init__(self, *args, help_text="", **kwargs):
        super().__init__(*args, **kwargs)
        self.help_text = help_text


class InlineSaveColumn(BaseColumn):
    cell_template_name = "springfield_images/inline_save_cell.html"

    def get_cell_context_data(self, instance, parent_context):
        context = super().get_cell_context_data(instance, parent_context)
        context["form"] = instance.inline_form
        context["status_message"] = ""
        return context


class UsageListColumn(BaseColumn):
    cell_template_name = "springfield_images/usage_cell.html"


class SpringfieldImagesFilterSet(ImagesFilterSet):
    """Wagtail's image filters, offering every image tag alphabetically instead of only the ten
    most used, plus filters on how the image is used: dark or light mode, language and page tree."""

    mode = django_filters.ChoiceFilter(
        label=gettext_lazy("Mode"),
        help_text=MODE_HELP_TEXT,
        choices=MODE_CHOICES,
        method="filter_by_mode",
    )
    language = django_filters.ModelChoiceFilter(
        label=gettext_lazy("Language"),
        help_text=LANGUAGE_HELP_TEXT,
        queryset=Locale.objects.none(),
        method="filter_by_language",
    )
    used_under = django_filters.CharFilter(
        label=gettext_lazy("Used under page"),
        help_text=USED_UNDER_HELP_TEXT,
        widget=forms.TextInput(attrs={"placeholder": gettext_lazy("Page title")}),
        method="filter_by_page_tree",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.filters["language"].queryset = get_non_default_locales()
        self.filters["language"].field.label_from_instance = Locale.get_display_name
        if "tag" in self.filters:
            image_content_type = ContentType.objects.get_for_model(self._meta.model)
            tag_names = (
                Tag.objects.filter(taggit_taggeditem_items__content_type=image_content_type)
                .distinct()
                .order_by(Lower("name"))
                .values_list("name", flat=True)
            )
            self.filters["tag"].extra["choices"] = [(tag_name, tag_name) for tag_name in tag_names]
            self.filters["tag"].extra["help_text"] = gettext_lazy("Filter by tag.")

    def filter_by_mode(self, images, name, mode):
        return filter_images_by_mode(images, mode)

    def filter_by_language(self, images, name, locale):
        return filter_images_by_locale(images, locale)

    def filter_by_page_tree(self, images, name, title):
        return filter_images_under_pages(images, Page.objects.filter(title__icontains=title))


class SpringfieldImageIndexView(IndexView):
    """Wagtail's image listing, with the list layout's title, description, decorative flag and
    tags editable per row, and its usage shown as the pages and snippets that use each image."""

    filterset_class = SpringfieldImagesFilterSet

    def decorate_paginated_queryset(self, object_list):
        object_list = super().decorate_paginated_queryset(object_list)
        if self.layout == "grid":
            return object_list

        images = list(object_list)
        prefetch_related_objects(images, "tags")
        usages = get_image_usages(images, self.request.user)
        for image in images:
            image.usage = usages.get(image.pk, NO_USAGE)
            image.inline_form = InlineImageForm(instance=image)
        return object_list

    @cached_property
    def columns(self):
        if self.layout == "grid":
            return []
        wagtail_columns = {column.name: column for column in super().columns}
        tags_help_text = AdminTagWidget().get_context("tags", "", {})["widget"]["help_text"]
        return [
            wagtail_columns["bulk_actions"],
            wagtail_columns["preview"],
            InlineFieldColumn("title", label=gettext_lazy("Title"), sort_key="title", width="20%"),
            InlineFieldColumn("description", label=gettext_lazy("Description"), width="25%"),
            InlineFieldColumn("is_decorative", label=gettext_lazy("Decorative")),
            InlineTagsColumn("tags", help_text=tags_help_text, label=gettext_lazy("Tags"), width="15%"),
            UsageListColumn("usage", label=gettext_lazy("Usage"), sort_key=wagtail_columns["usage_count"].sort_key),
            InlineSaveColumn("save", label=""),
            wagtail_columns["collection"],
            wagtail_columns["created_at"],
        ]


class SpringfieldImageUploadView(ImageUploadView):
    """The image chooser's upload, pausing on the crop warning when the new image is close to a
    common ratio, since an image uploaded from the chooser goes straight into the page and its
    edit page is never seen.

    The pause reuses Wagtail's duplicate_found modal step: its script swaps the upload tab for the
    fragment and follows the fragment's `use-new-image` link to carry on choosing the image.
    """

    def get_chosen_response(self, image):
        return self.get_ratio_warning_response(image) or super().get_chosen_response(image)

    def render_select_format_response(self, image, form):
        return self.get_ratio_warning_response(image) or super().render_select_format_response(image, form)

    def get_ratio_warning_response(self, image):
        if not self.form.ratio_warning:
            return None
        next_step = "wagtailimages_chooser:select_format" if self.request.GET.get("select_format") else "wagtailimages_chooser:chosen"
        fragment = render_to_string(
            "springfield_images/chooser_ratio_warning.html",
            {
                "image": image,
                "ratio_warning": self.form.ratio_warning,
                "use_image_url": self.append_preserved_url_parameters(reverse(next_step, args=(image.pk,))),
            },
            self.request,
        )
        return render_modal_workflow(self.request, None, None, None, json_data={"step": "duplicate_found", "htmlFragment": fragment})
