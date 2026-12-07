# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from django import forms
from django.utils.translation import gettext_lazy

from wagtail.images.views.chooser import ImageChooseResultsView, ImageChooseView
from wagtail.models import Locale, Page

from springfield.cms.images.usage_filters import (
    LANGUAGE_HELP_TEXT,
    MODE_CHOICES,
    filter_images_by_locale,
    filter_images_by_mode,
    filter_images_under_pages,
    get_non_default_locales,
)


class UsageFilterMixin(forms.Form):
    """Chooser filters on how an image is used: dark or light mode, language and the tree of pages matching a title."""

    mode = forms.ChoiceField(
        label=gettext_lazy("Mode"),
        choices=[("", "---------"), *MODE_CHOICES],
        required=False,
    )
    language = forms.ModelChoiceField(label=gettext_lazy("Language"), help_text=LANGUAGE_HELP_TEXT, queryset=Locale.objects.none(), required=False)
    # A nested page chooser closes the image chooser modal too, so match pages by title instead.
    used_under = forms.CharField(
        label=gettext_lazy("Used under page"),
        widget=forms.TextInput(attrs={"placeholder": gettext_lazy("Page title"), "data-chooser-modal-search-filter": True}),
        required=False,
    )

    # Rendered side by side by the wagtailimages/chooser/chooser.html override.
    row_field_names = ("mode", "language", "used_under", "collection_id")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["language"].queryset = get_non_default_locales()
        self.fields["language"].label_from_instance = Locale.get_display_name

    def filter(self, objects):
        if mode := self.cleaned_data.get("mode"):
            objects = filter_images_by_mode(objects, mode)
        if locale := self.cleaned_data.get("language"):
            objects = filter_images_by_locale(objects, locale)
        if title := self.cleaned_data.get("used_under"):
            objects = filter_images_under_pages(objects, Page.objects.filter(title__icontains=title))
        return super().filter(objects)


class UsageFilterChooseViewMixin:
    """Adds `UsageFilterMixin` ahead of the chooser's filter form, so its filters narrow the queryset
    before the form's own search runs."""

    def get_filter_form_class(self):
        base = super().get_filter_form_class()
        return type("FilterForm", (UsageFilterMixin, base), {})


class SpringfieldImageChooseView(UsageFilterChooseViewMixin, ImageChooseView):
    """Wagtail's image chooser, filterable by how images are used."""


class SpringfieldImageChooseResultsView(UsageFilterChooseViewMixin, ImageChooseResultsView):
    """The results of the image chooser, filterable by how images are used."""
