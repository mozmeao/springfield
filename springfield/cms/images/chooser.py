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
    MODE_HELP_TEXT,
    USED_UNDER_HELP_TEXT,
    filter_images_by_locale,
    filter_images_by_mode,
    filter_images_under_pages,
    get_non_default_locales,
)


class UsageFilterMixin(forms.Form):
    """Chooser filters on how an image is used: dark or light mode, language and the tree of pages matching a title."""

    mode = forms.ChoiceField(
        label=gettext_lazy("Mode"),
        help_text=MODE_HELP_TEXT,
        choices=[("", "---------"), *MODE_CHOICES],
        widget=forms.Select(attrs={"data-chooser-modal-search-filter": True}),
        required=False,
    )
    language = forms.ModelChoiceField(
        label=gettext_lazy("Language"),
        help_text=LANGUAGE_HELP_TEXT,
        queryset=Locale.objects.none(),
        widget=forms.Select(attrs={"data-chooser-modal-search-filter": True}),
        required=False,
    )
    # A nested page chooser closes the image chooser modal too, so match pages by title instead.
    used_under = forms.CharField(
        label=gettext_lazy("Used under page"),
        help_text=USED_UNDER_HELP_TEXT,
        widget=forms.TextInput(attrs={"placeholder": gettext_lazy("Page title"), "data-chooser-modal-search-filter": True}),
        required=False,
    )

    # Rendered in a filters dropdown by the wagtailimages/chooser/chooser.html override.
    dropdown_field_names = ("mode", "language", "used_under", "collection_id")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["language"].queryset = get_non_default_locales()
        self.fields["language"].label_from_instance = Locale.get_display_name

    def get_dropdown_filters(self) -> dict:
        """The dropdown fields, shaped like the filter set Wagtail's `_filters.html` dropdown expects."""
        return {"form": [self[name] for name in self.dropdown_field_names if name in self.fields]}

    def get_active_dropdown_field_ids(self) -> list[str]:
        """The HTML ids of the dropdown fields filtering the images, which the dropdown counts."""
        if not self.is_valid():
            return []
        return [self[name].auto_id for name in self.dropdown_field_names if self.cleaned_data.get(name)]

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
    before the form's own search runs, and marks the active ones in the results."""

    results_template_name = "wagtailimages/chooser/results_with_active_filters.html"

    def get_filter_form_class(self):
        base = super().get_filter_form_class()
        return type("FilterForm", (UsageFilterMixin, base), {})

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["active_filter_ids"] = self.filter_form.get_active_dropdown_field_ids()
        return context


class SpringfieldImageChooseView(UsageFilterChooseViewMixin, ImageChooseView):
    """Wagtail's image chooser, filterable by how images are used."""


class SpringfieldImageChooseResultsView(UsageFilterChooseViewMixin, ImageChooseResultsView):
    """The results of the image chooser, filterable by how images are used."""
