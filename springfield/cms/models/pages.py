# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from __future__ import annotations

import functools
import hashlib
import hmac
import json
import re
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.db import DatabaseError, models
from django.db.models.expressions import F
from django.http import Http404
from django.shortcuts import redirect
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import translation
from django.utils.cache import add_never_cache_headers
from django.utils.functional import cached_property

import requests
from django_htmx.http import HttpResponseClientRedirect
from modelcluster.fields import ParentalKey
from sentry_sdk import capture_message, new_scope
from wagtail.admin.forms import WagtailAdminPageForm
from wagtail.admin.panels import FieldPanel, FieldRowPanel, HelpPanel, InlinePanel, MultiFieldPanel, TitleFieldPanel
from wagtail.api import APIField
from wagtail.blocks.stream_block import StreamBlockValidationError
from wagtail.models import Orderable, Page as WagtailBasePage
from wagtail.rich_text import RichText
from wagtail.search import index
from wagtail.templatetags.wagtailcore_tags import richtext
from wagtail_localize.fields import SynchronizedField
from wagtail_thumbnail_choice_block import ThumbnailRadioSelect

from lib.l10n_utils.fluent import ftl, ftl_lazy
from springfield.base.geo import get_country_from_request
from springfield.base.i18n import normalize_language
from springfield.base.waffle import switch
from springfield.cms.block_helpers import page_start_errors, synced_block_anchor_errors
from springfield.cms.blocks import (
    HEADING_TEXT_FEATURES,
    UI_TOUR_CLASSES,
    UITOUR_BUTTON_SMART_WINDOW,
    BannerBlock,
    BaseField,
    BrowserComparisonTableBlock,
    ButtonRowBlock,
    CardGalleryBlock,
    CardsListBlock,
    CarouselBlock,
    CheckboxFieldBlock,
    CheckboxGroupFieldBlock,
    ComparisonTableBlock,
    CountrySelectFieldBlock,
    DownloadSupportBlock,
    EmailFieldBlock,
    FieldsetAndLegendBlock,
    HiddenFieldBlock,
    HomeKitBannerBlock,
    IconChoiceBlock,
    IntroBlock,
    KitBannerBlock,
    KitIntroBlock,
    LocalizedLiveSnippetChooserBlock,
    MediaContentBlock,
    NotificationBlock,
    PhoneFieldBlock,
    RelatedArticlesListBlock,
    RoadmapListSectionBlock,
    SectionBlock,
    SelectFieldBlock,
    ShowcaseBlock,
    SyncableStreamBlock,
    SyncedBlockChooserBlock,
    TextAreaFieldBlock,
    TextFieldBlock,
    VideoBlock,
    get_freeform_page_blocks,
    validate_animation_url,
)
from springfield.cms.fields import QRCodeURLField, StreamField
from springfield.cms.qr_code_urls import QR_CODE_URL_HELP_TEXT
from springfield.cms.rich_text import RichTextBlock, RichTextField
from springfield.cms.routing.arming import OrganicArmingCondition, QueryParamValueArmingCondition
from springfield.cms.routing.destinations import destination_choices, get_destination
from springfield.cms.routing.mixins import RoutingMixin, RoutingPageForm
from springfield.cms.routing.server_match import SERVER_SIGNALS
from springfield.cms.utils import mark_locale_fallback_exempt
from springfield.firefox.firefox_details import firefox_desktop
from springfield.firefox.referral import crypto
from springfield.firefox.referral.models import FirefoxReferralData
from springfield.firefox.referral.utils import REFERRAL_ID_LENGTH, validate_referral_id

from .base import AbstractSpringfieldCMSPage, ImageAltTextMixin, PromotedPageMixin, QROpenBehavior, TypeScale

if TYPE_CHECKING:
    from springfield.cms.models import Tag


BASE_UTM_PARAMETERS = {
    "utm_source": "www.firefox.com",
    "utm_medium": "referral",
}

# Pre-built widget for the ArticleDetailPage.icon model field — reuses the same
# directory scan and thumbnail map as IconChoiceBlock used in StreamFields.
_icon_choice_widget = IconChoiceBlock(required=False).field.widget


FIREFOX_THEME = ""
ENTERPRISE_THEME = "enterprise"
THEME_CHOICES = (
    (FIREFOX_THEME, "Firefox"),
    (ENTERPRISE_THEME, "Enterprise"),
)


class StructuralPage(AbstractSpringfieldCMSPage):
    """A page used to create a folder-like structure within a page tree,
    under/in which other pages live.
    Not directly viewable - will redirect to its parent page if called"""

    # There are minimal fields on this model - only exactly what we need
    # `title` and `slug` fields come from Page->AbstractSpringfieldCMSPage
    is_structural_page = True
    # TO COME: guard rails on page hierarchy
    # subpage_types = []
    settings_panels = AbstractSpringfieldCMSPage.settings_panels + [
        FieldPanel("show_in_menus"),
    ]
    content_panels = AbstractSpringfieldCMSPage.content_panels + [
        FieldPanel("slug"),
    ]
    promote_panels = []

    def serve_preview(self, request, mode_name="irrelevant"):
        # Regardless of mode_name, always redirect to the parent page
        return redirect(self.get_parent().get_full_url())

    def serve(self, request):
        return redirect(self.get_parent().get_full_url())


class SimpleRichTextPage(AbstractSpringfieldCMSPage):
    """Simple page that renders a rich-text field, using our broadest set of
    allowed rich-text features.

    Not intended to be commonly used, this is more a very simple reference
    implementation.

    Note that this page is actively used in tests, so removing this will
    require relevant tests to be refactored, too
    """

    # 1. Define model fields
    # `title` and `slug` fields come from Page->AbstractSpringfieldCMSPage
    content = RichTextField(
        blank=True,
        features=settings.WAGTAIL_RICHTEXT_FEATURES_FULL,
    )
    # Note there are no other custom fields here

    # 2. Define editing UI by extending the default field list
    content_panels = AbstractSpringfieldCMSPage.content_panels + [
        FieldPanel("content"),
    ]

    # 3. Specify HTML Template:
    # If not set, Wagtail will automatically choose a name for the template
    # in the format `<app_label>/<model_name_in_snake_case>.html`
    template = "cms/simple_rich_text_page.html"

    def get_utm_parameters(self):
        return {
            **BASE_UTM_PARAMETERS,
            "utm_campaign": self.slug,
        }

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        context["utm_parameters"] = self.get_utm_parameters()
        return context


class UTMParamsMixin(models.Model):
    STUB_ATTRIBUTION_MODES = (
        ("", "None"),
        ("default", "Default (used if no utm_campaign in URL)"),
        ("override", "Override (replaces utm_campaign from URL, respects cookie)"),
        ("force", "Force (replaces everything, clears attribution cookie)"),
    )

    stub_attr_utm_campaign_mode = models.CharField(
        max_length=20,
        blank=True,
        choices=STUB_ATTRIBUTION_MODES,
        verbose_name="Stub Attribution Mode",
        help_text="Controls how the campaign value is applied to download attribution.",
    )
    stub_attr_utm_campaign_value = models.CharField(
        max_length=255,
        blank=True,
        verbose_name="Stub Attribution Campaign Value",
        help_text="The campaign value to use for stub attribution. Only used if a mode is selected above.",
    )

    promote_panels = AbstractSpringfieldCMSPage.promote_panels + [
        MultiFieldPanel(
            [
                FieldPanel("stub_attr_utm_campaign_mode"),
                FieldPanel("stub_attr_utm_campaign_value"),
            ],
            heading="Stub Attribution UTM Parameters",
        ),
    ]

    class Meta:
        abstract = True

    def get_stub_attribution_utm_campaign(self):
        if self.stub_attr_utm_campaign_mode and self.stub_attr_utm_campaign_value:
            return self.stub_attr_utm_campaign_value
        return ""

    def get_utm_campaign(self):
        return self.get_stub_attribution_utm_campaign() or self.slug

    def get_utm_parameters(self):
        return {
            **BASE_UTM_PARAMETERS,
            "utm_campaign": self.get_utm_campaign(),
        }

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        context["utm_parameters"] = self.get_utm_parameters()
        return context


class PageThemeMixin(models.Model):
    theme = models.CharField(
        max_length=20,
        blank=True,
        choices=THEME_CHOICES,
        default=FIREFOX_THEME,
        verbose_name="Theme",
        help_text="The theme to use for this page. This overrides the page's CSS, navigation, footer, logo and other visual elements.",
    )
    body_class = models.CharField(
        max_length=255,
        blank=True,
        verbose_name="Body Class",
        help_text=(
            "Additional CSS class to add to the body tag for this page, to be used for light theming. "
            "The page will also inject <this>.css, so ensure that exists before using this field."
        ),
    )
    extra_js = models.CharField(
        max_length=255,
        blank=True,
        verbose_name="Extra JS",
        help_text=("Additional JavaScript file to include for this page. Use the static bundle name (without the .js extension)."),
    )

    theme_panels = [
        FieldPanel("theme"),
        FieldPanel("body_class"),
        FieldPanel("extra_js"),
    ]

    class Meta:
        abstract = True

    def get_type_scale(self):
        if self.theme == ENTERPRISE_THEME:
            return TypeScale.COMPACT
        return super().get_type_scale()


PRE_FOOTER_IMAGE_KIT = "kit"
PRE_FOOTER_IMAGE_GLOBE = "globe"
PRE_FOOTER_IMAGE_NONE = "none"
PRE_FOOTER_IMAGE_CHOICES = [
    (PRE_FOOTER_IMAGE_KIT, "Show Kit on Newsletter form"),
    (PRE_FOOTER_IMAGE_GLOBE, "Show globe pictogram on Newsletter form"),
    (PRE_FOOTER_IMAGE_NONE, "Hide Newsletter form image"),
]


class PreFooterImageMixin(models.Model):
    """Per-page choice of the pre-footer newsletter form illustration."""

    pre_footer_image = models.CharField(
        max_length=20,
        choices=PRE_FOOTER_IMAGE_CHOICES,
        default=PRE_FOOTER_IMAGE_KIT,
        verbose_name="Pre-footer options",
        help_text="Image shown alongside the pre-footer newsletter form.",
    )

    pre_footer_image_panels = [
        FieldPanel("pre_footer_image"),
    ]

    class Meta:
        abstract = True


class QRCodeFloatingSnippetMixin(AbstractSpringfieldCMSPage):
    """Mixin that adds per-page overrides for the floating QR code snippet."""

    show_qr_code_snippet = models.BooleanField(
        default=False,
        help_text="If true, the first-generation floating QR code snippet is displayed on the page.",
    )
    show_floating_qr_code_snippet = models.BooleanField(
        default=False,
        verbose_name="Show Floating QR Code Snippet",
        help_text="If true, the second-generation floating QR code snippet is displayed on the page.",
    )
    floating_qr_url = QRCodeURLField(
        blank=True,
        verbose_name="Override QR Code URL",
        help_text=f"{QR_CODE_URL_HELP_TEXT} Replaces the snippet's QR Code URL on this page.",
    )
    floating_qr_image = models.ForeignKey(
        "cms.SpringfieldImage",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        verbose_name="Override Floating QR Code Image",
        help_text="Override with an uploaded QR code image. Takes priority over the URL.",
    )
    # Deprecated: superseded by `floating_qr_open_behavior`, which is now
    # backfilled and the only override read. Kept temporarily so the column can
    # be dropped in a separate, deploy-safe follow-up migration.
    floating_qr_default_open = models.BooleanField(
        null=True,
        blank=True,
        verbose_name="Override Floating QR Code Default Open",
        help_text="Override the default open state of the Floating QR code snippet.",
    )
    floating_qr_open_behavior = models.CharField(
        max_length=16,
        choices=QROpenBehavior.choices,
        blank=True,
        default="",
        verbose_name="Override Floating QR Code Open Behavior",
        help_text="Leave blank to inherit the snippet's setting.",
    )
    floating_qr_open_delay_ms = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name="Override Floating QR Code Open Delay",
        help_text="Milliseconds before the snippet opens. Leave blank to inherit the snippet's setting.",
    )

    floating_qr_panels = [
        FieldPanel("show_qr_code_snippet"),
        MultiFieldPanel(
            [
                FieldPanel("show_floating_qr_code_snippet"),
                FieldRowPanel(
                    [
                        FieldPanel("floating_qr_url"),
                        FieldPanel("floating_qr_image"),
                    ]
                ),
                FieldRowPanel(
                    [
                        FieldPanel("floating_qr_open_behavior"),
                        FieldPanel("floating_qr_open_delay_ms"),
                    ]
                ),
            ],
            heading="QR Code Floating Button",
            classname="collapsed",
        ),
    ]

    override_translatable_fields = [
        *AbstractSpringfieldCMSPage.override_translatable_fields,
        SynchronizedField("floating_qr_url"),
        SynchronizedField("floating_qr_image"),
        SynchronizedField("floating_qr_default_open"),
        SynchronizedField("floating_qr_open_behavior"),
        SynchronizedField("floating_qr_open_delay_ms"),
    ]

    class Meta:
        abstract = True

    def get_context(self, request, *args, **kwargs):
        from springfield.cms.models.snippets import QRCodeFloatingSnippet

        context = super().get_context(request, *args, **kwargs)
        if self.show_floating_qr_code_snippet:
            snippet = QRCodeFloatingSnippet.get_live(self.locale)
            if snippet:
                context["floating_qr_snippet"] = snippet.build_context(page=self, request=request)
        return context

    def clean(self):
        super().clean()
        if self.floating_qr_url and self.floating_qr_image:
            raise ValidationError("Only one of 'Override QR Code URL' and 'Override Floating QR Code Image' is allowed.")
        if self.show_qr_code_snippet and self.show_floating_qr_code_snippet:
            raise ValidationError("Only one of the Floating QR Code snippets can be enabled.")
        if not self.show_floating_qr_code_snippet and any(
            [
                self.floating_qr_url,
                self.floating_qr_image,
                self.floating_qr_default_open,
                self.floating_qr_open_behavior,
                self.floating_qr_open_delay_ms,
            ]
        ):
            raise ValidationError("'QR Code Floating Button' fields can only be set if the 'Show Floating QR Code Snippet' is enabled.")


class HomePage(PromotedPageMixin, UTMParamsMixin, AbstractSpringfieldCMSPage):
    upper_content = StreamField(
        [
            ("intro", KitIntroBlock()),
            ("cards_list", CardsListBlock(template="cms/blocks/sections/cards-list-section.html")),
            ("carousel", CarouselBlock()),
        ],
        use_json_field=True,
    )
    lower_content = StreamField(
        [
            ("showcase", ShowcaseBlock()),
            ("card_gallery", CardGalleryBlock()),
            ("kit_banner", HomeKitBannerBlock()),
        ],
        null=True,
        blank=True,
        use_json_field=True,
    )

    content_panels = AbstractSpringfieldCMSPage.content_panels + [
        FieldPanel("upper_content"),
        FieldPanel("lower_content"),
        InlinePanel("pencil_banner_placements", label="Pencil Banners"),
    ]

    promote_panels = UTMParamsMixin.promote_panels + [
        *PromotedPageMixin.promoted_panels,
    ]

    settings_panels = AbstractSpringfieldCMSPage.settings_panels

    search_fields = AbstractSpringfieldCMSPage.search_fields + [
        index.SearchField("upper_content"),
        index.SearchField("lower_content"),
    ]

    override_translatable_fields = [
        *AbstractSpringfieldCMSPage.override_translatable_fields,
    ]

    class Meta:
        verbose_name = "Home Page"
        verbose_name_plural = "Home Pages"

    def __str__(self):
        return f"HomePage: {self.title} - {self.locale}"

    @property
    def pencil_banners(self):
        placements = self.pencil_banner_placements.select_related("snippet").order_by("sort_order")
        snippets = [placement.snippet.get_localized() for placement in placements]
        # get_localized() can return None if the snippet isn't translated and published
        return [snippet for snippet in snippets if snippet]


class DownloadIndexPage(AbstractSpringfieldCMSPage):
    subpage_types = ["cms.DownloadPage"]

    def serve(self, request):
        return redirect(reverse("firefox.all"))

    def serve_preview(self, request, *args, **kwargs):
        return redirect(reverse("firefox.all"))


class DownloadPage(RoutingMixin, ImageAltTextMixin, UTMParamsMixin, AbstractSpringfieldCMSPage):
    # A download page may also nest under another as a routing variant.
    parent_page_types = ["cms.DownloadIndexPage", "cms.DownloadPage"]
    image_alt_fields = ("featured_image",)
    routing_target_page_types = ["cms.DownloadPage"]

    ftl_files = [
        "cms/download",
        "firefox/download/download",
        "firefox/browsers/mobile/android",
        "firefox/browsers/mobile/ios",
        "firefox/download/desktop",
    ]

    PLATFORM_CHOICES = (
        ("windows", ftl("firefox-new-platform-windows", ftl_files=["firefox/download/download"])),
        ("mac", ftl("firefox-new-platform-macos", ftl_files=["firefox/download/download"])),
        ("linux", ftl("firefox-new-platform-linux", ftl_files=["firefox/download/download"])),
        ("android", ftl("firefox-new-platform-android", ftl_files=["firefox/download/download"])),
        ("ios", ftl("firefox-new-platform-ios", ftl_files=["firefox/download/download"])),
        ("chromebook", ftl("firefox-new-platform-chromebook", ftl_files=["firefox/download/download"])),
    )

    platform = models.CharField(
        default="windows",
        max_length=50,
        choices=PLATFORM_CHOICES,
        help_text="The platform this download page is for (e.g., Windows, macOS, Linux).",
    )
    heading = RichTextField(
        null=True,
        blank=True,
        features=HEADING_TEXT_FEATURES,
        help_text="Optional. Replaces the Download Firefox heading and its platform picker.",
    )
    show_all_android_download_options = models.BooleanField(
        default=False,
        verbose_name="Show all Android download options",
        help_text=(
            "Android pages only. Show Google Play, Xiaomi GetApps, Huawei AppGallery and the APK link "
            "to every visitor, not only to visitors in China."
        ),
    )
    subheading = RichTextField(default="Subheading", features=HEADING_TEXT_FEATURES)
    intro_footer_text = RichTextField(null=True, blank=True, features=HEADING_TEXT_FEATURES)
    featured_image = models.ForeignKey(
        "cms.SpringfieldImage",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="download_page_featured_images",
    )
    featured_image_alt = models.CharField(
        max_length=255,
        blank=True,
        help_text="Text for screen readers describing the image.",
    )
    featured_image_dark_mode = models.ForeignKey(
        "cms.SpringfieldImage",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Optional dark mode variant of the featured image.",
    )
    featured_image_mobile = models.ForeignKey(
        "cms.SpringfieldImage",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Optional mobile variant of the featured image.",
    )
    featured_image_dark_mode_mobile = models.ForeignKey(
        "cms.SpringfieldImage",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Optional dark mode mobile variant of the featured image.",
    )
    content = StreamField(
        [
            ("section", SectionBlock()),
            (
                "banner_snippet",
                LocalizedLiveSnippetChooserBlock(
                    target_model="cms.BannerSnippet",
                    template="cms/snippets/banner-snippet.html",
                    label="Banner Snippet",
                ),
            ),
        ],
        use_json_field=True,
        null=True,
        blank=True,
    )

    content_panels = AbstractSpringfieldCMSPage.content_panels + [
        FieldPanel("platform"),
        FieldPanel("show_all_android_download_options"),
        FieldPanel("heading"),
        FieldPanel("subheading"),
        FieldPanel("intro_footer_text"),
        FieldPanel("featured_image"),
        FieldPanel("featured_image_alt"),
        MultiFieldPanel(
            [
                FieldRowPanel(
                    [
                        FieldPanel("featured_image_dark_mode"),
                        FieldPanel("featured_image_mobile"),
                        FieldPanel("featured_image_dark_mode_mobile"),
                    ]
                ),
            ],
            heading="Featured Image Variants",
            classname="collapsed",
        ),
        FieldPanel("content"),
    ]

    settings_panels = AbstractSpringfieldCMSPage.settings_panels

    search_fields = AbstractSpringfieldCMSPage.search_fields + [
        index.SearchField("heading"),
        index.SearchField("subheading"),
        index.SearchField("intro_footer_text"),
    ]

    override_translatable_fields = [
        *AbstractSpringfieldCMSPage.override_translatable_fields,
    ]

    class Meta:
        verbose_name = "Download Page"
        verbose_name_plural = "Download Pages"

    def __str__(self):
        return f"DownloadPage: {self.title} - {self.locale}"

    @classmethod
    def get_routing_trigger(cls):
        """Every visitor is armed; rules are matched on the server."""
        return OrganicArmingCondition()

    def is_routing_canonical(self):
        """A download page directly under the download index hosts rules; its variants don't."""
        parent = self.get_parent() if self.pk else None
        return bool(parent and parent.specific_class is DownloadIndexPage)

    def is_routing_variant(self):
        """A download page nested under another is a routing target, reached only through its parent."""
        parent = self.get_parent() if self.pk else None
        return bool(parent and parent.specific_class is DownloadPage)

    @property
    def noindex(self):
        return self.is_routing_variant()

    def get_sitemap_urls(self, request=None):
        return [] if self.is_routing_variant() else super().get_sitemap_urls(request)

    def clean(self):
        super().clean()
        if errors := self.clean_image_alt_text():
            raise ValidationError(errors)
        if self.show_all_android_download_options and self.platform != "android":
            raise ValidationError({"show_all_android_download_options": "Only Android download pages can show all Android download options."})

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        context["platforms"] = dict(self.PLATFORM_CHOICES)
        platform_links = {
            "windows": "/browsers/desktop/windows",
            "mac": "/browsers/desktop/mac",
            "linux": "/browsers/desktop/linux",
            "android": "/browsers/mobile/android",
            "ios": "/browsers/mobile/ios",
            "chromebook": "/browsers/desktop/chromebook",
        }
        # A routing variant nests under another download page, so list the index's pages.
        index = DownloadIndexPage.objects.ancestor_of(self).last() or self.get_parent()
        children = index.get_children().filter(downloadpage__isnull=False).live().public().specific()
        for page in children:
            platform_links[page.platform] = page.get_url()
        context["platform_links"] = platform_links
        return context


class SmartLinkIndexPage(AbstractSpringfieldCMSPage):
    """Holds the smart links. Nothing is published at the index itself."""

    subpage_types = ["cms.SmartLinkPage"]

    def serve(self, request):
        return redirect(reverse("firefox"))

    def serve_preview(self, request, *args, **kwargs):
        return redirect(reverse("firefox"))

    def get_sitemap_urls(self, request=None):
        """Nothing is published here; the URL only redirects away."""
        return []


class SmartLinkPage(RoutingMixin, AbstractSpringfieldCMSPage):
    """A link that resolves, at click time, to the best destination for the visitor.

    Under the index, a smart link hosts the rules and renders the page a visitor gets when
    no rule matched them. Nested under one, it is a single outcome: where it names a
    destination the page opens that screen, and where it names none the page itself is
    what the visitor gets.

    Responses are never cached, so rules may be matched on anything the request carries
    rather than only on what the CDN keys on.
    """

    parent_page_types = ["cms.SmartLinkIndexPage", "cms.SmartLinkPage"]
    routing_target_page_types = ["cms.SmartLinkPage"]
    template = "cms/smart_link_page.html"

    destination = models.CharField(
        max_length=100,
        blank=True,
        choices=destination_choices,
        verbose_name="Destination",
        help_text=(
            "The screen in Firefox for desktop to open for a visitor who reaches this outcome. "
            "Leave empty to show this page to them instead. Used only on an outcome nested under "
            "a smart link; it is ignored on the smart link itself, which is the page everyone else gets."
        ),
    )
    content = StreamField(
        [
            ("section", SectionBlock()),
        ],
        use_json_field=True,
        null=True,
        blank=True,
    )

    content_panels = AbstractSpringfieldCMSPage.content_panels + [
        FieldPanel("destination"),
        FieldPanel("content"),
    ]

    class Meta:
        verbose_name = "Smart Link"
        verbose_name_plural = "Smart Links"

    def __str__(self):
        return f"SmartLinkPage: {self.title} - {self.locale}"

    @classmethod
    def get_routing_trigger(cls):
        """Every visitor is armed; rules are matched on the server."""
        return OrganicArmingCondition()

    @classmethod
    def get_routing_server_signals(cls):
        """Everything the server can read, since no response on this surface is cached."""
        return set(SERVER_SIGNALS)

    def is_routing_canonical(self):
        """A smart link directly under the index hosts rules; its outcomes don't."""
        parent = self.get_parent() if self.pk else None
        return bool(parent and parent.specific_class is SmartLinkIndexPage)

    def is_routing_variant(self):
        """A smart link nested under another is an outcome, reached only through its parent."""
        parent = self.get_parent() if self.pk else None
        return bool(parent and parent.specific_class is SmartLinkPage)

    @property
    def noindex(self):
        return True

    def get_sitemap_urls(self, request=None):
        return []

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        # Only an outcome opens a screen. A visitor reaches the smart link itself because
        # no rule matched them, or because routing is paused, and opening a screen on any
        # of those would defeat the point. None too where the destination is unset or has
        # been withdrawn; the template then renders the page alone.
        context["uitour_destination"] = get_destination(self.destination) if self.is_routing_variant() else None
        return context

    def serve(self, request, *args, **kwargs):
        """Serve as routing decides, and let nothing on this surface be cached.

        An outcome is decided per visitor, so a shared cache would hand one visitor's
        outcome to the next.
        """
        response = super().serve(request, *args, **kwargs)
        add_never_cache_headers(response)
        return response


class ThanksPage(UTMParamsMixin, QRCodeFloatingSnippetMixin, AbstractSpringfieldCMSPage):
    """A thank you page displayed after the user downloads Firefox."""

    ftl_files = ["firefox/download/desktop"]

    notification = StreamField(
        [
            ("notification", NotificationBlock()),
        ],
        max_num=2,
        use_json_field=True,
        null=True,
        blank=True,
        help_text="Up to two notifications shown above the page's main content.",
    )
    content = StreamField(
        [
            ("section", SectionBlock(allow_uitour=False)),
            ("download_support", DownloadSupportBlock()),
            (
                "banner_snippet",
                LocalizedLiveSnippetChooserBlock(
                    target_model="cms.BannerSnippet",
                    template="cms/snippets/banner-snippet.html",
                    label="Banner Snippet",
                ),
            ),
        ],
        use_json_field=True,
    )

    content_panels = AbstractSpringfieldCMSPage.content_panels + [
        FieldPanel("notification"),
        FieldPanel("content"),
        *QRCodeFloatingSnippetMixin.floating_qr_panels,
    ]

    settings_panels = AbstractSpringfieldCMSPage.settings_panels

    search_fields = AbstractSpringfieldCMSPage.search_fields + [
        index.SearchField("notification"),
        index.SearchField("content"),
    ]

    override_translatable_fields = [
        *QRCodeFloatingSnippetMixin.override_translatable_fields,
    ]

    def __str__(self):
        return f"ThanksPage: {self.title} - {self.locale}"

    def clean(self):
        super().clean()
        max_notifications = self.notification.stream_block.meta.max_num
        if max_notifications is not None and len(self.notification) > max_notifications:
            raise ValidationError(f"Up to {max_notifications} notifications are allowed.")
        content_block_types = [block.block_type for block in self.content]
        if "download_support" not in content_block_types:
            raise ValidationError("The 'Download Support Message' block is required.")
        first_block = self.content[0]
        if first_block.block_type != "section":
            raise ValidationError("The first block must be a 'Section' block.")
        if first_block.value["settings"].get("show_to", {}).get("platforms"):
            section_blocks = [block for block in self.content if block.block_type == "section"]
            covered_platforms = set()
            for block in section_blocks:
                if platforms := block.value["settings"].get("show_to", {}).get("platforms"):
                    covered_platforms.update(platforms)
            if not {"windows", "osx", "linux", "android", "ios", "unsupported", "other-os"}.issubset(covered_platforms):
                raise ValidationError(
                    "When using conditional display in sections, all platform conditions "
                    "('Windows', 'macOS', 'Linux', 'Android', 'iOS', 'Other OS Users', and 'Unsupported OS Users') must be included."
                )

    def get_utm_campaign(self):
        return self.get_stub_attribution_utm_campaign() or "firefox-download-thanks"

    def get_template(self, request, *args, **kwargs):
        if request.GET.get("s") == "direct":
            return "firefox/download/rtamo.html"

        return "cms/thanks_page.html"

    @property
    def noindex(self):
        return True


class ArticleIndexPage(UTMParamsMixin, AbstractSpringfieldCMSPage):
    default_type_scale = TypeScale.COMPACT

    subpage_types = ["cms.ArticleDetailPage", "cms.ArticleThemePage"]

    sub_title = models.CharField(
        max_length=255,
        blank=True,
    )
    other_articles_heading = RichTextField(features=HEADING_TEXT_FEATURES)
    other_articles_subheading = RichTextField(features=HEADING_TEXT_FEATURES, blank=True)
    show_sibling_detail_pages = models.BooleanField(
        default=False,
        help_text=(
            "If checked, ArticleDetailPage siblings of this index page are included "
            "in the article listing alongside its children. Enable for index pages "
            "whose detail pages are siblings. Disable for index pages whose detail "
            "pages are children."
        ),
    )

    # NOTE: stored DB value remains "sticker_card" for backwards compatibility.
    INDEX_CARD_PICTOGRAM = "sticker_card"
    INDEX_CARD_OUTLINE = "outline_card"
    INDEX_CARD_ILLUSTRATION = "illustration_card"

    INDEX_CARD_TYPE_CHOICES = (
        (INDEX_CARD_PICTOGRAM, "Pictogram card"),
        (INDEX_CARD_OUTLINE, "Outline card"),
        (INDEX_CARD_ILLUSTRATION, "Illustration card"),
    )

    index_card_type = models.CharField(
        max_length=20,
        choices=INDEX_CARD_TYPE_CHOICES,
        default=INDEX_CARD_PICTOGRAM,
        help_text="Controls the card style used in the article listing.",
    )

    content_panels = AbstractSpringfieldCMSPage.content_panels + [
        FieldPanel("sub_title"),
        FieldPanel("other_articles_heading"),
        FieldPanel("other_articles_subheading"),
    ]

    settings_panels = AbstractSpringfieldCMSPage.settings_panels + [
        FieldPanel("show_sibling_detail_pages"),
        FieldPanel("index_card_type"),
    ]

    search_fields = AbstractSpringfieldCMSPage.search_fields + [
        index.SearchField("sub_title"),
        index.SearchField("other_articles_subheading"),
        index.SearchField("other_articles_heading"),
    ]

    override_translatable_fields = [
        *AbstractSpringfieldCMSPage.override_translatable_fields,
    ]

    def __str__(self):
        return f"ArticleIndexPage: {self.title} - {self.locale}"

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)

        child_ids = self.get_children().live().public().values_list("pk", flat=True)

        # Sometimes, when an ArticleIndexPage exists at the same hierarchical level as
        # ArticleDetailPage, we want to include those ArticleDetailPages on the
        # ArticleIndexPage; other times we do not. Make the determination based
        # on the show_sibling_detail_pages field.
        if self.show_sibling_detail_pages:
            sibling_ids = self.get_siblings(inclusive=False).live().public().values_list("pk", flat=True)
        else:
            sibling_ids = []

        all_articles = ArticleDetailPage.objects.filter(pk__in=[*child_ids, *sibling_ids]).order_by("-first_published_at")

        featured_articles = [page for page in all_articles if page.featured]
        list_articles = [page for page in all_articles if not page.featured]

        context["featured_articles"] = featured_articles
        context["list_articles"] = list_articles
        return context


class ArticleDetailPageForm(WagtailAdminPageForm):
    """Admin form for ArticleDetailPage that requires article text on pages without a hero."""

    def clean(self):
        cleaned_data = super().clean()
        # A field that failed its own validation is missing from cleaned_data; skip so it isn't flagged twice.
        if {"hero", "content"} <= cleaned_data.keys() and not cleaned_data["hero"] and not cleaned_data["content"]:
            self.add_error("content", "Add article text, or a hero.")
        return cleaned_data


ARTICLE_LANDING_BLOCKS = [
    ("section", SectionBlock(allow_uitour=True)),
    ("showcase", ShowcaseBlock(allow_tabs=True)),
    ("carousel", CarouselBlock()),
    ("cards_list", CardsListBlock(template="cms/blocks/sections/cards-list-section.html", allow_uitour=True)),
    ("media_content", MediaContentBlock(template="cms/blocks/sections/media-content-section.html")),
    ("banner", BannerBlock(allow_uitour=True)),
    ("kit_banner", KitBannerBlock(allow_uitour=True)),
    ("button_row", ButtonRowBlock(allow_uitour=True)),
]


class ArticleDetailPage(ImageAltTextMixin, PreFooterImageMixin, UTMParamsMixin, AbstractSpringfieldCMSPage):
    default_type_scale = TypeScale.COMPACT

    parent_page_types = ["cms.ArticleThemePage", "cms.ArticleIndexPage"]
    image_alt_fields = ("featured_image", "image")
    base_form_class = ArticleDetailPageForm

    featured = models.BooleanField(
        default=False,
        help_text="Check to set as a featured article on the index page.",
    )
    featured_image = models.ForeignKey(
        "cms.SpringfieldImage",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="A portrait-oriented image used in featured article cards.",
    )
    featured_image_alt = models.CharField(
        max_length=255,
        blank=True,
        help_text="Text for screen readers describing the image.",
    )
    featured_image_dark_mode = models.ForeignKey(
        "cms.SpringfieldImage",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Optional dark mode variant of the featured image.",
    )
    featured_image_mobile = models.ForeignKey(
        "cms.SpringfieldImage",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Optional mobile variant of the featured image.",
    )
    featured_image_dark_mode_mobile = models.ForeignKey(
        "cms.SpringfieldImage",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Optional dark mode mobile variant of the featured image.",
    )
    tag = models.ForeignKey(
        "cms.Tag",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="articles",
    )
    link_text = models.CharField(
        default="Read more",
        help_text="Custom text for the 'Read more' link on article cards.",
    )
    sticker = models.ForeignKey(
        "cms.SpringfieldImage",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="A pictogram image used in article cards.",
    )
    sticker_dark_mode = models.ForeignKey(
        "cms.SpringfieldImage",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Optional dark mode variant of the pictogram.",
    )
    sticker_mobile = models.ForeignKey(
        "cms.SpringfieldImage",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Optional mobile variant of the pictogram.",
    )
    sticker_dark_mode_mobile = models.ForeignKey(
        "cms.SpringfieldImage",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Optional dark mode mobile variant of the pictogram.",
    )
    icon = models.CharField(
        max_length=100,
        blank=True,
        default="",
        help_text="Optional icon to display on icon article cards.",
    )
    index_page_heading = models.CharField(
        blank=True,
        help_text="Custom heading to be used on the index page card.",
    )
    description = RichTextField(
        blank=True,
        features=HEADING_TEXT_FEATURES,
        help_text="A short description used on the index page.",
    )

    hero = StreamField(
        [
            ("intro", IntroBlock(allow_uitour=True)),
        ],
        use_json_field=True,
        blank=True,
        null=True,
        help_text="Optional. Replaces the page title and article image. "
        "Add more than one Intro only for different audiences, using display conditions.",
    )
    landing_content = StreamField(
        ARTICLE_LANDING_BLOCKS,
        use_json_field=True,
        blank=True,
        null=True,
        verbose_name="Landing sections",
        help_text="Optional sections between the hero and the article text. Needs a hero.",
    )
    image = models.ForeignKey(
        "cms.SpringfieldImage",
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        help_text="Not shown when the page has a hero.",
    )
    image_alt = models.CharField(
        max_length=255,
        blank=True,
        help_text="Text for screen readers describing the image.",
    )
    image_dark_mode = models.ForeignKey(
        "cms.SpringfieldImage",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Optional dark mode variant of the article image.",
    )
    image_mobile = models.ForeignKey(
        "cms.SpringfieldImage",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Optional mobile variant of the article image.",
    )
    image_dark_mode_mobile = models.ForeignKey(
        "cms.SpringfieldImage",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Optional dark mode mobile variant of the article image.",
    )
    content = StreamField(
        [
            ("text", RichTextBlock(features=settings.WAGTAIL_RICHTEXT_FEATURES_FULL)),
            ("video", VideoBlock()),
            ("button_row", ButtonRowBlock()),
            ("comparison_table", ComparisonTableBlock()),
            ("browser_comparison_table", BrowserComparisonTableBlock()),
        ],
        use_json_field=True,
        blank=True,
        verbose_name="Article text",
        help_text="Optional long-form text, shown in the reading column.",
    )
    related_articles = StreamField(
        [
            ("related_articles_list", RelatedArticlesListBlock()),
        ],
        use_json_field=True,
        null=True,
        blank=True,
        max_num=1,
    )
    closing_cta = StreamField(
        [
            ("banner", BannerBlock(allow_uitour=True)),
            ("kit_banner", KitBannerBlock(allow_uitour=True)),
        ],
        use_json_field=True,
        blank=True,
        null=True,
        max_num=1,
        help_text="Optional call to action at the end of the page.",
    )
    show_pre_footer = models.BooleanField(
        default=True,
        verbose_name="Show Pre-Footer",
        help_text="If true, the page will display the default pre-footer section.",
    )

    content_panels = [
        *WagtailBasePage.content_panels,
        MultiFieldPanel(
            [
                FieldPanel("image"),
                FieldPanel("image_alt"),
                FieldRowPanel(
                    [
                        FieldPanel("image_dark_mode"),
                        FieldPanel("image_mobile"),
                        FieldPanel("image_dark_mode_mobile"),
                    ]
                ),
            ],
            heading="Article Image",
            classname="collapsed",
        ),
        FieldPanel("hero"),
        FieldPanel("landing_content"),
        FieldPanel("content"),
        FieldPanel("related_articles"),
        FieldPanel("closing_cta"),
        InlinePanel("pencil_banner_placements", label="Pencil Banners"),
    ]

    settings_panels = [
        FieldPanel("internal_title"),
        *AbstractSpringfieldCMSPage.settings_panels,
        MultiFieldPanel(
            [
                FieldPanel("featured"),
                FieldPanel("tag"),
                FieldPanel("featured_image"),
                FieldPanel("featured_image_alt"),
                MultiFieldPanel(
                    [
                        FieldRowPanel(
                            [
                                FieldPanel("featured_image_dark_mode"),
                                FieldPanel("featured_image_mobile"),
                                FieldPanel("featured_image_dark_mode_mobile"),
                            ]
                        )
                    ],
                    heading="Featured Image Variants",
                    classname="collapsed",
                ),
                FieldPanel("sticker"),
                MultiFieldPanel(
                    [
                        FieldRowPanel(
                            [
                                FieldPanel("sticker_dark_mode"),
                                FieldPanel("sticker_mobile"),
                                FieldPanel("sticker_dark_mode_mobile"),
                            ]
                        )
                    ],
                    heading="Pictogram Variants",
                    classname="collapsed",
                ),
                FieldPanel(
                    "icon",
                    widget=ThumbnailRadioSelect(
                        choices=_icon_choice_widget.choices,
                        thumbnail_mapping=_icon_choice_widget.thumbnail_mapping,
                        thumbnail_size=20,
                    ),
                ),
                FieldPanel("link_text"),
                FieldPanel("index_page_heading"),
                FieldPanel("description"),
            ],
            heading="Index Page Settings",
        ),
        MultiFieldPanel(
            [
                FieldPanel("show_pre_footer"),
                *PreFooterImageMixin.pre_footer_image_panels,
            ],
            heading="Pre-footer",
        ),
    ]

    search_fields = AbstractSpringfieldCMSPage.search_fields + [
        index.SearchField("description"),
        index.SearchField("hero"),
        index.SearchField("landing_content"),
        index.SearchField("content"),
        index.SearchField("closing_cta"),
    ]

    override_translatable_fields = [
        *AbstractSpringfieldCMSPage.override_translatable_fields,
        SynchronizedField("pre_footer_image"),
    ]

    if TYPE_CHECKING:
        tag: Tag | None

    def __str__(self):
        return f"ArticleDetailPage: {self.title} - {self.locale}"

    def clean(self):
        super().clean()
        errors = self.clean_image_alt_text()
        if self.landing_content and not self.hero:
            errors["hero"] = "Add a hero to use landing sections."
        if errors:
            raise ValidationError(errors)

    def get_tag(self) -> Tag | None:
        if self.tag:
            return self.tag.get_localized()
        return None

    @property
    def pencil_banners(self):
        placements = self.pencil_banner_placements.select_related("snippet").order_by("sort_order")
        snippets = [placement.snippet.get_localized() for placement in placements]
        # get_localized() can return None if the snippet isn't translated and published
        return [snippet for snippet in snippets if snippet]


class ArticleThemePage(UTMParamsMixin, AbstractSpringfieldCMSPage):
    """A page that displays articles related to a specific theme."""

    upper_content = StreamField(
        [
            ("intro", IntroBlock()),
        ],
        use_json_field=True,
        blank=True,
        null=True,
    )

    content = StreamField(
        [
            ("intro", IntroBlock()),
            ("section", SectionBlock(require_heading=False)),
        ],
        use_json_field=True,
        default=list(),
    )

    content_panels = AbstractSpringfieldCMSPage.content_panels + [
        FieldPanel("upper_content"),
        FieldPanel("content"),
        InlinePanel("pencil_banner_placements", label="Pencil Banners"),
    ]

    settings_panels = AbstractSpringfieldCMSPage.settings_panels

    search_fields = AbstractSpringfieldCMSPage.search_fields + [
        index.SearchField("upper_content"),
        index.SearchField("content"),
    ]

    override_translatable_fields = [
        *AbstractSpringfieldCMSPage.override_translatable_fields,
    ]

    def __str__(self):
        return f"ArticleThemePage: {self.title} - {self.locale}"

    @property
    def pencil_banners(self):
        placements = self.pencil_banner_placements.select_related("snippet").order_by("sort_order")
        snippets = [placement.snippet.get_localized() for placement in placements]
        # get_localized() can return None if the snippet isn't translated and published
        return [snippet for snippet in snippets if snippet]


UPPER_FREEFORM_PAGE_BLOCKS = get_freeform_page_blocks(allow_uitour=True, allow_kit_intro=True)
LOWER_FREEFORM_PAGE_BLOCKS = get_freeform_page_blocks(allow_uitour=True, allow_kit_intro=False)
SYNCED_BLOCK = ("synced_block", SyncedBlockChooserBlock(label="Synced Block", group="Main"))


class FreeFormPage2026Form(WagtailAdminPageForm):
    """Admin form for FreeFormPage2026 that checks its synced blocks and the blocks above the page's main heading on
    every editor or API save."""

    STREAM_FIELDS = ("upper_content", "content")

    def clean(self):
        cleaned_data = super().clean()
        # A partial API update leaves out the stream area it doesn't change, so check that area as saved.
        areas = {name: cleaned_data.get(name) if name in self.fields else getattr(self.instance, name) for name in self.STREAM_FIELDS}
        errors = synced_block_anchor_errors(areas["upper_content"], areas["content"])
        # Saving a draft defers required fields, and with them the main heading check, so an editor can save unfinished work.
        if not self.is_deferred_validation:
            for field_name, block_errors in page_start_errors(areas["upper_content"], areas["content"]).items():
                for block_index, messages in block_errors.items():
                    errors.setdefault(field_name, {}).setdefault(block_index, []).extend(messages)
        for field_name, block_errors in errors.items():
            if field_name in self.fields:
                # One error per field, because the StreamField widget shows only the first.
                block_errors = {block_index: ValidationError(messages) for block_index, messages in block_errors.items()}
                self.add_error(field_name, StreamBlockValidationError(block_errors=block_errors))
            else:
                self.add_error(None, [message for messages in block_errors.values() for message in messages])
        return cleaned_data


class WhatsNewPage2026Form(RoutingPageForm, FreeFormPage2026Form):
    """Admin form for WhatsNewPage2026, with the routing checks and the Free Form page's checks on its stream areas."""


class BlocksToRenderMixin:
    """Gives a page with upper_content and content the blocks its template renders."""

    @cached_property
    def blocks_to_render(self):
        """upper_content and content as the page renders them, keyed by field name.

        Each item is (block, html_id_suffix, block_level, block_position). A synced block is replaced
        by the inner block of the live snippet for the active locale, and left out when nothing is
        live. html_id_suffix is "" for a snippet's first placement on the page and "-2", "-3", … for
        repeats, so HTML ids stay unique. The first heading block is level 1 and later ones level 2,
        except that a leading run of conditional heading blocks all get level 1. block_position
        numbers blocks by their place in the stream, counting left-out ones.
        """
        placement_counts = Counter()
        headings = 0
        leading_conditional_run = True
        rendered = {}
        for field_name in ("upper_content", "content"):
            # The page uses the split layout when upper_content renders anything.
            split = field_name == "upper_content" or bool(rendered["upper_content"])
            prefix = "upper-block-" if field_name == "upper_content" else "lower-block-" if split else "block-"
            rendered[field_name] = []
            for block_index, block in enumerate(getattr(self, field_name) or [], start=1):
                html_id_suffix = ""
                if block.block_type == "synced_block":
                    localized = block.value.get_localized() if block.value else None
                    block = localized.content[0] if localized and localized.content else None
                    if not block:
                        continue
                    placement_counts[localized.pk] += 1
                    if placement_counts[localized.pk] > 1:
                        html_id_suffix = f"-{placement_counts[localized.pk]}"

                # Blocks without a heading keep the layout's default level.
                block_level = 1 if split else None
                if getattr(block.value, "has_heading", False):
                    conditional = block.value.has_display_conditions
                    block_level = 1 if headings == 0 or (leading_conditional_run and conditional) else 2
                    headings += 1
                    leading_conditional_run = leading_conditional_run and conditional

                block_position = f"{prefix}{block_index}-{block.block_type}"
                rendered[field_name].append((block, html_id_suffix, block_level, block_position))
        return rendered


class PencilBannerPlacement(Orderable):
    page = ParentalKey("cms.FreeFormPage2026", on_delete=models.CASCADE, related_name="pencil_banner_placements")
    snippet = models.ForeignKey("cms.PencilBannerSnippet", on_delete=models.CASCADE, related_name="+")

    class Meta(Orderable.Meta):
        verbose_name = "Pencil Banner Placement"
        verbose_name_plural = "Pencil Banner Placements"

    panels = [
        FieldPanel("snippet"),
    ]

    api_fields = [
        APIField("snippet", writable=True),
    ]

    def __str__(self):
        return self.page.title + " -> " + self.snippet.title


class HomePagePencilBannerPlacement(Orderable):
    page = ParentalKey("cms.HomePage", on_delete=models.CASCADE, related_name="pencil_banner_placements")
    snippet = models.ForeignKey("cms.PencilBannerSnippet", on_delete=models.CASCADE, related_name="+")

    class Meta(Orderable.Meta):
        verbose_name = "Home Page Pencil Banner Placement"
        verbose_name_plural = "Home Page Pencil Banner Placements"

    panels = [
        FieldPanel("snippet"),
    ]

    def __str__(self):
        return self.page.title + " -> " + self.snippet.title


class ArticleThemePagePencilBannerPlacement(Orderable):
    page = ParentalKey("cms.ArticleThemePage", on_delete=models.CASCADE, related_name="pencil_banner_placements")
    snippet = models.ForeignKey("cms.PencilBannerSnippet", on_delete=models.CASCADE, related_name="+")

    class Meta(Orderable.Meta):
        verbose_name = "Article Theme Page Pencil Banner Placement"
        verbose_name_plural = "Article Theme Page Pencil Banner Placements"

    panels = [
        FieldPanel("snippet"),
    ]

    def __str__(self):
        return self.page.title + " -> " + self.snippet.title


class ArticleDetailPagePencilBannerPlacement(Orderable):
    page = ParentalKey("cms.ArticleDetailPage", on_delete=models.CASCADE, related_name="pencil_banner_placements")
    snippet = models.ForeignKey("cms.PencilBannerSnippet", on_delete=models.CASCADE, related_name="+")

    class Meta(Orderable.Meta):
        verbose_name = "Article Detail Page Pencil Banner Placement"
        verbose_name_plural = "Article Detail Page Pencil Banner Placements"

    panels = [
        FieldPanel("snippet"),
    ]

    def __str__(self):
        return self.page.title + " -> " + self.snippet.title


class FreeFormPage2026(
    BlocksToRenderMixin,
    PageThemeMixin,
    PreFooterImageMixin,
    PromotedPageMixin,
    UTMParamsMixin,
    QRCodeFloatingSnippetMixin,
    AbstractSpringfieldCMSPage,
):
    """A flexible 2026 page type with optional upper/lower split layout."""

    base_form_class = FreeFormPage2026Form

    upper_content = StreamField(
        SyncableStreamBlock([*UPPER_FREEFORM_PAGE_BLOCKS, SYNCED_BLOCK]),
        use_json_field=True,
        blank=True,
        null=True,
        help_text="Optional upper content. If present, the page will use a split layout.",
    )
    content = StreamField(
        SyncableStreamBlock([*LOWER_FREEFORM_PAGE_BLOCKS, SYNCED_BLOCK]),
        use_json_field=True,
        blank=True,
        null=True,
    )

    show_pre_footer = models.BooleanField(
        default=True,
        verbose_name="Show Pre-Footer",
        help_text="If true, the page will display the default pre-footer section.",
    )
    show_nav_cta = models.BooleanField(
        default=True,
        verbose_name="Show Navigation CTA",
        help_text="If true, the download button will appear in the navigation bar for this page. "
        "Only applicable if 'Show Navigation' is also enabled.",
    )
    show_navigation = models.BooleanField(
        default=True,
        verbose_name="Show Navigation",
        help_text="If true, the navigation menu will be displayed on this page's header bar.",
    )
    type_scale = models.CharField(
        max_length=20,
        choices=TypeScale.choices,
        default=TypeScale.REGULAR,
        verbose_name="Type scale",
        help_text=(
            "Compact uses smaller page headings, for pages that are mostly text sections (privacy, policy, explainers) "
            "or any page that should feel compact. Regular is for landing pages. Enterprise-themed pages always use Compact."
        ),
    )
    docs = RichTextField(
        blank=True,
        features=settings.WAGTAIL_RICHTEXT_FEATURES_FULL,
        help_text=(
            "Optional documentation about this page. Only used by Flare Docs demo pages "
            "to describe the block(s) or snippet(s) being demonstrated — leave blank on production pages."
        ),
    )

    content_panels = AbstractSpringfieldCMSPage.content_panels + [
        FieldPanel("upper_content"),
        FieldPanel("content"),
    ]

    api_fields = [
        APIField("upper_content", writable=True),
        APIField("content", writable=True),
        APIField("show_pre_footer", writable=True),
        APIField("pencil_banner_placements", writable=True),
    ]

    promote_panels = UTMParamsMixin.promote_panels + [
        *PromotedPageMixin.promoted_panels,
    ]

    settings_panels = AbstractSpringfieldCMSPage.settings_panels + [
        MultiFieldPanel(
            [
                *PageThemeMixin.theme_panels,
                FieldPanel("type_scale"),
            ],
            heading="Appearance",
        ),
        MultiFieldPanel(
            [
                FieldPanel("show_navigation"),
                FieldPanel("show_nav_cta"),
            ],
            heading="Navigation",
        ),
        MultiFieldPanel(
            [
                FieldPanel("show_pre_footer"),
                *PreFooterImageMixin.pre_footer_image_panels,
                InlinePanel("pencil_banner_placements", label="Pencil Banners"),
                *QRCodeFloatingSnippetMixin.floating_qr_panels,
            ],
            heading="Snippets",
        ),
    ]

    override_translatable_fields = [
        *QRCodeFloatingSnippetMixin.override_translatable_fields,
        SynchronizedField("pre_footer_image"),
    ]

    search_fields = AbstractSpringfieldCMSPage.search_fields + [
        index.SearchField("upper_content"),
        index.SearchField("content"),
    ]

    class Meta:
        verbose_name = "Free Form 2026 Page"
        verbose_name_plural = "Free Form 2026 Pages"

    def __str__(self):
        return f"FreeFormPage2026: {self.title} - {self.locale}"

    @property
    def pencil_banners(self):
        placements = self.pencil_banner_placements.select_related("snippet").order_by("sort_order")
        snippets = [placement.snippet.get_localized() for placement in placements]
        # get_localized() can return None if the snippet isn't translated and published
        return [snippet for snippet in snippets if snippet]

    def get_type_scale(self):
        if self.type_scale == TypeScale.COMPACT:
            return TypeScale.COMPACT
        return super().get_type_scale()

    def clean(self):
        super().clean()
        if self.theme == ENTERPRISE_THEME and self.show_pre_footer:
            raise ValidationError({"show_pre_footer": "Enterprise-themed pages cannot show the pre-footer section."})


class WhatsNewIndexPage(AbstractSpringfieldCMSPage):
    """Index page for the Whats New pages that redirect to the latest version's What's New Page."""

    # Empty parent page types will prevent this page from being created from the Wagtail admin
    # Only one instance of this page should exist
    # When a HomePage is implemented, this page should be moved to be a child of HomePage
    # parent_page_types = []
    subpage_types = ["cms.WhatsNewPage2026"]

    class Meta:
        verbose_name = "What's New Index Page"
        verbose_name_plural = "What's New Index Pages"

    def __str__(self):
        return f"WhatsNewIndexPage: {self.title} - {self.locale}"

    def serve(self, request):
        queryset = (
            self.get_children()
            .live()
            .public()
            .annotate(version=F("whatsnewpage2026__version"))
            .filter(slug=F("version"), slug__regex=r"^\d+$")
            .order_by("-version")
            .specific()
        )
        latest_version = firefox_desktop.latest_major_version("release")
        if latest_version:
            queryset = queryset.filter(version__lte=latest_version)
        latest_whats_new = queryset.first()
        if latest_whats_new:
            url = request.build_absolute_uri(latest_whats_new.get_url(request))
            if request.GET.get("from_main_nav"):
                url += "?from_main_nav=true"
            return redirect(url)
        active_language = normalize_language(translation.get_language()) or settings.LANGUAGE_CODE
        return redirect(f"/{active_language}/")


class WhatsNewPage2026(
    BlocksToRenderMixin, RoutingMixin, PageThemeMixin, PreFooterImageMixin, UTMParamsMixin, QRCodeFloatingSnippetMixin, AbstractSpringfieldCMSPage
):
    """A 2026 version of the What's New page with optional upper/lower split layout."""

    default_type_scale = TypeScale.COMPACT

    # Routing target variants are nested child WhatsNewPage2026 pages, so the type can
    # host itself. The index's "latest version" query reads only its *direct* children,
    # so these grandchildren never interfere with it.
    parent_page_types = ["cms.WhatsNewIndexPage", "cms.WhatsNewPage2026"]
    subpage_types = ["cms.WhatsNewPage2026"]

    ftl_files = ["firefox/whatsnew/evergreen"]

    version = models.CharField(
        max_length=10,
        help_text="The version of Firefox this What's New page refers to, or 'general' for a non-version-specific page.",
    )
    upper_content = StreamField(
        UPPER_FREEFORM_PAGE_BLOCKS,
        use_json_field=True,
        blank=True,
        null=True,
        help_text="Optional upper content. If present, the page will use a split layout.",
    )
    content = StreamField(
        LOWER_FREEFORM_PAGE_BLOCKS,
        use_json_field=True,
    )

    base_form_class = WhatsNewPage2026Form

    content_panels = [
        FieldPanel("title"),
        FieldPanel("internal_title"),
        TitleFieldPanel("version", placeholder="123"),
        FieldPanel("upper_content"),
        FieldPanel("content"),
    ]

    settings_panels = AbstractSpringfieldCMSPage.settings_panels + [
        MultiFieldPanel(
            [
                *PageThemeMixin.theme_panels,
            ],
            heading="Appearance",
        ),
        MultiFieldPanel(
            [
                *PreFooterImageMixin.pre_footer_image_panels,
                *QRCodeFloatingSnippetMixin.floating_qr_panels,
            ],
            heading="Snippets",
        ),
    ]

    override_translatable_fields = [
        *QRCodeFloatingSnippetMixin.override_translatable_fields,
        SynchronizedField("version", overridable=False),
        SynchronizedField("pre_footer_image"),
    ]

    search_fields = AbstractSpringfieldCMSPage.search_fields + [
        index.SearchField("upper_content"),
        index.SearchField("content"),
    ]

    class Meta:
        indexes = [
            models.Index(fields=["version"]),
        ]
        verbose_name = "What's New 2026 Page"
        verbose_name_plural = "What's New 2026 Pages"

    def __str__(self):
        return f"WhatsNewPage2026: {self.title} - {self.locale}"

    def get_utm_campaign(self):
        return self.get_stub_attribution_utm_campaign() or f"whatsnew-{self.version}"

    @property
    def noindex(self):
        return True

    # -- User Routing adoption surface. Enablement is a `user_routing`
    # -- waffle switch flip, kept off by default; this ships dark. --

    # Rule targets are always nested WhatsNewPage2026 variants, so scope the target
    # chooser to that type; the descendant guard remains the correctness backstop.
    routing_target_page_types = ["cms.WhatsNewPage2026"]

    @classmethod
    def get_routing_trigger(cls):
        """Routing arms only on Firefox's just-updated flow (``?utm_source=update``).

        Value-matching, not presence: ``utm_source`` doubles as an available URL
        signal, so the surface must fire for the update flow alone and stay dark for
        any other ``utm_source`` value.
        """
        return QueryParamValueArmingCondition("utm_source", {"update"})

    def is_routing_canonical(self):
        """WNP's canonicals are the direct children of the What's New index page."""
        parent = self.get_parent() if self.pk else None
        return bool(parent and isinstance(parent.specific, WhatsNewIndexPage))


class SmartWindowPage(ImageAltTextMixin, PromotedPageMixin, UTMParamsMixin, AbstractSpringfieldCMSPage):
    """A page to promote Smart Window"""

    ALLOWED_TERRITORIES = {"US", "CA", "FR", "GB"}
    ALLOWED_TERRITORIES_OPTION = "allowed_territories"
    ALLOWED_TERRITORIES_LABEL = "US, Canada, France, and UK only"
    image_alt_fields = ("image",)

    analytics_id_fields = (
        "nav_button_uid",
        "intro_button_uid",
        "waitlist_submit_uid",
        "nav_download_button_uid",
        "intro_download_button_uid",
        "update_button_uid",
    )

    heading_text = RichTextField(features=HEADING_TEXT_FEATURES)
    subheading_text = RichTextField(features=HEADING_TEXT_FEATURES)

    animation = models.URLField(blank=True, validators=[validate_animation_url], help_text="Link to a webm video from assets.mozilla.net.")
    animation_alt = models.CharField(max_length=255, blank=True, help_text="Text for screen readers describing the video.")
    image = models.ForeignKey(
        "cms.SpringfieldImage", on_delete=models.PROTECT, related_name="+", help_text="Used as fallback if an animation is provided."
    )
    image_alt = models.CharField(
        max_length=255,
        blank=True,
        help_text="Text for screen readers describing the image.",
    )
    image_dark_mode = models.ForeignKey(
        "cms.SpringfieldImage",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Optional dark mode variant of the image.",
    )
    image_mobile = models.ForeignKey(
        "cms.SpringfieldImage",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Optional mobile variant of the image.",
    )
    image_dark_mode_mobile = models.ForeignKey(
        "cms.SpringfieldImage",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Optional dark mode mobile variant of the image.",
    )

    content = StreamField(
        LOWER_FREEFORM_PAGE_BLOCKS,
        use_json_field=True,
    )

    # TODO: remove this field. This was kept here to avoid a rename migration.
    waitlist_button_label = models.CharField(default="Try Smart Window", max_length=255)
    show_smart_window_button = models.CharField(
        max_length=20,
        choices=(
            ("all", "Show to all users"),
            (ALLOWED_TERRITORIES_OPTION, ALLOWED_TERRITORIES_LABEL),
            ("never", "Never show to any users"),
        ),
        default=ALLOWED_TERRITORIES_OPTION,
        help_text="Controls whether the 'Try Smart Window' button is shown on the page. When not available, the Waitlist form is shown instead.",
    )
    smart_window_button_label = models.CharField(max_length=255, default="Try Smart Window")
    nav_button_uid = models.UUIDField(default=uuid.uuid4, help_text="Unique identifier for the Header Smart Window button.")
    intro_button_uid = models.UUIDField(default=uuid.uuid4, help_text="Unique identifier for the Intro Smart Window button.")
    redirect_page = models.ForeignKey(
        "cms.SmartWindowExplainerPage",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The page users will be taken to after clicking the Smart Window button.",
    )

    waitlist_submit_uid = models.UUIDField(default=uuid.uuid4, help_text="Unique identifier for the Waitlist form submit button.")
    form_submit_label = models.CharField(max_length=255, default="Join the Waitlist")
    thank_you_heading = RichTextField(features=HEADING_TEXT_FEATURES, default='<p data-block-key="abcdef">You’re on the list!</p>')
    thank_you_message = RichTextField(features=HEADING_TEXT_FEATURES, default='<p data-block-key="abcdef">Thank you!</p>')
    privacy_notice = RichTextField(
        features=HEADING_TEXT_FEATURES,
        default='<p data-block-key="abcdef">I’m okay with Mozilla handling my info as explained in this '
        '<a href="https://www.mozilla.org/privacy/websites/">Privacy Notice</a>.</p>',
    )
    mobile_message = RichTextField(
        features=HEADING_TEXT_FEATURES,
        default='<p data-block-key="abcdef">This experience is only available on desktop. Please open this page on your computer.</p>',
    )

    download_button_label = models.CharField(max_length=255, default="Download Firefox", help_text="Label for the button to download Firefox.")
    nav_download_button_uid = models.UUIDField(default=uuid.uuid4, help_text="Unique identifier for the Header Download Firefox button.")
    intro_download_button_uid = models.UUIDField(default=uuid.uuid4, help_text="Unique identifier for the Intro Download Firefox button.")

    update_button_label = models.CharField(
        max_length=255, default="How to update Firefox", help_text="Label for the button that appears if the user needs to update Firefox."
    )
    update_button_uid = models.UUIDField(
        default=uuid.uuid4, help_text="Unique identifier for the Update Firefox button that appears if the user needs to update."
    )
    update_instructions = RichTextField(
        features=HEADING_TEXT_FEATURES,
        default="<p data-block-key='abcdef'>Before you can try Smart Window, you’ll need to download the latest version of Firefox.</p>",
        help_text="Instructions displayed to the user if they need to update Firefox before trying Smart Window.",
    )
    update_link = models.URLField(
        default="https://support.mozilla.org/en-US/products/firefox/installation-and-updates",
        help_text="URL for the update Firefox instructions page.",
    )
    copy_to_clipboard_label = models.CharField(
        max_length=255, default="Copy link to page", help_text="Label for the button that copies the page link to the clipboard."
    )
    copy_success_label = models.CharField(
        max_length=255, default="Copied", help_text="Label displayed when the link is successfully copied to the clipboard."
    )
    post_download_instructions = RichTextField(
        features=HEADING_TEXT_FEATURES,
        blank=True,
        default="<p data-block-key='abcdef'>Return to this page after updating Firefox to unlock access to Smart Window BETA.</p>",
        help_text="Instructions displayed to the user for next steps after downloading Firefox.",
    )

    content_panels = AbstractSpringfieldCMSPage.content_panels + [
        MultiFieldPanel(
            [
                FieldPanel("heading_text"),
                FieldPanel("subheading_text"),
                FieldPanel("animation"),
                FieldPanel("animation_alt"),
                FieldPanel("image"),
                FieldPanel("image_alt"),
                FieldRowPanel(
                    [
                        FieldPanel("image_dark_mode"),
                        FieldPanel("image_mobile"),
                        FieldPanel("image_dark_mode_mobile"),
                    ],
                    heading="Image Variants",
                ),
            ],
            heading="Intro",
        ),
        MultiFieldPanel(
            [
                FieldPanel("show_smart_window_button"),
                FieldPanel("smart_window_button_label"),
                FieldPanel("nav_button_uid"),
                FieldPanel("intro_button_uid"),
                FieldPanel("redirect_page"),
                FieldPanel("mobile_message"),
            ],
            heading="Smart Window Button",
        ),
        MultiFieldPanel(
            [
                FieldPanel("thank_you_heading"),
                FieldPanel("thank_you_message"),
                FieldPanel("form_submit_label"),
                FieldPanel("waitlist_submit_uid"),
                FieldPanel("privacy_notice"),
            ],
            heading="Waitlist Form",
        ),
        MultiFieldPanel(
            [
                FieldPanel("download_button_label"),
                FieldPanel("nav_download_button_uid"),
                FieldPanel("intro_download_button_uid"),
                FieldPanel("update_button_label"),
                FieldPanel("update_button_uid"),
                FieldPanel("update_instructions"),
                FieldPanel("update_link"),
                FieldPanel("copy_to_clipboard_label"),
                FieldPanel("copy_success_label"),
                FieldPanel("post_download_instructions"),
            ],
            heading="Download and Update Buttons",
        ),
        FieldPanel("content"),
    ]

    promote_panels = UTMParamsMixin.promote_panels + [
        *PromotedPageMixin.promoted_panels,
    ]

    settings_panels = AbstractSpringfieldCMSPage.settings_panels

    search_fields = AbstractSpringfieldCMSPage.search_fields + [
        index.SearchField("heading_text"),
        index.SearchField("subheading_text"),
        index.SearchField("content"),
        index.SearchField("mobile_message"),
        index.SearchField("thank_you_heading"),
        index.SearchField("thank_you_message"),
        index.SearchField("privacy_notice"),
        index.SearchField("update_instructions"),
        index.SearchField("post_download_instructions"),
    ]

    override_translatable_fields = [
        *AbstractSpringfieldCMSPage.override_translatable_fields,
    ]

    class Meta:
        verbose_name = "Smart Window Page"
        verbose_name_plural = "Smart Window Pages"

    def __str__(self):
        return f"SmartWindowPage: {self.title} - {self.locale}"

    def clean(self):
        super().clean()
        errors = self.clean_image_alt_text()
        if self.animation and not self.animation_alt:
            errors["animation_alt"] = "An alt text description is required when an animation URL is provided."
        if errors:
            raise ValidationError(errors)

    def serve(self, request, *args, **kwargs):
        if request.GET.get("v") == "product":
            if child := self.get_children().live().public().filter(slug="start").first():
                return redirect(child.get_url(request))

        response = super().serve(request, *args, **kwargs)
        if self.show_smart_window_button == self.ALLOWED_TERRITORIES_OPTION:
            add_never_cache_headers(response)
        return response

    def get_utm_campaign(self):
        return self.get_stub_attribution_utm_campaign() or "smart_window"

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        context["ui_tour_class"] = UI_TOUR_CLASSES[UITOUR_BUTTON_SMART_WINDOW]
        context["redirect_url"] = self.redirect_page.get_url() if self.redirect_page else None
        context["override_view"] = request.GET.get("view")

        # ?view=waitlist forces waitlist regardless of geo
        if context["override_view"] == "waitlist":
            context["show_try_smart_window"] = False
        else:
            country = get_country_from_request(request)
            context["show_try_smart_window"] = self.show_smart_window_button == "all" or (
                self.show_smart_window_button == self.ALLOWED_TERRITORIES_OPTION and country in self.ALLOWED_TERRITORIES
            )
        return context


class SmartWindowExplainerPage(UTMParamsMixin, AbstractSpringfieldCMSPage):
    """A Smart Window themed page"""

    default_type_scale = TypeScale.COMPACT

    upper_content = StreamField(
        LOWER_FREEFORM_PAGE_BLOCKS,
        use_json_field=True,
    )
    content = StreamField(
        LOWER_FREEFORM_PAGE_BLOCKS,
        use_json_field=True,
    )

    content_panels = AbstractSpringfieldCMSPage.content_panels + [
        FieldPanel("upper_content"),
        FieldPanel("content"),
    ]

    search_fields = AbstractSpringfieldCMSPage.search_fields + [
        index.SearchField("upper_content"),
        index.SearchField("content"),
    ]

    class Meta:
        verbose_name = "Smart Window Explainer Page"
        verbose_name_plural = "Smart Window Explainer Pages"

    def __str__(self):
        return f"SmartWindowExplainerPage: {self.title} - {self.locale}"


class RoadmapPage(UTMParamsMixin, AbstractSpringfieldCMSPage):
    """A page that displays the Firefox roadmap."""

    default_type_scale = TypeScale.COMPACT

    ftl_files = ["cms/roadmap"]

    intro = StreamField(
        [("intro", IntroBlock())],
        max_num=1,
        use_json_field=True,
        null=True,
        blank=True,
    )
    content = StreamField(
        [
            ("roadmap_list_section", RoadmapListSectionBlock()),
            ("banner", BannerBlock(group="Banners")),
            ("kit_banner", KitBannerBlock(group="Banners")),
        ],
        use_json_field=True,
    )

    content_panels = AbstractSpringfieldCMSPage.content_panels + [
        FieldPanel("intro"),
        FieldPanel("content"),
    ]

    settings_panels = AbstractSpringfieldCMSPage.settings_panels

    search_fields = AbstractSpringfieldCMSPage.search_fields + [
        index.SearchField("intro"),
        index.SearchField("content"),
    ]

    override_translatable_fields = [
        *AbstractSpringfieldCMSPage.override_translatable_fields,
    ]

    class Meta:
        verbose_name = "Roadmap Page"
        verbose_name_plural = "Roadmap Pages"

    def __str__(self):
        return f"RoadmapPage: {self.title} - {self.locale}"


BASKET_CONTACT_ENTERPRISE_PATH = "/api/v1/contact/enterprise/"
BASKET_CONTACT_BASIC_PATH = "/api/v1/contact/basic/"
# Accepts any form fields and routes them by form id to destinations configured in basket.
BASKET_INTAKE_PATH = "/api/v1/intake/"

# The form field identifiers each basket endpoint accepts, mirroring basket's request schemas.
# Basket's honeypot fields are deliberately absent: the contact page renders its own honeypot
# outside form_fields, so those fields are never part of the submitted payload.
BASKET_ENDPOINT_FIELDS = {
    BASKET_CONTACT_ENTERPRISE_PATH: {
        "required": {
            "first_name",
            "last_name",
            "company",
            "job_title",
            "business_email",
            "country",
            "firefox_use_stage",
            "deployment_size",
            "support_needs",
            "timeline",
        },
        "optional": {
            "business_phone",
            "company_size",
            "opt_in",
            "lead_source",
            "cta",
            "message",
        },
    },
    BASKET_CONTACT_BASIC_PATH: {
        "required": {
            "first_name",
            "last_name",
            "company",
            "job_title",
            "business_email",
            "country",
            "accepted_terms",
        },
        "optional": {
            "opt_in",
            "lead_source",
            "cta",
        },
    },
}

BASKET_API_PATH_CHOICES = [(path, path) for path in [*BASKET_ENDPOINT_FIELDS, BASKET_INTAKE_PATH]]


class BasketSetupPanel(HelpPanel):
    """Basket setup button and instructions, shown only once the page has a basket form id."""

    class BoundPanel(HelpPanel.BoundPanel):
        def is_shown(self):
            return bool(self.instance.basket_form_id) and super().is_shown()


class ContactPageForm(WagtailAdminPageForm):
    """Admin form for ContactPage that validates the allowed slug only when publishing.

    The slug check is publish-only (rather than in the model's clean()) so drafts
    can be saved with any slug.
    """

    def clean(self):
        cleaned_data = super().clean()

        # `action-publish` is present in the POST data when the editor clicks
        # "Publish". Draft saves and "Submit for moderation" omit it, so they
        # skip this check.
        is_publishing = "action-publish" in self.data
        slug = cleaned_data.get("slug")
        if is_publishing and slug and settings.PROD:
            parent = self.parent_page or self.instance.get_parent()
            path = parent.url_path + slug + "/" if parent else "/" + slug + "/"
            # Using .search() instead of .match() because paths will often start with /home/parent/child/
            if not any(re.search(allowed_path, path) for allowed_path in settings.CONTACT_PAGE_ALLOWED_PATHS):
                self.add_error("slug", f"Slug must match one of the allowed paths: {', '.join(settings.CONTACT_PAGE_ALLOWED_PATHS)}")

        return cleaned_data


class ContactPage(PageThemeMixin, AbstractSpringfieldCMSPage):
    """A CMS-editable contact form page with a configurable StreamField form builder."""

    default_type_scale = TypeScale.COMPACT

    base_form_class = ContactPageForm

    template = "cms/contact_page.html"
    ftl_files = ["cms/contact"]

    intro = StreamField(
        [("intro", IntroBlock())],
        max_num=1,
        use_json_field=True,
        null=True,
        blank=True,
    )

    form_fields = StreamField(
        [
            ("fieldset", FieldsetAndLegendBlock()),
            ("text_field", TextFieldBlock()),
            ("textarea_field", TextAreaFieldBlock()),
            ("email_field", EmailFieldBlock()),
            ("phone_field", PhoneFieldBlock()),
            ("select_field", SelectFieldBlock()),
            ("checkbox_field", CheckboxFieldBlock()),
            ("checkbox_group_field", CheckboxGroupFieldBlock()),
            ("hidden_field", HiddenFieldBlock()),
            ("country_select_field", CountrySelectFieldBlock()),
        ],
        blank=True,
        null=True,
        use_json_field=True,
        help_text="Define the form fields that will appear on the contact page.",
    )

    to_email_address = models.EmailField(
        blank=True,
        help_text="Email address where form submissions will be sent.",
    )

    basket_api_path = models.CharField(
        max_length=255,
        blank=True,
        choices=BASKET_API_PATH_CHOICES,
        help_text="Basket endpoint the form posts to. Required if Email Address is unset. Form fields must match what it accepts.",
    )

    basket_form_id = models.CharField(
        max_length=255,
        blank=True,
        help_text=f"Form id basket routes the submission by. Required for {BASKET_INTAKE_PATH}.",
    )

    redirect_to = models.ForeignKey(
        "wagtailcore.Page",
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        help_text="Page to redirect to after a successful form submission (e.g. a thank-you page).",
    )

    thank_you_message = RichTextField(
        blank=True,
        help_text="Message shown in place of the form after a successful submission. Required if Redirect To is not set.",
    )

    document_download = models.ForeignKey(
        "wagtaildocs.Document",
        on_delete=models.PROTECT,
        related_name="+",
        null=True,
        blank=True,
        help_text="File offered for download alongside the thank you message, once the form has been submitted.",
    )

    document_download_label = models.CharField(
        max_length=255,
        blank=True,
        help_text="Fallback text for the download link in case JavaScript is disabled. Required if a file is set.",
    )

    content_panels = AbstractSpringfieldCMSPage.content_panels + [
        FieldPanel("intro"),
        FieldPanel("form_fields"),
        FieldPanel("thank_you_message"),
    ]

    settings_panels = AbstractSpringfieldCMSPage.settings_panels + [
        MultiFieldPanel(
            [
                *PageThemeMixin.theme_panels,
            ],
            heading="Appearance",
        ),
        MultiFieldPanel(
            [
                FieldPanel("to_email_address"),
                FieldPanel("basket_api_path"),
                FieldRowPanel(
                    [FieldPanel("basket_form_id"), BasketSetupPanel(template="wagtailadmin/panels/basket_setup.html", classname="basket-setup-panel")]
                ),
                FieldPanel("redirect_to"),
                FieldPanel("document_download"),
                FieldPanel("document_download_label"),
            ],
            heading="Form Submission Settings",
        ),
    ]

    search_fields = AbstractSpringfieldCMSPage.search_fields + [
        index.SearchField("intro"),
        index.SearchField("form_fields"),
        index.SearchField("thank_you_message"),
        index.SearchField("document_download_label"),
    ]

    override_translatable_fields = [
        *AbstractSpringfieldCMSPage.override_translatable_fields,
    ]

    class Meta:
        verbose_name = "Contact Page"
        verbose_name_plural = "Contact Pages"

    def __str__(self):
        return f"ContactPage: {self.title} - {self.locale}"

    def clean(self):
        super().clean()
        errors = {}

        has_email = bool(self.to_email_address)
        has_basket = bool(self.basket_api_path)

        if not has_email and not has_basket:
            msg = "Set either an email address or a basket API path."
            errors["to_email_address"] = msg
            errors["basket_api_path"] = msg
        elif has_email and has_basket:
            msg = "Set either an email address or a basket API path, not both."
            errors["to_email_address"] = msg
            errors["basket_api_path"] = msg

        if self.basket_api_path == BASKET_INTAKE_PATH:
            if not self.basket_form_id:
                errors["basket_form_id"] = f"{BASKET_INTAKE_PATH} requires a form id."
        elif self.basket_form_id:
            errors["basket_form_id"] = f"Only {BASKET_INTAKE_PATH} uses a form id."

        if has_basket and not has_email and self.basket_api_path != BASKET_INTAKE_PATH:
            allowed_fields = BASKET_ENDPOINT_FIELDS.get(self.basket_api_path)
            if allowed_fields is None:
                errors["basket_api_path"] = f"{self.basket_api_path} is not a basket endpoint."
            else:
                identifiers = {field.value["internal_identifier"] for field in self.form_field_blocks}
                optional_identifiers = {field.value["internal_identifier"] for field in self.form_field_blocks if not field.value["required"]}
                unaccepted = identifiers - allowed_fields["required"] - allowed_fields["optional"]
                missing = allowed_fields["required"] - identifiers
                not_marked_required = allowed_fields["required"] & optional_identifiers
                field_errors = []
                if unaccepted:
                    field_errors.append(f"{self.basket_api_path} does not accept these fields: {', '.join(sorted(unaccepted))}.")
                if missing:
                    field_errors.append(f"{self.basket_api_path} requires these fields: {', '.join(sorted(missing))}.")
                if not_marked_required:
                    field_errors.append(
                        f"{self.basket_api_path} requires these fields to be marked as required: {', '.join(sorted(not_marked_required))}."
                    )
                if field_errors:
                    errors["form_fields"] = field_errors

        if not self.redirect_to and not self.thank_you_message:
            msg = "Set either a redirect page or a thank you message."
            errors["redirect_to"] = msg
            errors["thank_you_message"] = msg

        if self.document_download and not self.document_download_label:
            errors["document_download_label"] = "Set the text for the download link."

        if self.document_download and self.redirect_to:
            # A redirect replaces the success template the download link lives in.
            msg = "Set either a redirect page or a document download, not both."
            errors["redirect_to"] = msg
            errors["document_download"] = msg

        if errors:
            raise ValidationError(errors)

    @property
    def form_field_blocks(self):
        """Returns form_fields items that become form fields. FieldsetAndLegendBlock is excluded."""
        return [child for child in self.form_fields if isinstance(child.block, BaseField)]

    @staticmethod
    def get_field_label_text(field) -> str:
        """Return a form field's label as plain text; checkbox labels are rich text."""

        from springfield.cms.templatetags.cms_tags import remove_tags  # Circular import

        label = field.value["label"]
        if isinstance(label, RichText):
            return remove_tags(richtext(label))
        return label

    def get_basket_field_map_json(self) -> str:
        """Return the field map editors paste into the basket form route's destination.

        Keys are the submitted field identifiers; each value is the field's label, as a
        suggested destination column name.
        """
        field_map = {field.value["internal_identifier"]: self.get_field_label_text(field) for field in self.form_field_blocks}
        return json.dumps(field_map, indent=2, ensure_ascii=False)

    @property
    def form_field_groups(self):
        """
        Returns form_fields items that become form fields, grouped. FieldsetAndLegendBlock excluded.
        """
        groups = [(None, [])]
        for child in self.form_fields:
            if isinstance(child.block, BaseField):
                groups[-1][1].append(child)
            elif isinstance(child.block, FieldsetAndLegendBlock):
                groups.append((child, []))
        return [group for group in groups if group[0] or group[1]]

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        context["form"] = getattr(request, "form", None)
        request.needs_htmx = True
        if getattr(request, "form_success", False):
            context["form_success"] = True
        if request.GET.get("two_column"):
            context["two_column"] = True
        return context

    def get_template(self, request, *args, **kwargs):
        """Serve only the form to htmx since it only needs that portion of the page."""
        if getattr(request, "htmx", False):
            return "cms/includes/contact-form.html"
        return super().get_template(request, *args, **kwargs)

    def serve(self, request, *args, **kwargs):
        request.form = self.get_form(request)
        success = None

        if request.method == "POST":
            if request.form.is_valid():
                if self.basket_api_path:
                    success = self.send_to_basket(request)
                elif self.to_email_address:
                    success = self.send_form_email(request)
                if not success:
                    request.form.add_error(None, ftl_lazy("contact-form-error-sending", ftl_files=self.ftl_files))
            else:
                success = False

            request.form_success = success

            if success and self.redirect_to:
                url = self.redirect_to.localized.url
                if getattr(request, "htmx", False):
                    # A 302 gets swapped into the wrapper by htmx; HX-Redirect
                    # navigates the whole window instead.
                    return HttpResponseClientRedirect(url)
                return redirect(url)

        response = super().serve(request, *args, **kwargs)
        add_never_cache_headers(response)
        return response

    def serve_preview(self, request, mode_name):
        request.form = self.get_form(request)
        return super().serve_preview(request, mode_name)

    def get_form(self, request):
        """Return a Django Form instance generated from the form_fields StreamField.

        Bound to ``request.POST`` for POST requests, unbound otherwise.
        """
        locale = self.locale.language_code
        form_fields = {}
        for field in self.form_field_blocks:
            value = field.value
            form_field = value.get_form_field(locale=locale)
            if field.block_type == "hidden_field":
                override_param = value["query_param_override"]
                if override_param and (override := request.GET.get(override_param)):
                    form_field.initial = override
            form_fields[value["internal_identifier"]] = form_field

        # Hidden fields always arrive in POST, they must not be considered when checking for an empty submission.
        hidden_identifiers = {field.value["internal_identifier"] for field in self.form_field_blocks if field.block_type == "hidden_field"}
        visible_identifiers = {field.value["internal_identifier"] for field in self.form_field_blocks if field.block_type != "hidden_field"}

        class ContactForm(forms.Form):
            def __init__(_self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                _self.fields.update(form_fields)

            def clean(_self):
                # The honeypot must stay empty, and every hidden field must have a value
                honeypot = _self.data.get("office_fax")
                empty_hidden_fields = any(not _self.data.get(identifier) for identifier in hidden_identifiers)
                if honeypot or empty_hidden_fields:
                    raise forms.ValidationError(ftl_lazy("contact-form-error-sending", ftl_files=self.ftl_files))
                # Only flag an empty submission when no per-field error already exists
                has_any_data = any(_self.cleaned_data.get(identifier) for identifier in visible_identifiers)
                if not has_any_data and not _self.errors:
                    raise forms.ValidationError(ftl_lazy("contact-form-error-empty", ftl_files=self.ftl_files))
                return _self.cleaned_data

        # A form loaded into another page is told its number, so its element ids stay unique there.
        submitted = request.GET.get("form_instance", "")
        # isdecimal() rejects digits int() can't parse (e.g. "²"); the length cap stays under int()'s digit limit.
        if submitted.isdecimal() and len(submitted) <= 4:
            number = int(submitted)
        else:
            number = self.next_form_number(request)
        form = ContactForm(request.POST if request.method == "POST" else None, auto_id=f"contact-{number}-%s")
        form.id_prefix = f"contact-{number}-"
        return form

    @staticmethod
    def next_form_number(request) -> int:
        """Return a form number not yet used by another contact form in this request."""
        request.contact_form_count = getattr(request, "contact_form_count", 0) + 1
        return request.contact_form_count

    def _collect_field_values(self, form):
        """Return submitted values keyed by internal_identifier, normalized to the
        string types the basket API and email template expect."""

        values = {}
        for field in self.form_field_blocks:
            identifier = field.value["internal_identifier"]
            value = form.cleaned_data.get(identifier)
            if isinstance(value, list):
                value = ", ".join(value)
            elif isinstance(value, bool):
                value = "on" if value else ""
            elif value is None:
                value = ""
            values[identifier] = value
        return values

    def send_form_email(self, request) -> bool:
        """Collect form data and send it as an email."""

        success = None
        try:
            values = self._collect_field_values(request.form)
            field_data = [
                {"label": self.get_field_label_text(field), "value": values.get(field.value["internal_identifier"], "")}
                for field in self.form_field_blocks
            ]

            msg = render_to_string("cms/emails/contact-form.txt", {"fields": field_data})
            subject = f"Contact form submission: {self.title}"
            email = EmailMessage(subject, msg, settings.DEFAULT_FROM_EMAIL, [self.to_email_address])
            email.send()
            success = True
        except Exception as exc:
            with new_scope() as scope:
                scope.set_extra("exception", str(exc))
                capture_message(
                    "Failed to send contact form email",
                    level="error",
                )
            success = False
        return success

    def send_to_basket(self, request) -> bool:
        """Collect form data and send it to the basket API."""

        success = None
        form_data = self._collect_field_values(request.form)
        # Serialized here rather than via requests' json= so the intake signature covers the exact bytes sent.
        headers = {"Content-Type": "application/json"}
        if self.basket_api_path == BASKET_INTAKE_PATH:
            body = json.dumps({"form_id": self.basket_form_id, "data": form_data, "source_url": self.full_url}).encode()
            timestamp = int(time.time())
            signature = hmac.new(settings.BASKET_INTAKE_HMAC_SECRET.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
            headers["X-Api-Key"] = settings.BASKET_API_KEY
            headers["X-Basket-Signature"] = f"t={timestamp},v1={signature}"
        else:
            body = json.dumps(form_data).encode()
        try:
            api_response = requests.post(
                f"{settings.BASKET_URL}{self.basket_api_path}",
                data=body,
                headers=headers,
                timeout=settings.BASKET_TIMEOUT,
            )
            if api_response.ok:
                success = True
            else:
                # Log any unexpected 4xx errors to Sentry
                UNPROCESSABLE_CONTENT = 422  # Basket rejects data such as invalid characters
                TOO_MANY_REQUESTS = 429  # Rate limiting
                if api_response.status_code not in (UNPROCESSABLE_CONTENT, TOO_MANY_REQUESTS) and 400 <= api_response.status_code < 500:
                    with new_scope() as scope:
                        # Which form failed, not what was sent: the values are the submitter's PII.
                        scope.set_extra("page_id", self.pk)
                        scope.set_extra("basket_form_id", self.basket_form_id)
                        scope.set_extra("basket_path", self.basket_api_path)
                        scope.set_extra("status_code", api_response.status_code)
                        capture_message(
                            f"Basket API returned {api_response.status_code} for path {self.basket_api_path}",
                            level="error",
                        )
                success = False
        except requests.RequestException as exc:
            with new_scope() as scope:
                scope.set_extra("basket_path", self.basket_api_path)
                scope.set_extra("exception", str(exc))
                capture_message(
                    f"Basket API request failed for path {self.basket_api_path}",
                    level="error",
                )
            success = False
        return success


_FLARE_SECTION_ORDER = ["blocks", "snippets", "sample-pages"]


class FlareDocsIndexPage(AbstractSpringfieldCMSPage):
    """
    A page containing an index of all docs pages for Flare26.
    It shows links to other docs pages.
    """

    default_type_scale = TypeScale.COMPACT

    # Only created programmatically
    parent_page_types = []

    template = "cms/flare_docs_index_page.html"

    settings_panels = AbstractSpringfieldCMSPage.settings_panels

    override_translatable_fields = [
        *AbstractSpringfieldCMSPage.override_translatable_fields,
    ]

    def __str__(self):
        return f"FlareDocsIndexPage: {self.title} - {self.locale}"

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        children = list(self.get_children().live().public().specific().order_by("title"))
        children.sort(key=lambda p: (_FLARE_SECTION_ORDER.index(p.slug) if p.slug in _FLARE_SECTION_ORDER else len(_FLARE_SECTION_ORDER), p.title))
        steplen = WagtailBasePage.steplen
        pages_by_parent = {}
        for desc in self.get_descendants().live().public().specific().order_by("title"):
            pages_by_parent.setdefault(desc.path[:-steplen], []).append(desc)

        def build_node(page):
            children = [build_node(c) for c in pages_by_parent.get(page.path, [])]
            children.sort(key=lambda n: (0 if n["children"] else 1, n["page"].title))
            return {"page": page, "children": children}

        context["sections"] = [build_node(child) for child in children]

        if self.slug == "flare-docs":
            changelog = Path(settings.ROOT) / "CMS_CHANGELOG.md"
            if changelog.exists():
                context["changelog"] = changelog.read_text(encoding="utf-8")
        return context


def referral_geo_check(serve_method):
    """Redirect visitors outside the relevant area for the referral program to the homepage"""

    @functools.wraps(serve_method)
    def wrapper(self, request, *args, **kwargs):
        country = get_country_from_request(request)
        if country not in settings.FF_REFERRAL_COUNTRY_CODES:
            if locale := getattr(request, "locale"):
                return redirect(f"/{locale}/")
            else:
                return redirect("/")
        return serve_method(self, request, *args, **kwargs)

    return wrapper


class ReferralHubPage(AbstractSpringfieldCMSPage):
    """Page where a user gets their invitation link and
    can monitor their invites' impact (an anonymous install count)
    """

    parent_page_types = ["cms.HomePage"]
    template = "cms/referral_hub_page.html"

    upper_content = StreamField(
        [
            ("showcase", ShowcaseBlock(allow_tabs=True, allow_referral_tabs=True)),
        ],
        max_num=1,
        null=True,
        blank=True,
        use_json_field=True,
    )
    lower_content = StreamField(
        [
            ("intro", IntroBlock()),
            ("cards_list", CardsListBlock(template="cms/blocks/sections/cards-list-section.html", max_buttons=5)),
            ("kit_banner", KitBannerBlock()),
        ],
        null=True,
        blank=True,
        use_json_field=True,
    )
    extra_content = StreamField(
        [
            ("showcase", ShowcaseBlock(allow_tabs=True, allow_referral_tabs=True)),
        ],
        max_num=1,
        null=True,
        blank=True,
        use_json_field=True,
    )

    content_panels = AbstractSpringfieldCMSPage.content_panels + [
        FieldPanel("upper_content"),
        FieldPanel("lower_content"),
        FieldPanel("extra_content"),
    ]

    class Meta:
        verbose_name = "Referral Program: Referral Hub Page"

    @property
    def noindex(self):
        return True

    def get_sitemap_urls(self, request=None):
        # Page 404s without a valid ref_key and is geo-restricted.
        return []

    def get_context(self, request, *args, **kwargs):
        """
        Adds an invite_url to the context using the referral-hub ID
        ("ref_key") in the URL that opens this Referral Hub page.
        If ref_key is missing or invalid, invite_url is empty.

        The invite_url is the one that can be copied and sent to friends
        and can be turned into a QR code as needed, etc.

        install_count is the number of installs credited to this ref_key. It
        drives the achieved/locked state of the impact dashboard's badges.
        """

        context = super().get_context(request, *args, **kwargs)

        # The defaults stand for every case where there is no usable `ref_key`:
        # no invite link to offer and no progress to report.
        context["invite_url"] = ""
        context["install_count"] = 0

        referral_id = request.GET.get("ref_key", "")
        try:
            # Validates as well as encrypts -- `referral_id_to_invite_code`
            # runs the same `validate_referral_id` that `serve()` does, so a
            # missing or malformed value lands in the `except` below.
            invite_code = crypto.referral_id_to_invite_code(referral_id)
            context["invite_url"] = crypto.invite_url_for_code(invite_code)
        except ValueError:
            # Left at the defaults rather than raising, and deliberately not
            # reported. `serve()` is what rejects and reports a public request
            # without a usable `ref_key`, so nothing from the referral flow can
            # reach this point. What can reach it are the callers that skip
            # `serve()` -- CMS preview, and Wagtail's
            # `serve_password_required_response`, which calls `get_context`
            # directly -- and a bad value from those is not a signal.
            return context

        context["install_count"] = self._get_install_count(referral_id)

        return context

    def _get_install_count(self, referral_id: str) -> int:
        """Installs credited to this ref_key, or 0 if it cannot be determined.

        Returns 0 rather than raising for every failure mode -- an unknown
        ref_key, or the referral table being unavailable -- because the impact
        dashboard is one optional part of this page and must not be able to fail
        the whole hub render.

        Note this collapses "we don't know" and "you genuinely have 0 installs"
        into the same value. If the design ever needs to distinguish them (e.g.
        "we couldn't load your progress"), this should return None instead.
        """
        if not referral_id:
            return 0

        try:
            return FirefoxReferralData.objects.get(referral_id=referral_id).install_count
        except FirefoxReferralData.DoesNotExist:
            return 0
        except DatabaseError as exc:
            with new_scope() as scope:
                scope.set_extra("exception", str(exc))
                capture_message("Failed to read FirefoxReferralData install count", level="error")
                return 0

    @referral_geo_check
    def serve(self, request, *args, **kwargs):
        """Require a well-formed ref_key

        The hub is meaningless without a referral ID -- there is no invite link to
        copy and no progress to show -- so a URL missing that part is treated as
        not found rather than served empty. This is the only place that rejects,
        and the only place a bad `ref_key` is reported, because it is the only
        one every public request passes through. `serve_preview()` renders the
        page without coming through here, so CMS preview is unaffected and still
        shows an empty invite URL.
        """
        ref_key = request.GET.get("ref_key", "")
        try:
            # The referral ID arrives already-canonical from Firefox, so this is
            # deliberately strict: exactly REFERRAL_ID_LENGTH characters of
            # uppercase Crockford base32, with no case- or glyph-folding.
            validate_referral_id(ref_key)
        except ValueError:
            # Only a correctly sized `ref_key` is reported, because this is a
            # public page and anything can land in the query string. At the right
            # length it plausibly came from the referral flow, so a spike is worth
            # seeing. The value itself is masked out of the event by
            # `SENSITIVE_FIELDS_TO_MASK_ENTIRELY`.
            if len(ref_key) == REFERRAL_ID_LENGTH:
                with new_scope() as scope:
                    scope.fingerprint = ["referral-hub-invalid-ref-key"]
                    capture_message(
                        "ReferralHubPage received a ref_key that is not a valid referral ID",
                        level="warning",
                    )
            # Without this, CMSLocaleFallbackMiddleware would see the 404, find
            # this very page live at the same path, and redirect to it forever.
            mark_locale_fallback_exempt(request)
            raise Http404("Referral Hub URL is missing a well-formed ref_key") from None

        response = super().serve(request, *args, **kwargs)
        return response


class ReferralGetFirefoxPage(AbstractSpringfieldCMSPage):
    """Landing page for an invitee, from which they can download Firefox.

    Will use custom, privacy-respecting attribution so we can tally up
    how many people install via the invite code used to open this page.

    A visitor arriving without a usable invitation, or from outside the
    applicable geographic territory, is not served this page.
    """

    parent_page_types = ["cms.HomePage"]
    template = "cms/referral_get_firefox_page.html"

    upper_content = StreamField(
        [
            ("intro", KitIntroBlock(allow_referral_download=True)),
            ("showcase", ShowcaseBlock(allow_tabs=True, allow_referral_tabs=True)),
            ("cards_list", CardsListBlock(template="cms/blocks/sections/cards-list-section.html")),
            ("carousel", CarouselBlock()),
        ],
        null=True,
        blank=True,
        use_json_field=True,
    )

    lower_content = StreamField(
        [
            ("showcase", ShowcaseBlock()),
            ("card_gallery", CardGalleryBlock()),
            ("kit_banner", HomeKitBannerBlock()),
        ],
        null=True,
        blank=True,
        use_json_field=True,
    )

    content_panels = AbstractSpringfieldCMSPage.content_panels + [
        FieldPanel("upper_content"),
        FieldPanel("lower_content"),
    ]

    settings_panels = AbstractSpringfieldCMSPage.settings_panels

    search_fields = AbstractSpringfieldCMSPage.search_fields + [
        index.SearchField("upper_content"),
        index.SearchField("lower_content"),
    ]

    override_translatable_fields = [
        *AbstractSpringfieldCMSPage.override_translatable_fields,
    ]

    class Meta:
        verbose_name = "Referral Program: Invitee / Get Firefox Page"

    @property
    def noindex(self):
        return True

    def get_sitemap_urls(self, request=None):
        # Page 404s without a valid invitation and is geo-restricted.
        return []

    def clean(self):
        super().clean()
        count = sum(
            1
            for block in (self.upper_content or [])
            if block.block_type == "intro"
            for btn in block.value.get("buttons", [])
            if btn.block_type == "referral_download"
        )
        if count > 1:
            raise ValidationError({"upper_content": "Only one Referral Download CTA block is allowed per page. Remove the duplicate before saving."})

    def get_context(self, request, *args, **kwargs):
        """
        Adds an `invitation_code` code (from the URL) to the context, which is
        carried as `fxrefer<invitation code>` in utm_content by the referral
        attribution JS.

        Also adds `utm_parameters` with the referral campaign so that the
        download-firefox-button component builds an attributed Android Play Store
        URL for the server-rendered badge (the JS checkbox module further modifies
        this href when toggled).
        """
        context = super().get_context(request, *args, **kwargs)

        # self.serve() already validated that the invitation code is legit and valid
        context["invitation_code"] = request.GET.get("invitation")
        # Provide the referral utm_campaign so play_store_url() includes a referrer
        # on the server-rendered Android badge. Must match REFERRAL_CAMPAIGN in
        # media/js/firefox/referral/referral-attribution.es6.js.
        context["utm_parameters"] = {
            "utm_source": "www.firefox.com",
            "utm_medium": "referral",
            "utm_campaign": "firefox-referral",
        }

        # QA-only override: forces the download CTA to Nightly instead of Release. See WT-1281.
        context["channel"] = "nightly" if switch("REFERRAL_FORCE_NIGHTLY_QA") else "release"
        return context

    @referral_geo_check
    def serve(self, request, *args, **kwargs):
        invite_code = request.GET.get("invitation")
        if not invite_code:
            mark_locale_fallback_exempt(request)
            raise Http404("Referral invitee page is missing an invitation code") from None

        try:
            # verify syntax and decryptability of the invitation code
            crypto.invite_code_to_referral_id(invite_code)
        except ValueError:
            mark_locale_fallback_exempt(request)
            raise Http404("Referral invitee page did not get a well-formed invitation code") from None

        return super().serve(request, *args, **kwargs)


class ShareFirefoxPage(AbstractSpringfieldCMSPage):
    """Landing page for sharing Firefox, without referral attribution."""

    # StructuralPage so it can live under a folder such as /landing/.
    parent_page_types = ["cms.HomePage", "cms.StructuralPage"]
    template = "cms/share_firefox_page.html"

    upper_content = StreamField(
        [
            ("intro", KitIntroBlock(allow_media_above_buttons=True)),
            # Not "intro": that name already holds the Kit Intro in existing pages.
            ("side_intro", IntroBlock()),
            ("showcase", ShowcaseBlock(allow_tabs=True, allow_referral_tabs=True)),
            ("cards_list", CardsListBlock(template="cms/blocks/sections/cards-list-section.html")),
            ("carousel", CarouselBlock()),
        ],
        null=True,
        blank=True,
        use_json_field=True,
    )

    lower_content = StreamField(
        [
            ("showcase", ShowcaseBlock()),
            ("card_gallery", CardGalleryBlock()),
            ("kit_banner", HomeKitBannerBlock()),
        ],
        null=True,
        blank=True,
        use_json_field=True,
    )

    show_pre_footer = models.BooleanField(
        default=False,
        verbose_name="Show Pre-Footer",
        help_text="If true, the page will display the default pre-footer section.",
    )
    show_nav_cta = models.BooleanField(
        default=False,
        verbose_name="Show Navigation CTA",
        help_text="If true, the download button will appear in the navigation bar for this page.",
    )

    content_panels = AbstractSpringfieldCMSPage.content_panels + [
        FieldPanel("upper_content"),
        FieldPanel("lower_content"),
    ]

    settings_panels = AbstractSpringfieldCMSPage.settings_panels + [
        FieldPanel("show_nav_cta"),
        FieldPanel("show_pre_footer"),
    ]

    search_fields = AbstractSpringfieldCMSPage.search_fields + [
        index.SearchField("upper_content"),
        index.SearchField("lower_content"),
    ]

    override_translatable_fields = [
        *AbstractSpringfieldCMSPage.override_translatable_fields,
    ]

    class Meta:
        verbose_name = "Share Firefox Page"
