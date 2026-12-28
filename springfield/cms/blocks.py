# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from __future__ import annotations

import logging
import re
import time
from copy import deepcopy
from decimal import Decimal
from fractions import Fraction
from io import BytesIO
from typing import TYPE_CHECKING
from urllib.parse import urlparse
from uuid import uuid4

from django import forms
from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.forms.utils import ErrorList
from django.forms.widgets import CheckboxSelectMultiple, TelInput
from django.http import QueryDict
from django.templatetags.static import static
from django.urls import Resolver404, resolve
from django.utils import translation
from django.utils.functional import cached_property
from django.utils.html import escape
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _

import requests
from product_details import product_details
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.util import ClassNotFound
from wagtail import blocks
from wagtail.admin.telepath import register
from wagtail.blocks import StructBlockValidationError
from wagtail.blocks.stream_block import StreamBlockAdapter, StreamValue
from wagtail.images.blocks import ImageChooserBlock
from wagtail.models import Collection
from wagtail.snippets.blocks import SnippetChooserBlock
from wagtail.templatetags.wagtailcore_tags import richtext
from wagtail.utils.file import hash_filelike
from wagtail_link_block.blocks import LinkBlock, URLValue
from wagtail_localize.segments import StringSegmentValue
from wagtail_thumbnail_choice_block import ThumbnailChoiceBlock
from wagtailmedia.blocks import VideoChooserBlock

from lib.l10n_utils.fluent import ftl, ftl_lazy
from springfield.base.i18n import normalize_language, split_path_and_normalize_language
from springfield.cms.icon_utils import icon_css_name, icon_value_fn
from springfield.cms.models.locale import SpringfieldLocale
from springfield.cms.qr_code_urls import QR_CODE_URL_HELP_TEXT, QR_CODE_URL_LABEL, normalize_qr_code_url, validate_qr_code_url
from springfield.cms.rich_text import PageRichTextBlock, RichTextBlock
from springfield.cms.utils import current_request
from springfield.cms.views import wagtail_serve_with_locale_fallback

if TYPE_CHECKING:
    from wagtailmedia.models import Media

    from springfield.cms.models import (
        ArticleDetailPage,
        ArticleThemePage,
        SpringfieldImage,
    )

logger = logging.getLogger(__name__)

HEADING_TEXT_FEATURES = [
    "bold",
    "italic",
    "link",
    "document-link",
    "superscript",
    "subscript",
    "strikethrough",
    "fxa",
    "fx-logo",
]

LIMITED_TEXT_FEATURES = HEADING_TEXT_FEATURES

EXPANDED_TEXT_FEATURES = [
    *HEADING_TEXT_FEATURES,
    "blockquote",
    "ol",
    "ul",
    "code",
]

HEADING_LEVEL_CHOICES = (
    ("h1", "H1"),
    ("h2", "H2"),
    ("h3", "H3"),
    ("h4", "H4"),
    ("h5", "H5"),
    ("h6", "H6"),
)

PLATFORM_CHOICES = [
    ("osx", "macOS"),
    ("linux", "Linux"),
    ("windows", "Windows"),
    ("windows-10-plus", "Windows 10+"),
    ("android", "Android"),
    ("ios", "iOS"),
    ("other-os", "Other OS"),
    ("unsupported", "Unsupported OS"),
]
FIREFOX_CHOICES = [
    ("", "No restriction"),
    ("is-firefox", "Firefox only"),
    ("not-firefox", "Non-Firefox only"),
]
AUTH_CHOICES = [
    ("", "No restriction"),
    ("state-fxa-supported-signed-in", "Signed-in only"),
    ("state-fxa-supported-signed-out", "Signed-out only"),
]
DEFAULT_BROWSER_CHOICES = [
    ("", "No restriction"),
    ("is-default", "Firefox is default browser"),
    ("is-not-default", "Firefox is not default browser"),
]
# Browsers a tab can be auto-selected for. There is no Firefox option: the
# comparison tables all pit Firefox against something else, so Firefox users are
# sent to the Chrome tab instead - see flare-browser-tabs.es6.js.
DETECTED_BROWSER_CHOICES = [
    ("", "No auto-selection"),
    ("chrome", "Chrome"),
    ("edge", "Edge"),
    ("safari", "Safari"),
    ("opera", "Opera"),
    ("brave", "Brave"),
]
GEO_CHOICES = [
    ("US", "United States"),
    ("GB", "United Kingdom"),
    ("DE", "Germany"),
    ("FR", "France"),
    ("CA", "Canada"),
    ("AT", "Austria"),
    ("BE", "Belgium"),
    ("BG", "Bulgaria"),
    ("DK", "Denmark"),
    ("FI", "Finland"),
    ("IE", "Ireland"),
    ("IT", "Italy"),
    ("NL", "Netherlands"),
    ("PT", "Portugal"),
    ("ES", "Spain"),
    ("CH", "Switzerland"),
    ("PL", "Poland"),
    ("SE", "Sweden"),
    ("NO", "Norway"),
    ("ZA", "South Africa"),
    ("MY", "Malaysia"),
    ("NZ", "New Zealand"),
    ("SG", "Singapore"),
    ("AU", "Australia"),
    ("KR", "South Korea"),
    ("TH", "Thailand"),
    ("CL", "Chile"),
    ("CO", "Colombia"),
    ("MX", "Mexico"),
]
AI_CONTROLS_CHOICES = [
    ("", "No restriction"),
    ("available", "AI Controls available"),
    ("unavailable", "AI Controls unavailable"),
]
VIDEO_ASPECT_RATIO_CHOICES = [
    ("", "Default (16:9, or 17:20 in Narrow Layout)"),
    ("16/9", "Widescreen (16:9) - forces widescreen even in Narrow Layout"),
    ("3/2", "Landscape (3:2)"),
    ("1/1", "Square (1:1)"),
    ("4/3", "Standard (4:3)"),
    ("4/5", "Portrait (4:5)"),
    ("9/16", "Vertical (9:16)"),
]

UITOUR_BUTTON_NEW_TAB = "open_new_tab"
UITOUR_BUTTON_NEW_TAB_CUSTOMIZE = "open_new_tab_customize"
UITOUR_BUTTON_NEW_TAB_CUSTOMIZE_WIDGETS = "open_new_tab_customize_widgets"
UITOUR_BUTTON_ABOUT_PREFERENCES = "open_about_preferences"
UITOUR_BUTTON_ABOUT_PREFERENCES_GENERAL = "open_about_preferences_general"
UITOUR_BUTTON_ABOUT_PREFERENCES_HOME = "open_about_preferences_home"
UITOUR_BUTTON_ABOUT_PREFERENCES_SEARCH = "open_about_preferences_search"
UITOUR_BUTTON_ABOUT_PREFERENCES_PRIVACY = "open_about_preferences_privacy"
UITOUR_BUTTON_ABOUT_PREFERENCES_PRIVACY_VPN = "open_about_preferences_privacy_vpn"
UITOUR_BUTTON_ABOUT_PREFERENCES_AI = "open_about_preferences_ai"
UITOUR_BUTTON_ABOUT_PREFERENCES_EXPERIMENTAL = "open_about_preferences_experimental"
UITOUR_BUTTON_ABOUT_PREFERENCES_SYNC = "open_about_preferences_sync"
UITOUR_BUTTON_ABOUT_PREFERENCES_SYNC_IMPORT_BROWSER_DATA = "open_about_preferences_sync_import_browser_data"
UITOUR_BUTTON_ABOUT_PREFERENCES_MORE_FROM_MOZILLA = "open_about_preferences_more_from_mozilla"
UITOUR_BUTTON_ABOUT_PREFERENCES_ABOUT = "open_about_preferences_about"
UITOUR_BUTTON_PROTECTIONS_REPORT = "open_protections_report"
UITOUR_BUTTON_SMART_WINDOW = "open_smart_window"
UITOUR_BUTTON_PIN_TO_TASKBAR = "pin_to_taskbar"
UITOUR_BUTTON_SET_NEWTAB_WALLPAPER = "set_newtab_wallpaper"
UITOUR_BUTTON_SET_TREATMENT_TAG = "set_treatment_tag"
UITOUR_TREATMENT_TAG_PREF_PREFIX = "browser.uitour.treatment."
UITOUR_BUTTON_CHOICES = (
    (UITOUR_BUTTON_NEW_TAB, "Open New Tab"),
    (UITOUR_BUTTON_NEW_TAB_CUSTOMIZE, "Open New Tab - Customization Panel"),
    (UITOUR_BUTTON_NEW_TAB_CUSTOMIZE_WIDGETS, "Open New Tab - Widgets Panel"),
    (UITOUR_BUTTON_ABOUT_PREFERENCES, "Open Preferences"),
    (UITOUR_BUTTON_ABOUT_PREFERENCES_GENERAL, "Open Preferences - General"),
    (UITOUR_BUTTON_ABOUT_PREFERENCES_HOME, "Open Preferences - Home"),
    (UITOUR_BUTTON_ABOUT_PREFERENCES_SEARCH, "Open Preferences - Search"),
    (UITOUR_BUTTON_ABOUT_PREFERENCES_PRIVACY, "Open Preferences - Privacy"),
    (UITOUR_BUTTON_ABOUT_PREFERENCES_PRIVACY_VPN, "Open Preferences - Privacy (VPN)"),
    (UITOUR_BUTTON_ABOUT_PREFERENCES_AI, "Open Preferences - AI Controls"),
    (UITOUR_BUTTON_ABOUT_PREFERENCES_EXPERIMENTAL, "Open Preferences - Experimental"),
    (UITOUR_BUTTON_ABOUT_PREFERENCES_SYNC, "Open Preferences - Sync"),
    (UITOUR_BUTTON_ABOUT_PREFERENCES_SYNC_IMPORT_BROWSER_DATA, "Open Preferences - Import Browser Data"),
    (
        UITOUR_BUTTON_ABOUT_PREFERENCES_MORE_FROM_MOZILLA,
        "Open Preferences - More From Mozilla",
    ),
    (UITOUR_BUTTON_ABOUT_PREFERENCES_ABOUT, "Open Preferences - About (Firefox Updates)"),
    (UITOUR_BUTTON_PROTECTIONS_REPORT, "Open Protections Report"),
    (UITOUR_BUTTON_SMART_WINDOW, "Open Smart Window"),
    (UITOUR_BUTTON_PIN_TO_TASKBAR, "Pin to Taskbar (Windows and Mac only)"),
    (UITOUR_BUTTON_SET_NEWTAB_WALLPAPER, "Set New Tab Wallpaper"),
    (UITOUR_BUTTON_SET_TREATMENT_TAG, "Set Treatment Tag"),
)

UI_TOUR_CLASSES = {
    UITOUR_BUTTON_NEW_TAB: "ui-tour-open-new-tab",
    UITOUR_BUTTON_NEW_TAB_CUSTOMIZE: "ui-tour-open-new-tab-customize",
    UITOUR_BUTTON_NEW_TAB_CUSTOMIZE_WIDGETS: "ui-tour-open-new-tab-customize-widgets",
    UITOUR_BUTTON_ABOUT_PREFERENCES: "ui-tour-open-about-preferences",
    UITOUR_BUTTON_ABOUT_PREFERENCES_GENERAL: "ui-tour-open-about-preferences-general",
    UITOUR_BUTTON_ABOUT_PREFERENCES_HOME: "ui-tour-open-about-preferences-home",
    UITOUR_BUTTON_ABOUT_PREFERENCES_SEARCH: "ui-tour-open-about-preferences-search",
    UITOUR_BUTTON_ABOUT_PREFERENCES_PRIVACY: "ui-tour-open-about-preferences-privacy",
    UITOUR_BUTTON_ABOUT_PREFERENCES_PRIVACY_VPN: "ui-tour-open-about-preferences-privacy-vpn",
    UITOUR_BUTTON_ABOUT_PREFERENCES_AI: "ui-tour-open-about-preferences-ai",
    UITOUR_BUTTON_ABOUT_PREFERENCES_EXPERIMENTAL: "ui-tour-open-about-preferences-experimental",
    UITOUR_BUTTON_ABOUT_PREFERENCES_SYNC: "ui-tour-open-about-preferences-sync",
    UITOUR_BUTTON_ABOUT_PREFERENCES_SYNC_IMPORT_BROWSER_DATA: "ui-tour-open-about-preferences-sync-importBrowserData",
    UITOUR_BUTTON_ABOUT_PREFERENCES_MORE_FROM_MOZILLA: "ui-tour-open-about-preferences-moreFromMozilla",
    UITOUR_BUTTON_ABOUT_PREFERENCES_ABOUT: "ui-tour-open-about-preferences-about",
    UITOUR_BUTTON_PROTECTIONS_REPORT: "ui-tour-open-protections-report",
    UITOUR_BUTTON_SMART_WINDOW: "ui-tour-open-smart-window",
    UITOUR_BUTTON_PIN_TO_TASKBAR: "ui-tour-pin-to-taskbar",
    UITOUR_BUTTON_SET_NEWTAB_WALLPAPER: "ui-tour-set-newtab-wallpaper",
    UITOUR_BUTTON_SET_TREATMENT_TAG: "ui-tour-set-treatment-tag",
}

BUTTON_TYPE = "button"
UITOUR_BUTTON_TYPE = "uitour_button"
FXA_BUTTON_TYPE = "fxa_button"
SET_AS_DEFAULT_BUTTON = "set_as_default_button"
DOWNLOAD_BUTTON_TYPE = "download_button"
STORE_BUTTON_TYPE = "store_button"
FOCUS_BUTTON_TYPE = "focus_button"
QR_CODE_MODAL_BUTTON_TYPE = "qr_code_modal_button"
VIDEO_MODAL_BUTTON_TYPE = "video_modal_button"
REFERRAL_DOWNLOAD_BUTTON_TYPE = "referral_download"


BUTTON_PRIMARY = ""
BUTTON_SECONDARY = "secondary"
BUTTON_GHOST = "ghost"
BUTTON_LINK = "link"
BUTTON_GOLD = "gold"

BUTTON_THEME_CHOICES = {
    BUTTON_PRIMARY: "Primary",
    BUTTON_SECONDARY: "Secondary",
    BUTTON_GHOST: "Ghost",
    BUTTON_GOLD: "Gold (over dark background only)",
    BUTTON_LINK: "Link",
}
BUTTON_THEMES = [BUTTON_PRIMARY, BUTTON_SECONDARY, BUTTON_GHOST, BUTTON_GOLD, BUTTON_LINK]


def validate_animation_url(value):
    if value and "assets.mozilla.net" not in value:
        raise ValidationError("Please provide a valid assets.mozilla.net URL.")
    return value


YOUTUBE_VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


def get_youtube_video_id(url):
    """Return the video ID from a YouTube watch, youtu.be, shorts or embed URL, or None.

    Only IDs made of the characters YouTube uses are returned, so one is safe to put in a URL or file name.
    """
    parsed = urlparse(url or "")
    host = parsed.netloc.lower().removeprefix("www.").removeprefix("m.")
    video_id = None
    if host == "youtu.be":
        video_id = parsed.path.strip("/").split("/")[0]
    elif host in ("youtube.com", "youtube-nocookie.com"):
        path_segments = parsed.path.strip("/").split("/")
        if parsed.path == "/watch":
            video_id = QueryDict(parsed.query).get("v")
        elif len(path_segments) >= 2 and path_segments[0] in ("shorts", "embed"):
            video_id = path_segments[1]
    return video_id if video_id and YOUTUBE_VIDEO_ID_PATTERN.match(video_id) else None


YOUTUBE_HOSTS = ("youtube.com", "youtu.be", "youtube-nocookie.com")


def is_youtube_url(url):
    return any(host in url for host in YOUTUBE_HOSTS)


def validate_youtube_url(value):
    if value and not get_youtube_video_id(value):
        raise ValidationError("Please provide a YouTube video URL, e.g. https://www.youtube.com/watch?v=VIDEO_ID.")
    return value


YOUTUBE_THUMBNAIL_COLLECTION_NAME = "YouTube Thumbnails"
YOUTUBE_THUMBNAIL_SIZES = ("maxresdefault", "hqdefault")
# Thumbnails are stored as "<video id>-<size>.jpg"; Django's storage adds "_" and 7 characters when the name is taken.
YOUTUBE_THUMBNAIL_FILENAME_PATTERN = re.compile(r"^(?P<video_id>[A-Za-z0-9_-]+)-(?:maxresdefault|hqdefault)(?:_[A-Za-z0-9]{7})?\.jpg$")
# (connect, read) seconds, and a total for every thumbnail fetched while serving one save, because
# the downloads run inside the editor's request and it has its own timeout.
YOUTUBE_THUMBNAIL_TIMEOUT = (3, 5)
YOUTUBE_THUMBNAIL_BUDGET_SECONDS = 10
YOUTUBE_THUMBNAIL_DEADLINE_ATTR = "youtube_thumbnail_deadline"


class YouTubeThumbnailUnavailable(Exception):
    """No thumbnail could be stored for a video. The message is written for the editor."""


def get_or_create_youtube_poster(video_id, alt):
    """Return YouTube's thumbnail for `video_id` from the YouTube Thumbnails collection, downloading it the first time.

    Stored locally so that visitors never request anything from YouTube before they play the video.
    A download is stored before this returns, so a save that fails on another field doesn't fetch it again.
    Raises YouTubeThumbnailUnavailable when there is none to use.
    """
    # Inline because springfield.cms.models imports this module.
    from springfield.cms.models import SpringfieldImage

    collection = get_or_create_youtube_thumbnail_collection()
    for image in SpringfieldImage.objects.filter(collection=collection, file__startswith=f"original_images/{video_id}-"):
        if get_stored_thumbnail_video_id(image) == video_id:
            return image

    content, size = download_youtube_thumbnail(video_id)
    user = getattr(current_request.get(), "user", None)
    try:
        with transaction.atomic():
            return SpringfieldImage.objects.create(
                title=f"YouTube thumbnail: {alt or video_id}"[:255],
                is_decorative=True,
                collection=collection,
                file=ContentFile(content, name=f"{video_id}-{size}.jpg"),
                file_hash=hash_filelike(BytesIO(content)),
                uploaded_by_user=user if user is not None and user.is_authenticated else None,
            )
    except Exception as exc:
        # Reading the image's dimensions or writing it to storage can fail on a bad download or a
        # storage outage. Report it on the block instead of failing the whole save.
        logger.exception("Could not store the YouTube thumbnail for video %s", video_id)
        raise YouTubeThumbnailUnavailable("Couldn't save YouTube's thumbnail. Save again, or choose a poster image.") from exc


def get_or_create_youtube_thumbnail_collection():
    """The image collection that YouTube thumbnails are stored in, created the first time it's needed."""
    root = Collection.get_first_root_node()
    collection = root.get_children().filter(name=YOUTUBE_THUMBNAIL_COLLECTION_NAME).first()
    return collection or root.add_child(name=YOUTUBE_THUMBNAIL_COLLECTION_NAME)


def get_stored_thumbnail_video_id(image):
    """The video ID of a thumbnail stored by get_or_create_youtube_poster, or None if `image` isn't one."""
    if image.collection.name != YOUTUBE_THUMBNAIL_COLLECTION_NAME:
        return None
    match = YOUTUBE_THUMBNAIL_FILENAME_PATTERN.match(image.filename)
    return match["video_id"] if match else None


def download_youtube_thumbnail(video_id):
    """Fetch the widest thumbnail YouTube has for `video_id`, returning its bytes and size name.

    Stops at the request's thumbnail deadline, overrunning it by at most one read timeout.
    """
    for size in YOUTUBE_THUMBNAIL_SIZES:
        url = f"https://img.youtube.com/vi/{video_id}/{size}.jpg"
        timeout = tuple(min(limit, start_or_check_youtube_thumbnail_deadline(url)) for limit in YOUTUBE_THUMBNAIL_TIMEOUT)
        try:
            # Streamed, because a read timeout limits each read rather than the whole download.
            with requests.get(url, timeout=timeout, stream=True) as response:
                content_type = response.headers.get("Content-Type", "")
                if response.status_code != 200 or not content_type.startswith("image/"):
                    logger.info("No YouTube thumbnail at %s (HTTP %s, %s)", url, response.status_code, content_type)
                    continue
                chunks = []
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    start_or_check_youtube_thumbnail_deadline(url)
                    chunks.append(chunk)
                return b"".join(chunks), size
        except requests.RequestException as exc:
            # The next size is on the same host, so it would fail the same way.
            logger.warning("Could not reach YouTube for the thumbnail %s: %s", url, exc)
            raise YouTubeThumbnailUnavailable("Couldn't reach YouTube to get this video's thumbnail. Save again, or choose a poster image.") from exc
    logger.warning("YouTube has no thumbnail for video %s", video_id)
    raise YouTubeThumbnailUnavailable("YouTube has no thumbnail for this video. Choose a poster image.")


def start_or_check_youtube_thumbnail_deadline(url):
    """Start the current request's thumbnail deadline on the first call, and return the seconds left before it.

    Every thumbnail fetched while serving one request shares the budget. Raises YouTubeThumbnailUnavailable
    once it has run out, naming `url` as the one skipped.
    """
    request = current_request.get()
    if request is None:
        return YOUTUBE_THUMBNAIL_BUDGET_SECONDS
    deadline = getattr(request, YOUTUBE_THUMBNAIL_DEADLINE_ATTR, None)
    if deadline is None:
        deadline = time.monotonic() + YOUTUBE_THUMBNAIL_BUDGET_SECONDS
        setattr(request, YOUTUBE_THUMBNAIL_DEADLINE_ATTR, deadline)
    seconds_left = deadline - time.monotonic()
    if seconds_left <= 0:
        logger.warning("Out of time for YouTube thumbnails in this request, skipped %s", url)
        raise YouTubeThumbnailUnavailable("Ran out of time getting YouTube thumbnails for this page. Save again to get the rest.")
    return seconds_left


_ICON_LABEL_OVERRIDES = {
    "proton": "Proton VPN",
    "screenshot-camera": "Camera (Screenshot)",
}


def icon_display_label(stem: str) -> str:
    """
    Define how an icon name should be displayed to Wagtail users.

    'arrow-clockwise-16' -> 'Arrow Clockwise'
    """
    css_name = icon_css_name(stem)
    return _ICON_LABEL_OVERRIDES.get(css_name) or css_name.replace("-", " ").title()


class QRCodeURLBlock(blocks.CharBlock):
    def __init__(self, required=True, help_text=QR_CODE_URL_HELP_TEXT, **kwargs):
        kwargs.setdefault("label", QR_CODE_URL_LABEL)
        super().__init__(required=required, help_text=help_text, validators=[validate_qr_code_url], **kwargs)

    def clean(self, value):
        return super().clean(normalize_qr_code_url(value))


class OverridableQRCodeURLBlock(blocks.URLBlock):
    """A QR Code URL field that stays a URLBlock, so each locale overrides it instead of translating it."""

    def __init__(self, required=True, help_text=QR_CODE_URL_HELP_TEXT, **kwargs):
        kwargs.setdefault("label", QR_CODE_URL_LABEL)
        super().__init__(required=required, help_text=help_text, **kwargs)
        # Django's URLField would add http:// itself and reject tel: and mailto: links.
        self.field = forms.CharField(required=required, help_text=help_text, validators=[validate_qr_code_url])

    def clean(self, value):
        return super().clean(normalize_qr_code_url(value))


class UntranslatableCharBlock(blocks.CharBlock):
    """A CharBlock that is not sent for translation"""

    def get_translatable_segments(self, value):
        return []

    def restore_translated_segments(self, value, segments):
        return value


class LocalizedLiveSnippetChooserBlock(SnippetChooserBlock):
    """A SnippetChooserBlock that renders the live localized version of the selected snippet."""

    def get_context(self, value, parent_context=None):
        context = super().get_context(value, parent_context)
        if value and hasattr(value, "get_localized"):
            localized_instance = value.get_localized()
            context[self.TEMPLATE_VAR] = localized_instance
            context["self"] = localized_instance
        return context

    def clean(self, value):
        if value and not value.live:
            raise ValidationError("The selected snippet is not published.")
        return super().clean(value)


class SyncedBlockChooserBlock(LocalizedLiveSnippetChooserBlock):
    """Places a synced block snippet on a page.

    It is not sent for translation, so translated pages keep pointing at the same snippet and the
    page picks the snippet's translation for the active locale when it renders.
    """

    def __init__(self, **kwargs):
        super().__init__("cms.SyncedBlockSnippet", **kwargs)

    def get_translatable_segments(self, value):
        return []

    def restore_translated_segments(self, value, segments):
        return value


class LabelSourceMixin(blocks.StructBlock):
    """
    Mixin for blocks with pretranslated text: label is either a PretranslatedPhrase snippet or free text.

    This mixin adds the render-time context key:
      - button_label:        rendered, locale-resolved label (visible to users)

    When using this mixin,
      1. declare an explicit `Meta.form_layout` to set the admin field order, and
      2. `label_format = "{custom_label}{pretranslated_label}"` to set the value for the StreamField preview
    """

    pretranslated_label = LocalizedLiveSnippetChooserBlock(
        "cms.PretranslatedPhrase",
        required=False,
        label="Pre-translated Text",
        help_text="Select a pre-translated label. Takes precedence over Custom Text.",
    )
    custom_label = blocks.CharBlock(
        required=False,
        label="Custom Text",
        help_text="Use only if no pre-translated option fits. Will be sent to Smartling for translation as part of the page.",
    )

    def clean(self, value):
        # 1. Mixin's own checks.
        errors = {}
        has_pretranslated = bool(value.get("pretranslated_label"))
        has_custom = bool((value.get("custom_label") or "").strip())
        if not has_pretranslated and not has_custom:
            errors["pretranslated_label"] = ValidationError("Either a pre-translated text or custom text is required.")
        if has_pretranslated and has_custom:
            errors["custom_label"] = ValidationError("Provide either a pre-translated text or custom text, not both.")

        # 2. Call super().clean() and merge any subclass/child errors.
        try:
            cleaned = super().clean(value)
        except StructBlockValidationError as exc:
            for k, v in exc.block_errors.items():
                # Don't shadow a mixin error with a child error for the same key.
                errors.setdefault(k, v)
            cleaned = value  # fall through; we're going to raise anyway

        if errors:
            raise StructBlockValidationError(block_errors=errors)
        return cleaned

    def get_context(self, value, parent_context=None):
        context = super().get_context(value, parent_context)
        pretranslated = value.get("pretranslated_label")
        if pretranslated:
            # User-visible label: locale-resolved with fallback to the stored row.
            localized = pretranslated.get_localized() if hasattr(pretranslated, "get_localized") else None
            context["button_label"] = (localized or pretranslated).label
        elif value.get("custom_label"):
            context["button_label"] = value["custom_label"]
        return context

    def get_searchable_content(self, value):
        # Match against both the snippet's label (which may be localized), and
        # any custom_label so editor search hits both forms.
        items = list(super().get_searchable_content(value) or [])
        pretranslated = value.get("pretranslated_label")
        if pretranslated:
            items.append(pretranslated.label)
        if value.get("custom_label"):
            items.append(value["custom_label"])
        return items


class RequireAltTextMixin(blocks.StructBlock):
    """Requires alt text for each image field listed in `alt_text_fields`.

    Each entry is the name of an image chooser field; its alt text lives in a
    sibling field of the same name with the `_alt` suffix. A decorative image
    may be left without alt text.
    """

    alt_text_fields = ()

    def clean(self, value):
        try:
            cleaned = super().clean(value)
            errors = {}
        except StructBlockValidationError as exc:
            # Keep validating, so the editor sees every error at once.
            cleaned = value
            errors = dict(exc.block_errors)
        for image_field_name in self.alt_text_fields:
            image = cleaned.get(image_field_name)
            alt_field_name = f"{image_field_name}_alt"
            if image and not image.is_decorative and not (cleaned.get(alt_field_name) or "").strip():
                errors.setdefault(
                    alt_field_name,
                    ValidationError(
                        _(
                            "Describe what this image shows, so it can be read out to someone who cannot see it. "
                            "Tick 'Image is decorative' on the image itself if it shows nothing worth describing."
                        )
                    ),
                )
        if errors:
            raise StructBlockValidationError(block_errors=errors)
        return cleaned


class VideoSourceValue(blocks.StructValue):
    """A Video or Animation block's value."""

    @property
    def chosen_source(self) -> StreamValue.StreamChild | None:
        source = self["source"]
        return source[0] if len(source) else None

    @property
    def chosen_source_fields(self) -> blocks.StructValue | None:
        """
        Return the chosen source's own fields by reference, or None when no source is chosen.

        Assigning to the fields returned here writes through to the block.
        """
        source = self.chosen_source
        return source.value if source else None

    @property
    def source_url(self) -> str:
        """The URL the video plays from, or an empty string when there is nothing to play."""
        source = self.chosen_source
        if source is None:
            return ""
        if source.block_type == "upload":
            video_file = source.value["video_file"]
            # Deleting the video from Media leaves the chooser resolving to None.
            return video_file.url if video_file else ""
        return source.value["video_url"]

    @property
    def poster(self) -> SpringfieldImage | None:
        """The image shown before the video plays."""
        source = self.chosen_source
        return source.value["poster"] if source else None

    @property
    def is_uploaded_file(self) -> bool:
        """Whether the video is served from Media rather than linked from elsewhere."""
        source = self.chosen_source
        return source is not None and source.block_type == "upload"

    @property
    def is_youtube(self) -> bool:
        """Whether the video plays in YouTube's embedded player rather than the browser's."""
        source = self.chosen_source
        return source is not None and source.block_type == "youtube"

    def get_video_id(self) -> str:
        """The id YouTube's embedded player needs, or an empty string for any other source."""
        source = self.chosen_source
        if source is None or source.block_type != "youtube":
            return ""
        return get_youtube_video_id(source.value["video_url"]) or ""


def get_raw_video_source_fields(value: dict) -> dict:
    """The chosen source's stored fields in a raw Video or Animation block value, or an empty dict when no source is chosen."""
    source = value.get("source") or []
    return source[0]["value"] if source else {}


class UploadedVideoChooserBlock(VideoChooserBlock):
    """A chooser for a video from the media library that translators cannot change.

    wagtail-localize has no widget for this chooser, so a translation keeps the video of its source page.
    """

    def get_translatable_segments(self, value: Media | None) -> list:
        return []


VIDEO_POSTER_HELP = "Shown before the video plays."


class YouTubeSourceBlock(blocks.StructBlock):
    video_url = blocks.URLBlock(
        label="YouTube URL",
        help_text="A link such as https://www.youtube.com/watch?v=VIDEO_ID.",
        validators=[validate_youtube_url],
    )
    poster = ImageChooserBlock(
        required=False,
        label="Poster image",
        help_text=(
            f"Optional. {VIDEO_POSTER_HELP} Leave this empty to use YouTube's own thumbnail, "
            "which is added to the YouTube Thumbnails collection when you save."
        ),
    )

    def clean(self, value: blocks.StructValue) -> blocks.StructValue:
        """
        Validate the link and fill an empty poster with the video's YouTube thumbnail.

        A draft saves without a poster. Publishing reports an error when the thumbnail can't be stored.
        """
        cleaned = super().clean(value)
        try:
            cleaned["poster"] = self.get_or_create_poster(cleaned)
        except YouTubeThumbnailUnavailable as exc:
            cleaned["poster"] = None
            if not self.is_deferred_validation:
                raise StructBlockValidationError(block_errors={"poster": ValidationError(str(exc))}) from exc
        return cleaned

    @staticmethod
    def get_or_create_poster(value: blocks.StructValue) -> SpringfieldImage | None:
        """Return the poster to show: the editor's own image, or else the YouTube video's thumbnail."""
        poster = value["poster"]
        if poster and get_stored_thumbnail_video_id(poster) is None:
            return poster
        video_id = get_youtube_video_id(value["video_url"])
        # An empty alt titles the stored thumbnail after the video id, because the alt text sits on the parent block.
        return get_or_create_youtube_poster(video_id, "") if video_id else None

    class Meta:
        label = "YouTube"
        icon = "media"
        form_classname = "compact-form struct-block"


class AssetLinkSourceBlock(blocks.StructBlock):
    video_url = blocks.URLBlock(
        label="Video URL",
        help_text="A link to a WebM video on assets.mozilla.net. A file whose name ends in -alpha.webm renders with transparency.",
        validators=[validate_animation_url],
    )
    poster = ImageChooserBlock(label="Poster image", help_text=VIDEO_POSTER_HELP)

    class Meta:
        label = "assets.mozilla.net link"
        icon = "link"
        form_classname = "compact-form struct-block"


class UploadedVideoSourceBlock(blocks.StructBlock):
    video_file = UploadedVideoChooserBlock(
        label="Video file",
        help_text="Choose a WebM video from Media, or upload a new one. A video with transparency is detected on upload and renders with it.",
    )
    poster = ImageChooserBlock(label="Poster image", help_text=VIDEO_POSTER_HELP)

    class Meta:
        label = "Video upload"
        icon = "upload"
        form_classname = "compact-form struct-block"


class VideoSourceBlock(blocks.StreamBlock):
    youtube = YouTubeSourceBlock()
    asset_link = AssetLinkSourceBlock()
    upload = UploadedVideoSourceBlock()

    class Meta:
        label = "Where the video lives"
        # No min_num: it would make Wagtail render "The minimum number of items is 1"
        # as soon as the block is added. `required` reports an empty selector on save instead.
        max_num = 1
        form_classname = "video-source-selector"


class AnimationSourceBlock(blocks.StreamBlock):
    """The video selector without YouTube, whose embedded player can't be muted or looped."""

    asset_link = AssetLinkSourceBlock()
    upload = UploadedVideoSourceBlock()

    class Meta:
        label = "Where the animation lives"
        max_num = 1
        form_classname = "video-source-selector"


def build_video_block_value(block: blocks.StructBlock, source_type: str, source_fields: dict, block_fields: dict) -> VideoSourceValue:
    """
    Return a Video or Animation block value holding one chosen source.

    For code that builds blocks outside the admin. `source_fields` and `block_fields` hold
    images and media objects themselves, where `to_python` takes their ids. Children left
    out of `block_fields` take their defaults.
    """
    source = StreamValue(block.child_blocks["source"], [(source_type, source_fields, str(uuid4()))])
    return block.normalize({**block.get_default(), "source": source, **block_fields})


class IconPositionBlock(blocks.ChoiceBlock):
    def __init__(self, default="after", **kwargs):
        kwargs.setdefault("label", "Icon position")
        super().__init__(choices=(("before", "Before text"), ("after", "After text")), default=default, **kwargs)


class IconChoiceBlock(ThumbnailChoiceBlock):
    def __init__(self, thumbnail_size=20, **kwargs):
        super().__init__(
            thumbnail_directory="img/firefox/flare/icons",
            thumbnail_directory_label_fn=icon_display_label,
            thumbnail_directory_value_fn=icon_value_fn,
            thumbnail_size=thumbnail_size,
            thumbnail_is_one_color=True,
            **kwargs,
        )

    def get_thumbnail_url(self, icon_name):
        if not icon_name:
            return ""
        thumbnails = self._resolve_callable(self._thumbnails_source) or {}
        return thumbnails.get(icon_name, "")


class ConditionalDisplayValue(blocks.StructValue):
    @property
    def has_conditions(self):
        """True when at least one display condition is set, meaning the block is
        shown to a subset of users rather than to everyone."""
        return any(self.values())


class SpringfieldStructValue(blocks.StructValue):
    @property
    def has_heading(self) -> bool:
        """True when the block takes a level (h1 or h2) from the page's heading count.

        A rich-text `heading` doesn't count: the block sets that heading's level in its own template.
        """
        heading = self.get("heading")
        return bool((isinstance(heading, blocks.StructValue) and heading.get("heading_text")) or self.get("headline"))

    @property
    def has_display_conditions(self) -> bool:
        """True when the block is shown only to some visitors."""
        block_settings = self.get("settings")
        settings_show_to = block_settings.get("show_to") if block_settings else None
        if settings_show_to and settings_show_to.has_conditions:
            return True
        show_to = self.get("show_to")
        return bool(show_to and show_to.has_conditions)

    @property
    def can_start_page(self) -> bool:
        """True when the block may come before the page's h1, which is the heading of its first block with a heading.

        A block without its own heading skips a level: its inner headings sit a level below the block, so above the
        h1 they would be h2s with no h1 before them.
        """
        return self.has_heading

    @property
    def has_blank_heading(self) -> bool:
        """True when the block has a heading the editor left blank."""
        heading = self.get("heading")
        if isinstance(heading, blocks.StructValue):
            return not heading.get("heading_text")
        return "headline" in self and not self.get("headline")


class NotificationValue(SpringfieldStructValue):
    @property
    def has_heading(self) -> bool:
        """A notification renders its headline as plain text, never as a heading element."""
        return False

    @property
    def can_start_page(self) -> bool:
        """A notification renders no heading elements, so the page's first heading block still gets the h1."""
        return True


class InnerHeadingsValue(SpringfieldStructValue):
    """A block with no heading of its own and that has items with headings, a level below the block."""

    @property
    def can_start_page(self) -> bool:
        """The page would start with the items' headings (usually h2) instead of an h1."""
        return False


class SpringfieldStructBlock(blocks.StructBlock):
    class Meta:
        value_class = SpringfieldStructValue


def ConditionalDisplayBlock(include_sample_rate=True, *args, **kwargs):
    """Factory function to create ConditionalDisplayBlock with an optional sample rate.

    Args:
        include_sample_rate: If False, omits the sample_rate field. Sample rate reveal
            relies on Page.experiment_sample_rate, which only looks at sample rates set
            on a page's own StreamFields — it has no way to see one set on a
            PencilBannerSnippet, which pages reach only through a placement relation.
            A snippet's block would therefore render permanently hidden. Set to False
            for any ConditionalDisplayBlock usage that isn't a page's own StreamField.
    """

    class _ConditionalDisplayBlock(blocks.StructBlock):
        platforms = blocks.MultipleChoiceBlock(
            choices=PLATFORM_CHOICES,
            required=False,
            help_text="Show to specific platforms. Leave empty to show to all platforms.",
            widget=CheckboxSelectMultiple,
        )
        firefox = blocks.ChoiceBlock(
            choices=FIREFOX_CHOICES,
            default="",
            required=False,
            label="Firefox",
            help_text="Filter by Firefox browser. Leave empty for no restriction.",
        )
        auth_state = blocks.ChoiceBlock(
            choices=AUTH_CHOICES,
            default="",
            required=False,
            label="Login state",
            help_text="Filter by login state. Leave empty for no restriction.",
        )
        default_browser = blocks.ChoiceBlock(
            choices=DEFAULT_BROWSER_CHOICES,
            default="",
            required=False,
            label="Default Browser",
            help_text="Filter by default browser state. Leave empty for no restriction.",
        )
        min_version = blocks.IntegerBlock(required=False, label="Minimum Firefox version", classname="compact-input")
        max_version = blocks.IntegerBlock(required=False, label="Maximum Firefox version", classname="compact-input")
        # Days since Firefox was last *closed* (UITour appinfo.previousSessionEnd), not
        # since last active. min_value=1 since 0 would silently mean "unset" below.
        min_days_since_last_session = blocks.IntegerBlock(
            required=False, min_value=1, label="Minimum days since last Firefox session", classname="compact-input"
        )
        max_days_since_last_session = blocks.IntegerBlock(
            required=False, min_value=1, label="Maximum days since last Firefox session", classname="compact-input"
        )
        geo = blocks.MultipleChoiceBlock(
            choices=GEO_CHOICES,
            required=False,
            label="GEO",
            help_text="Show to specific countries based on IP address. Leave empty to show to all geographies.",
            widget=CheckboxSelectMultiple(attrs={"class": "compact-form"}),
        )
        ai_controls = blocks.ChoiceBlock(
            choices=AI_CONTROLS_CHOICES,
            required=False,
            label="AI Controls",
            help_text="Show based on AI Controls availability. Leave empty for no restriction.",
        )
        bind_to_uitour = blocks.BooleanBlock(
            required=False,
            label="Bind to UI Tour",
            help_text="If checked, this block will only be shown when it includes a UI Tour button and "
            "the button matches the UI Tour display conditions.",
        )
        if include_sample_rate:
            sample_rate = blocks.DecimalBlock(
                required=False,
                max_digits=5,
                decimal_places=2,
                min_value=Decimal("0.01"),
                max_value=Decimal("100"),
                label="Sample rate (%)",
                help_text="Show to a random percentage of eligible visitors, e.g. 0.1 for 0.1%. Every "
                "block with a sample rate on a page must use the same rate.",
                classname="compact-input",
            )

        class Meta:
            label = "Conditional Display"
            label_format = (
                "Conditions: {platforms} - {firefox} - {auth_state} - {default_browser} - {geo} - "
                "AI {ai_controls} - Versions {min_version} to {max_version} - "
                "Last session {min_days_since_last_session} to {max_days_since_last_session} days"
                + (" - Sample {sample_rate}%" if include_sample_rate else "")
            )
            icon = "view"
            collapsed = True
            form_classname = "compact-form struct-block"
            value_class = ConditionalDisplayValue

    return _ConditionalDisplayBlock(*args, **kwargs)


# Element blocks


def HeadingBlock(required=True, all_required=False, **kwargs):
    class _HeadingBlock(blocks.StructBlock):
        superheading_text = RichTextBlock(features=HEADING_TEXT_FEATURES, required=all_required)
        heading_text = RichTextBlock(features=HEADING_TEXT_FEATURES, required=required)
        subheading_text = RichTextBlock(features=HEADING_TEXT_FEATURES, required=all_required)

        class Meta:
            icon = "title"
            label = "Heading"
            label_format = "{heading_text}"
            template = "cms/blocks/heading.html"

    return _HeadingBlock(**kwargs)


class PricingHeadingBlock(blocks.StructBlock):
    superheading_text = blocks.RichTextBlock(features=HEADING_TEXT_FEATURES, required=False)
    heading_text = blocks.RichTextBlock(features=HEADING_TEXT_FEATURES)
    subheading_text = blocks.RichTextBlock(features=HEADING_TEXT_FEATURES, required=False)

    class Meta:
        icon = "title"
        label = "Pricing Heading"
        label_format = "{heading_text}"
        template = "cms/blocks/pricing-heading.html"


# Buttons


def get_button_types(allow_uitour=False, allow_referral_download=False):
    """Helper function to get button types based on feature flags.

    Args:
        allow_uitour: If True, includes UI Tour, Set as Default, and QR Code Modal types.
        allow_referral_download: If True, includes the referral download CTA type.
            Only used in ReferralGetFirefoxPage's KitIntroBlock.

    Returns:
        List of button type strings.
    """
    base_button_types = [BUTTON_TYPE, FXA_BUTTON_TYPE, DOWNLOAD_BUTTON_TYPE, STORE_BUTTON_TYPE, FOCUS_BUTTON_TYPE, VIDEO_MODAL_BUTTON_TYPE]
    if allow_uitour:
        base_button_types = [*base_button_types, UITOUR_BUTTON_TYPE, SET_AS_DEFAULT_BUTTON, QR_CODE_MODAL_BUTTON_TYPE]
    if allow_referral_download:
        base_button_types = [*base_button_types, REFERRAL_DOWNLOAD_BUTTON_TYPE]
    return base_button_types


BUTTON_SIZE_CHOICES = [
    ("", "Default"),
    ("large", "Large"),
]


class IconStructValue(blocks.StructValue):
    @property
    def icon_name(self):
        return self.get("icon") or ""


class BaseButtonValue(blocks.StructValue):
    def theme_class(self) -> str:
        classes = {
            "ghost": "button-ghost",
            "secondary": "button-secondary",
            "gold": "button-gold",
            "link": "button-link",
        }
        return classes.get(self.get("settings", {}).get("theme"), "")

    def size_class(self) -> str:
        return "fl-button-large" if self.get("settings", {}).get("size") == "large" else ""


class UUIDBlock(blocks.CharBlock):
    """A CharBlock that generates a UUID if left blank, and is excluded from translation.
    When copying a page, regenerate_analytics_ids() is called to replace all UUIDs with new ones."""

    def clean(self, value):
        return super().clean(value) or str(uuid4())

    def get_translatable_segments(self, value):
        # UUIDs are analytics IDs, not user-facing content — exclude from translation.
        return []

    def restore_translated_segments(self, value, segments):
        return value


def _regenerate_uuid_blocks(block, value):
    """Walk a block's prepared value and replace every UUIDBlock (analytics ID)
    with a freshly generated UUID, recursing into structs, streams and lists.

    Operates on the JSON-serialisable form returned by ``get_prep_value`` and
    mutates it in place, returning the (possibly replaced) value."""
    if isinstance(block, UUIDBlock):
        return str(uuid4())
    if isinstance(block, blocks.StructBlock):
        for name, child_block in block.child_blocks.items():
            if name in value:
                value[name] = _regenerate_uuid_blocks(child_block, value[name])
    elif isinstance(block, blocks.StreamBlock):
        for member in value:
            child_block = block.child_blocks.get(member["type"])
            if child_block is not None:
                member["value"] = _regenerate_uuid_blocks(child_block, member["value"])
    elif isinstance(block, blocks.ListBlock):
        for index, member in enumerate(value):
            if isinstance(member, dict) and "value" in member and "type" in member:
                member["value"] = _regenerate_uuid_blocks(block.child_block, member["value"])
            else:
                value[index] = _regenerate_uuid_blocks(block.child_block, member)
    return value


def regenerate_analytics_ids(stream_value):
    """Return a new StreamField value with every analytics-ID UUIDBlock replaced
    by a freshly generated UUID.

    Used when duplicating a page so the copy gets its own unique analytics IDs.
    Translations must NOT call this — a translated page keeps the source page's
    analytics IDs so tracking stays consistent across locales."""
    stream_block = stream_value.stream_block
    # deepcopy so mutating the prepared data never touches the source value —
    # get_prep_value() can share nested references with the live StreamValue.
    prepared = deepcopy(stream_value.get_prep_value())
    _regenerate_uuid_blocks(stream_block, prepared)
    return stream_block.to_python(prepared)


def BaseButtonSettings(themes=BUTTON_THEMES, **kwargs):
    class _BaseButtonSettings(blocks.StructBlock):
        theme = blocks.ChoiceBlock(
            choices=[(theme, BUTTON_THEME_CHOICES[theme]) for theme in themes],
            required=len(themes) == 1,
            inline_form=True,
        )
        size = blocks.ChoiceBlock(
            choices=BUTTON_SIZE_CHOICES,
            default="",
            required=False,
            label="Button Size",
            inline_form=True,
        )
        icon = IconChoiceBlock(required=False)
        icon_position = IconPositionBlock(inline_form=True)
        analytics_id = UUIDBlock(
            label="Analytics ID",
            help_text="Unique identifier for analytics tracking. Leave blank to auto-generate.",
            required=False,
        )

        class Meta:
            icon = "cog"
            collapsed = True
            label = "Settings"
            label_format = "Theme: {theme} - Size: {size} - Icon: {icon} ({icon_position}) - Analytics ID: {analytics_id}"
            form_classname = "compact-form struct-block"
            value_class = IconStructValue

    return _BaseButtonSettings(**kwargs)


class SpringfieldLinkBlockURLValue(URLValue):
    @staticmethod
    def _with_locale_prefix(url, lang):
        """Replace the locale prefix in url with lang, or return url unchanged if unparsable."""
        if url:
            # page.url can return an absolute URL (e.g. http://host/en-US/path/)
            # when the page belongs to a different Wagtail site. Extract just the path.
            parsed = urlparse(url)
            path = parsed.path if parsed.scheme or parsed.netloc else url
            parts = path.lstrip("/").split("/", 1)
            if len(parts) == 2:
                return f"/{lang}/{parts[1]}"
        return url

    def get_url(self):
        """
        Override the get_url() method to:
            - provide logic for returning a locale-appropriate relative_url
            - provide logic for returning a locale-appropriate page URL
        """
        link_to = self.get("link_to")

        if link_to == "relative_url":
            path = self.get(link_to)
            if path:
                try:
                    locale = SpringfieldLocale.get_active()
                    # To make sure we return the URL prefixed with the user-facing locale,
                    # we reconstruct the URL using the URL-facing locale prefix.
                    active_lang = normalize_language(translation.get_language()) or locale.language_code
                    return f"/{active_lang}/{path.lstrip('/')}"
                except SpringfieldLocale.DoesNotExist:
                    return path
            return path

        if link_to == "page":
            page = self.get("page")
            if page:
                # The chooser returns a plain wagtail Page; URLs must come from the specific
                # class so our page URL overrides apply. Deferred, so it adds no query.
                page = page.specific_deferred
                try:
                    locale = SpringfieldLocale.get_active()
                    # Get the active language, so we can use it to determine the URL to return.
                    active_lang = normalize_language(translation.get_language()) or locale.language_code
                    try:
                        translated_page = page.get_translation(locale)
                        # If the translated page matches the active language,
                        # then return the translated page's URL.
                        if translated_page.locale.language_code == active_lang:
                            return translated_page.url
                        # The translated page does not match the active language;
                        # we reconstruct the URL using the URL-facing locale prefix.
                        return self._with_locale_prefix(translated_page.url, active_lang)
                    except ObjectDoesNotExist:
                        # This means that this page has no translation for this locale.
                        # In case this is rendered as a fallback page (the user
                        # requested /es-AR/somepage, but that page doesn't exist
                        # in the es-AR locale, so the user is served the content
                        # from the es-MX locale's somepage at the /es-AR/somepage URL),
                        # we want to make sure that the URL we return here matches
                        # the requested locale. For example, for a page link to
                        # the /features/control/ page, we want to return
                        # /es-AR/features/control/ (not /es-MX/features/control/).
                        return self._with_locale_prefix(page.url, active_lang)
                except SpringfieldLocale.DoesNotExist:
                    return page.url
            return None

        return super().get_url()


class SpringfieldLinkBlock(LinkBlock):
    """
    Extends LinkBlock with a ``relative_url`` link type.

    LinkBlock works well, but we also want to give CMS users a relative_url
    option, where they can type in a relative URL to a page on the site.
    The reason for this extra field is to allow CMS users to link to static pages,
    while also rendering those links in the appropriate locale for end users.
    For example, a CMS user may link to the /features/ page, and an end user
    browsing in en-US would see a link to /en-US/features/, while a user
    browsing in es-ES would see a link to /es-ES/features/.
    """

    link_to = blocks.ChoiceBlock(
        choices=[
            ("page", _("Page")),
            ("file", _("File")),
            ("custom_url", _("Custom URL")),
            ("relative_url", _("Relative URL")),
            ("email", _("Email")),
            ("anchor", _("Anchor")),
            ("phone", _("Phone")),
        ],
        required=False,
        classname="link_choice_type_selector",
        label=_("Link to"),
    )
    relative_url = blocks.CharBlock(
        required=False,
        classname="relative_url_link",
        label=_("Relative URL"),
        help_text=_(
            "Site-relative path without a locale prefix, e.g. /features/ — the "
            "locale is added automatically. Note: the Relative URL is meant for "
            "linking to static pages (not managed here). If you are linking to "
            "a page, please select 'Page', instead of 'Relative URL'."
        ),
    )

    class Meta:
        value_class = SpringfieldLinkBlockURLValue
        # Default text fields to "" instead of None to allow a link block to be optional
        # wagtail-localize can't extract None, so blocks without a link would fail translation.
        default = {"custom_url": "", "relative_url": "", "anchor": "", "phone": ""}

    def __init__(self, *args, **kwargs):
        """Override __init__() to put relative_url field right after custom_url field."""
        super().__init__(*args, **kwargs)
        items = list(self.child_blocks.items())
        keys = [k for k, _ in items]
        relative_url_item = items.pop(keys.index("relative_url"))
        items.insert(keys.index("custom_url") + 1, relative_url_item)
        self.child_blocks = dict(items)

    def clean(self, value):
        # Full override of LinkBlock.clean() required: that method has a
        # hardcoded url_default_values dict, so we cannot inject relative_url
        # into it without rewriting the method. Without this override,
        # relative_url would not be cleared when a different link type is chosen.
        clean_values = blocks.StructBlock.clean(self, value)
        errors = {}

        url_default_values = {
            "page": None,
            "file": None,
            "custom_url": "",
            "relative_url": "",
            "anchor": "",
            "email": "",
            "phone": "",
        }
        url_type = clean_values.get("link_to")

        if url_type != "" and clean_values.get(url_type) in [None, ""]:
            errors[url_type] = ErrorList(["You need to add a {} link".format(url_type.replace("_", " "))])
        elif url_type == "relative_url":
            path = clean_values.get("relative_url", "")
            # If the relative URL has a locale prefix, raise an error.
            lang_code, _, _ = split_path_and_normalize_language(path)
            if lang_code:
                errors["relative_url"] = ErrorList(["Do not include a locale prefix (e.g. use /features/ not /en-US/features/)."])
            else:
                # Raise an error if either:
                #  - the relative URL does not exist on the site, or
                #  - the relative URL matches a Wagtail Page URL
                error_msg = "This URL does not match any existing static URL on the site. If linking to a page, select 'Page'"
                try:
                    path_to_check = f"/en-US/{path.lstrip('/')}"
                    with translation.override("en-US"):
                        match = resolve(path_to_check)
                    if match.func == wagtail_serve_with_locale_fallback:
                        errors["relative_url"] = ErrorList([error_msg])
                except Resolver404:
                    errors["relative_url"] = ErrorList([error_msg])
        if not errors:
            try:
                url_default_values.pop(url_type, None)
                for field in url_default_values:
                    clean_values[field] = url_default_values[field]
            except KeyError:
                errors[url_type] = ErrorList(["Enter a valid link type"])

        if errors:
            raise blocks.StreamBlockValidationError(block_errors=errors, non_block_errors=ErrorList([]))

        return clean_values


def ButtonBlock(themes=BUTTON_THEMES, **kwargs):
    """Factory function to create ButtonBlock with specified themes.

    Args:
        themes: List of theme strings to include in the button settings.
    """

    class _ButtonBlock(LabelSourceMixin, blocks.StructBlock):
        settings = BaseButtonSettings(themes=themes)
        link = SpringfieldLinkBlock()

        class Meta:
            template = "cms/blocks/button.html"
            label = "Button"
            label_format = "{custom_label} {pretranslated_label}"
            value_class = BaseButtonValue
            form_layout = blocks.BlockGroup(
                children=["pretranslated_label", "custom_label", "link"],
                settings=["settings"],
            )

    return _ButtonBlock(**kwargs)


class UITourButtonValue(BaseButtonValue):
    def theme_class(self) -> str:
        """
        Give the button the appropriate CSS class, based on its button_type.
        """
        theme_classes = super().theme_class()
        button_type = self.get("button_type", "")
        theme_classes += " " + UI_TOUR_CLASSES.get(button_type, "")
        return theme_classes


def UITourButtonBlock(themes=BUTTON_THEMES, **kwargs):
    class _UITourButtonBlock(LabelSourceMixin, blocks.StructBlock):
        settings = BaseButtonSettings(themes=themes)
        button_type = blocks.ChoiceBlock(
            default=UITOUR_BUTTON_NEW_TAB,
            choices=UITOUR_BUTTON_CHOICES,
            inline_form=True,
        )
        wallpaper = blocks.CharBlock(
            required=False,
            default="",
            help_text=(
                "Only used by the 'Set New Tab Wallpaper' button type. The wallpaper id as spelled in Firefox's "
                "newtab-wallpapers-v2 Remote Settings collection (case-sensitive), e.g. 'Wrexham'."
            ),
        )
        treatment_tag_name = UntranslatableCharBlock(
            required=False,
            default="",
            help_text=(
                "Only used by the 'Set Treatment Tag' button type. Enter the name without the "
                f"'{UITOUR_TREATMENT_TAG_PREF_PREFIX}' prefix that Firefox adds, e.g. 'wnp-160-show-callout'."
            ),
        )

        class Meta:
            template = "cms/blocks/uitour_button.html"
            label = "UI Tour Button"
            label_format = "{custom_label} {pretranslated_label}"
            value_class = UITourButtonValue
            form_layout = blocks.BlockGroup(
                children=["pretranslated_label", "custom_label", "button_type", "wallpaper", "treatment_tag_name"],
                settings=["settings"],
            )

        def clean(self, value):
            value = super().clean(value)
            if value.get("button_type") == UITOUR_BUTTON_SET_NEWTAB_WALLPAPER and not value.get("wallpaper"):
                raise StructBlockValidationError(block_errors={"wallpaper": ValidationError("A wallpaper is required for this button type.")})
            if value.get("button_type") == UITOUR_BUTTON_SET_TREATMENT_TAG:
                tag_name = value.get("treatment_tag_name") or ""
                if not tag_name:
                    tag_name_error = "A treatment tag name is required for this button type."
                elif tag_name.startswith(UITOUR_TREATMENT_TAG_PREF_PREFIX):
                    tag_name_error = f"Leave out the '{UITOUR_TREATMENT_TAG_PREF_PREFIX}' prefix; Firefox adds it."
                elif any(character.isspace() for character in tag_name):
                    tag_name_error = "The name can't contain spaces."
                else:
                    tag_name_error = None
                if tag_name_error:
                    raise StructBlockValidationError(block_errors={"treatment_tag_name": ValidationError(tag_name_error)})
            return value

    return _UITourButtonBlock(**kwargs)


def FXAccountButtonBlock(themes=BUTTON_THEMES, **kwargs):
    class _FXAccountButtonBlock(LabelSourceMixin, blocks.StructBlock):
        settings = BaseButtonSettings(themes=themes)

        class Meta:
            template = "cms/blocks/fxa_button.html"
            label = "Firefox Account Button"
            label_format = "{custom_label} {pretranslated_label}"
            value_class = BaseButtonValue
            form_layout = blocks.BlockGroup(
                children=["pretranslated_label", "custom_label"],
                settings=["settings"],
            )

    return _FXAccountButtonBlock(**kwargs)


def SetAsDefaultButtonBlock(themes=BUTTON_THEMES, **kwargs):
    class _SetAsDefaultButtonBlock(LabelSourceMixin, blocks.StructBlock):
        settings = BaseButtonSettings(themes=themes)
        snippet = LocalizedLiveSnippetChooserBlock("cms.SetAsDefaultSnippet", label="Set as Default Snippet")

        class Meta:
            template = "cms/blocks/set_as_default_button.html"
            label = "Set As Default Button"
            label_format = "{custom_label} {pretranslated_label}"
            value_class = BaseButtonValue
            form_layout = blocks.BlockGroup(
                children=["pretranslated_label", "custom_label", "snippet"],
                settings=["settings"],
            )

    return _SetAsDefaultButtonBlock(**kwargs)


def QRCodeModalButtonBlock(themes=BUTTON_THEMES, **kwargs):
    class _QRCodeModalButtonBlock(LabelSourceMixin, blocks.StructBlock):
        settings = BaseButtonSettings(themes=themes)
        url = OverridableQRCodeURLBlock()
        heading = blocks.CharBlock(label="Modal heading")
        content = blocks.CharBlock(label="Modal caption", required=False)

        class Meta:
            template = "cms/blocks/qr-code-modal-button.html"
            label = "QR Code Modal Button"
            label_format = "{custom_label} {pretranslated_label}"
            value_class = BaseButtonValue
            form_layout = blocks.BlockGroup(
                children=["pretranslated_label", "custom_label", "url", "heading", "content"],
                settings=["settings"],
            )

    return _QRCodeModalButtonBlock(**kwargs)


class VideoModalButtonValue(BaseButtonValue):
    def get_video_id(self) -> str:
        return get_youtube_video_id(self.get("video_url")) or ""


def VideoModalButtonBlock(themes=BUTTON_THEMES, **kwargs):
    class _VideoModalButtonBlock(LabelSourceMixin, blocks.StructBlock):
        settings = BaseButtonSettings(themes=themes)
        video_url = blocks.URLBlock(
            label="YouTube URL",
            help_text="The video opens in a modal and starts playing.",
            validators=[validate_youtube_url],
        )
        video_title = blocks.CharBlock(
            label="Video title",
            help_text="Describes the video for screen readers.",
        )

        class Meta:
            template = "cms/blocks/video-modal-button.html"
            label = "Video Modal Button"
            label_format = "{custom_label} {pretranslated_label}"
            value_class = VideoModalButtonValue
            form_layout = blocks.BlockGroup(
                children=["pretranslated_label", "custom_label", "video_url", "video_title"],
                settings=["settings"],
            )

    return _VideoModalButtonBlock(**kwargs)


def DownloadFirefoxButtonSettings(themes=BUTTON_THEMES, **kwargs):
    themes = themes or BUTTON_THEME_CHOICES.keys()

    class _DownloadFirefoxButtonSettings(blocks.StructBlock):
        theme = blocks.ChoiceBlock(
            choices=[(theme, BUTTON_THEME_CHOICES[theme]) for theme in themes],
            required=len(themes) == 1,
            inline_form=True,
        )
        size = blocks.ChoiceBlock(
            choices=BUTTON_SIZE_CHOICES,
            default="",
            required=False,
            label="Button Size",
            inline_form=True,
        )
        icon_position = IconPositionBlock(inline_form=True)
        icon = IconChoiceBlock(required=False)
        analytics_id = UUIDBlock(
            label="Analytics ID",
            help_text="Unique identifier for analytics tracking. Leave blank to auto-generate.",
            required=False,
        )
        show_default_browser_checkbox = blocks.BooleanBlock(
            required=False,
            default=False,
            help_text="Show 'Set as default browser' checkbox to Windows users. Attention! This will affect all download buttons on the page.",
        )
        show_extra_links = blocks.BooleanBlock(
            required=False,
            default=True,
            help_text="Display a link to the Privacy Notice and a note about unsupported systems (for user in those systems) below the button.",
        )
        specific_version = blocks.ChoiceBlock(
            choices=[
                ("default", "Default (auto-detect)"),
                ("win", "Windows 32-bit"),
                ("win64", "Windows 64-bit"),
                ("win64-aarch64", "Windows ARM64/AArch64"),
                ("osx", "macOS"),
                ("linux64", "Linux 64-bit"),
                ("linux64-aarch64", "Linux ARM64/AArch64"),
            ],
            default="default",
            label="Specific Version",
            help_text="Force a specific platform build. Leave as Default for auto-detection.",
        )

        class Meta:
            icon = "cog"
            collapsed = True
            label = "Settings"
            label_format = (
                "Theme: {theme} - Size: {size} - Icon: {icon} ({icon_position}) - Analytics ID: {analytics_id} - "
                "Show Default Browser Checkbox: {show_default_browser_checkbox}"
            )
            form_classname = "compact-form struct-block"
            value_class = IconStructValue

    return _DownloadFirefoxButtonSettings(**kwargs)


def DownloadFirefoxButtonBlock(themes=BUTTON_THEMES, **kwargs):
    class _DownloadFirefoxButtonBlock(LabelSourceMixin):
        settings = DownloadFirefoxButtonSettings(themes=themes)

        class Meta:
            label = "Download Firefox Button"
            label_format = "{custom_label} {pretranslated_label}"
            template = "cms/blocks/download-firefox-button.html"
            value_class = BaseButtonValue

    return _DownloadFirefoxButtonBlock(**kwargs)


class StoreButtonBlock(blocks.StructBlock):
    store = blocks.ChoiceBlock(
        choices=[
            ("android", "Android (Google Play)"),
            ("ios", "iOS (App Store)"),
        ],
        label="Store",
    )

    class Meta:
        label = "Store Button"
        label_format = "Store Button - {store}"
        template = "cms/blocks/store-button.html"


def FirefoxFocusButtonBlock(themes=BUTTON_THEMES, **kwargs):
    class _FirefoxFocusButtonBlock(LabelSourceMixin, blocks.StructBlock):
        settings = BaseButtonSettings(themes=themes)
        store = blocks.ChoiceBlock(
            choices=[
                ("android", "Android (Google Play)"),
                ("ios", "iOS (App Store)"),
            ],
            label="Store",
        )

        class Meta:
            label = "Firefox Focus Button"
            label_format = "{custom_label} {pretranslated_label}"
            template = "cms/blocks/firefox-focus-button.html"
            value_class = BaseButtonValue
            form_layout = blocks.BlockGroup(
                children=["pretranslated_label", "custom_label", "store"],
                settings=["settings"],
            )

    return _FirefoxFocusButtonBlock(**kwargs)


class ReferralDownloadBlock(blocks.StaticBlock):
    """Download buttons + referral consent checkbox for the referral invitee page.

    No editable fields — the invitation code is injected at request time via
    ReferralGetFirefoxPage.get_context(). Only valid in ReferralGetFirefoxPage.
    """

    class Meta:
        template = "cms/blocks/referral-download-cta.html"
        label = "Referral Download CTA"


def MixedButtonsBlock(
    button_types: list,
    min_num: int,
    max_num: int,
    themes=BUTTON_THEMES,
    label=None,
    template="cms/blocks/mixed-buttons.html",
    **kwargs,
):
    """
    Creates a StreamBlock that can contain either regular buttons or UI Tour buttons.

    The min_num and max_num parameters control the total number of buttons (combined).

    Example: min_num=0 and max_num=2 allows up to 2 buttons, or up to 2 UI Tour
    buttons, or up to 1 of each.
    """
    button_blocks = {
        BUTTON_TYPE: ButtonBlock(themes=themes),
        UITOUR_BUTTON_TYPE: UITourButtonBlock(themes=themes),
        SET_AS_DEFAULT_BUTTON: SetAsDefaultButtonBlock(themes=themes),
        FXA_BUTTON_TYPE: FXAccountButtonBlock(themes=themes),
        DOWNLOAD_BUTTON_TYPE: DownloadFirefoxButtonBlock(themes=themes),
        STORE_BUTTON_TYPE: StoreButtonBlock(),
        FOCUS_BUTTON_TYPE: FirefoxFocusButtonBlock(themes=themes),
        QR_CODE_MODAL_BUTTON_TYPE: QRCodeModalButtonBlock(themes=themes),
        VIDEO_MODAL_BUTTON_TYPE: VideoModalButtonBlock(themes=themes),
        REFERRAL_DOWNLOAD_BUTTON_TYPE: ReferralDownloadBlock(),
    }
    if label is None:
        # Code calls every list of buttons "buttons"; only editors see the singular.
        label = "Button" if max_num == 1 else "Buttons"
    return blocks.StreamBlock(
        [(button_type, button_blocks[button_type]) for button_type in button_types],
        max_num=max_num,
        min_num=min_num,
        label=label,
        template=template,
        **kwargs,
    )


def ButtonRowBlock(allow_uitour=False, max_buttons=3, **kwargs):
    class _ButtonRowBlock(blocks.StructBlock):
        orientation = blocks.ChoiceBlock(
            choices=[
                ("stacked", "Stacked (one per line)"),
                ("horizontal", "Horizontal (side by side)"),
            ],
            default="horizontal",
            required=False,
        )
        spacing = blocks.ChoiceBlock(
            choices=[
                ("", "No spacing"),
                ("small", "Small"),
                ("large", "Large"),
            ],
            default="",
            required=False,
        )
        alignment = blocks.ChoiceBlock(
            choices=[
                ("", "Center"),
                ("start", "Start"),
                ("end", "End"),
            ],
            default="",
            required=False,
        )
        auto_width_buttons = blocks.BooleanBlock(
            required=False,
            default=False,
            label="Auto-width Buttons",
            help_text="When stacked, shrink buttons to fit their content instead of stretching full width.",
        )
        buttons = MixedButtonsBlock(
            button_types=get_button_types(allow_uitour),
            min_num=1,
            max_num=max_buttons,
        )
        supporting_text = RichTextBlock(
            features=LIMITED_TEXT_FEATURES,
            required=False,
            label="Supporting text",
            help_text="Optional short text shown below the buttons.",
        )

        class Meta:
            label = "Buttons with Layout"
            label_format = "Buttons with Layout"
            template = "cms/blocks/button-row.html"
            form_layout = blocks.BlockGroup(
                children=["buttons", "supporting_text"],
                settings=["orientation", "spacing", "alignment", "auto_width_buttons"],
            )

    return _ButtonRowBlock(**kwargs)


class CTASettings(blocks.StructBlock):
    analytics_id = UUIDBlock(
        label="Analytics ID",
        help_text="Unique identifier for analytics tracking. Leave blank to auto-generate.",
        required=False,
    )

    class Meta:
        icon = "cog"
        collapsed = True
        label = "Settings"
        label_format = "Analytics ID: {analytics_id}"
        form_classname = "compact-form struct-block"


class CTABlock(blocks.StructBlock):
    settings = CTASettings()
    label = blocks.CharBlock(label="Link Text")
    link = SpringfieldLinkBlock()

    class Meta:
        label = "Link"
        label_format = "Link - {label}"
        template = "cms/blocks/cta-link.html"


# Tags


class TagBlock(blocks.StructBlock):
    title = blocks.CharBlock()
    icon = IconChoiceBlock()
    icon_position = IconPositionBlock(default="before", inline_form=True)
    color = blocks.ChoiceBlock(
        choices=[
            ("purple", "Purple"),
            ("grey", "Grey"),
        ],
        default="purple",
        required=False,
        inline_form=True,
    )

    class Meta:
        template = "cms/blocks/tag.html"
        label = "Tag"
        label_format = "Tag - {title}"
        form_classname = "compact-form struct-block"
        value_class = IconStructValue


class TagsBlock(blocks.ListBlock):
    def __init__(self, *args, **kwargs):
        child = TagBlock()
        super().__init__(child, *args, **kwargs)

    class Meta:
        template = "cms/blocks/tags-list.html"
        label = "Tags"
        label_format = "Tags"


class CertificationItemBlock(blocks.StructBlock):
    text = blocks.CharBlock()
    link = SpringfieldLinkBlock(required=False)

    class Meta:
        icon = "tag"
        label = "Certification"
        label_format = "{text}"


class CertificationListBlock(blocks.StructBlock):
    list_items = blocks.ListBlock(CertificationItemBlock(), min_num=1)

    class Meta:
        icon = "tag"
        label = "Certification List"
        label_format = "Certification List"
        template = "cms/blocks/certification-list.html"


# Comparison Table


class ComparisonTableCellBlock(blocks.StructBlock):
    content = blocks.CharBlock(label="Cell content", required=False, help_text="Leave empty if you want to only fill the space.")
    column_span = blocks.ChoiceBlock(
        (
            (1, 1),
            (2, 2),
            (3, 3),
        ),
        default=1,
        help_text="Amount of columns this value will visually occupy in the table.",
        inline_form=True,
    )

    class Meta:
        label = "Comparison table cell"
        form_layout = blocks.BlockGroup(
            children=["content"],
            settings=["column_span"],
        )


class ComparisonTableRowBlock(blocks.StructBlock):
    cells = blocks.ListBlock(ComparisonTableCellBlock, min_num=1, max_num=4)

    class Meta:
        label = "Comparison table row"


class ComparisonTableBlock(blocks.StructBlock):
    """Comparison table block, with a highlightable column."""

    highlighted_column = blocks.ChoiceBlock(
        (
            (1, "Column 1"),
            (2, "Column 2"),
            (3, "Column 3"),
            (4, "Column 4"),
        ),
        default=None,
        required=False,
        help_text="Column to be visually highlighted. The column may or not exist. Disabled on mobile if the behavior is stacked.",
        inline_form=True,
    )
    mobile_behavior = blocks.ChoiceBlock(
        (
            ("scroll", "Horizontal scroll"),
            ("stacked", "Stacked"),
        ),
        default="scroll",
        inline_form=True,
    )
    header_row = blocks.ListBlock(ComparisonTableRowBlock, min_num=1, max_num=1)
    content_rows = blocks.ListBlock(ComparisonTableRowBlock, min_num=1)
    supporting_text = RichTextBlock(
        features=LIMITED_TEXT_FEATURES,
        required=False,
        label="Supporting text",
        help_text="Optional short text shown below the table.",
    )

    class Meta:
        template = "cms/blocks/comparison-table.html"
        label = "Comparison Table"
        form_layout = blocks.BlockGroup(
            children=["header_row", "content_rows", "supporting_text"],
            settings=["highlighted_column", "mobile_behavior"],
        )


# Browser Comparison Table
#
# Compares Firefox against other browsers, with its own styles: its cells hold a
# browser logo or a Yes/No/Limited result rather than the plain text the
# comparison table above takes.

COMPARISON_RESULT_CHOICES = (
    ("yes", ftl_lazy("browser-comparison-result-yes", ftl_files=["cms/browser-comparison"])),
    ("no", ftl_lazy("browser-comparison-result-no", ftl_files=["cms/browser-comparison"])),
    ("limited", ftl_lazy("browser-comparison-result-limited", ftl_files=["cms/browser-comparison"])),
)

COMPARISON_RESULT_ICONS = {
    "yes": "checkmark-circle-fill",
    "no": "close-circle",
    "limited": "circle-semi-filled",
}


class ComparisonResultValue(blocks.StructValue):
    """Maps the stored result choice to what the template renders."""

    @property
    def icon_name(self) -> str:
        return COMPARISON_RESULT_ICONS.get(self["result"], "")

    @property
    def display_label(self) -> str:
        # The choice's own label is the visible text unless the author overrode it.
        return self["label"] or dict(COMPARISON_RESULT_CHOICES).get(self["result"], "")


class ComparisonResultBlock(blocks.StructBlock):
    """Yes/No/Limited indicator: an icon with its label underneath."""

    result = blocks.ChoiceBlock(COMPARISON_RESULT_CHOICES, default="yes")
    label = blocks.CharBlock(
        required=False,
        help_text='Text below the icon. Leave empty to use the result\'s own name: "Yes", "No" or "Limited".',
    )

    class Meta:
        icon = "circle-check"
        label = "Comparison result"
        label_format = "Comparison result - {result}"
        template = "cms/blocks/comparison-result.html"
        value_class = ComparisonResultValue


class ComparisonImageHeaderBlock(blocks.StructBlock):
    """An image with a label underneath it, for browser comparison table headers."""

    image = ImageChooserBlock(help_text="Image displayed above the label, such as a product logo.")
    dark_mode_image = ImageChooserBlock(required=False, help_text="Optional dark mode image variant.")
    image_alt = blocks.CharBlock(
        label="Alt Text",
        required=False,
        default="",
        help_text="Text for screen readers describing the image. Leave empty when the label below the image already describes it.",
    )
    label = blocks.CharBlock(help_text="Text displayed below the image.")

    class Meta:
        icon = "image"
        label = "Image header"
        label_format = "Image header - {label}"
        template = "cms/blocks/comparison-image-header.html"


class BrowserComparisonTableCellContentBlock(blocks.StreamBlock):
    """Optional richer cell content, used instead of the cell's plain text."""

    comparison_result = ComparisonResultBlock()
    image_header = ComparisonImageHeaderBlock()

    class Meta:
        label = "Optional content"


class BrowserComparisonTableCellBlock(blocks.StructBlock):
    content = blocks.CharBlock(label="Cell content", required=False, help_text="Leave empty if you want to only fill the space.")
    optional_content = BrowserComparisonTableCellContentBlock(
        max_num=1,
        min_num=0,
        required=False,
        help_text="Add a comparison result or an image header to display instead of the cell content above.",
    )
    column_span = blocks.ChoiceBlock(
        (
            (1, 1),
            (2, 2),
            (3, 3),
        ),
        default=1,
        help_text="Amount of columns this value will visually occupy in the table.",
        inline_form=True,
    )

    class Meta:
        label = "Browser comparison table cell"
        form_layout = blocks.BlockGroup(
            children=["content", "optional_content"],
            settings=["column_span"],
        )


class BrowserComparisonTableRowBlock(blocks.StructBlock):
    cells = blocks.ListBlock(BrowserComparisonTableCellBlock, min_num=1, max_num=4)

    class Meta:
        label = "Browser comparison table row"


class BrowserComparisonTableBlock(blocks.StructBlock):
    """Table comparing Firefox against other browsers, with a highlightable column.

    The highlighted column's logo is enlarged and lifted above the table.
    """

    highlighted_column = blocks.ChoiceBlock(
        (
            (1, "Column 1"),
            (2, "Column 2"),
            (3, "Column 3"),
            (4, "Column 4"),
        ),
        default=None,
        required=False,
        help_text="Column to be visually highlighted. The column may or not exist. Disabled on mobile if the behavior is stacked.",
        inline_form=True,
    )
    mobile_behavior = blocks.ChoiceBlock(
        (
            ("scroll", "Horizontal scroll"),
            ("stacked", "Stacked"),
        ),
        default="scroll",
        inline_form=True,
    )
    header_row = blocks.ListBlock(BrowserComparisonTableRowBlock, min_num=1, max_num=1)
    content_rows = blocks.ListBlock(BrowserComparisonTableRowBlock, min_num=1)
    supporting_text = RichTextBlock(
        features=LIMITED_TEXT_FEATURES,
        required=False,
        label="Supporting text",
        help_text="Optional short text shown below the table.",
    )

    class Meta:
        template = "cms/blocks/browser-comparison-table.html"
        label = "Browser Comparison Table"
        form_layout = blocks.BlockGroup(
            children=["header_row", "content_rows", "supporting_text"],
            settings=["highlighted_column", "mobile_behavior"],
        )


# Media


class ImageVariantsBlockSettings(blocks.StructBlock):
    dark_mode_image = ImageChooserBlock(
        required=False,
        label="Dark Mode Image",
        help_text="Optional dark mode image variant",
    )
    mobile_image = ImageChooserBlock(
        required=False,
        label="Mobile Image",
        help_text="Optional mobile image variant",
    )
    dark_mode_mobile_image = ImageChooserBlock(
        required=False,
        label="Dark Mode Mobile Image",
        help_text="Optional dark mode mobile image variant",
    )

    class Meta:
        icon = "image"
        collapsed = True
        label = "Image variants"
        label_format = ""
        form_classname = "compact-form struct-block"


def ImageVariantsBlock(required=True, *args, **kwargs):
    class _ImageVariantsBlock(RequireAltTextMixin, blocks.StructBlock):
        alt_text_fields = ("image",)

        image = ImageChooserBlock(required=required)
        image_alt = blocks.CharBlock(
            label="Alt Text",
            required=False,
            default="",
            help_text="Text for screen readers describing the image.",
        )
        settings = ImageVariantsBlockSettings()

        class Meta:
            label = "Image"
            label_format = "Image - {image}"
            template = "cms/blocks/image-variants.html"

    return _ImageVariantsBlock(*args, **kwargs)


class ImageCaptionBlock(blocks.StructBlock):
    image = ImageVariantsBlock()
    caption = RichTextBlock(
        features=HEADING_TEXT_FEATURES,
        required=False,
        label="Caption",
        help_text="Text displayed below the image.",
    )
    link = SpringfieldLinkBlock(required=False, label="Image Link", help_text="Optional destination when the image is clicked.")
    layout = blocks.ChoiceBlock(
        choices=[
            ("default", "Default"),
            ("expanded", "Expanded"),
            ("full", "Full Width"),
        ],
        default="default",
        inline_form=True,
    )

    class Meta:
        icon = "image"
        label = "Image + Caption"
        label_format = "Image + Caption - {caption}"
        template = "cms/blocks/image-caption.html"
        form_layout = blocks.BlockGroup(
            children=["image", "caption", "link"],
            settings=["layout"],
        )


class VideoBlock(blocks.StructBlock):
    source = VideoSourceBlock()
    alt = blocks.CharBlock(label="Alt Text", default="", help_text="Text for screen readers describing the video.")
    aspect_ratio = blocks.ChoiceBlock(
        choices=VIDEO_ASPECT_RATIO_CHOICES,
        default="",
        required=False,
        label="Aspect Ratio",
        help_text="Match this to the file's real dimensions so it isn't stretched or cropped. Leave as Default if already 16:9.",
    )

    class Meta:
        label = "Video (with audio)"
        # {source} reaches through the selector to the chosen source's first field, so a collapsed
        # block still reads "Video - https://...".
        label_format = "Video - {source}"
        template = "cms/blocks/video.html"
        value_class = VideoSourceValue
        form_layout = blocks.BlockGroup(children=["source", "alt"], settings=["aspect_ratio"])


def AnimationBlock(required=True, *args, **kwargs):
    class _AnimationBlock(blocks.StructBlock):
        source = AnimationSourceBlock(required=required)
        alt = blocks.CharBlock(
            required=required,
            default="",
            label="Alt Text",
            help_text="Text for screen readers describing the video.",
        )
        playback = blocks.ChoiceBlock(
            choices=[
                ("autoplay_loop", "Autoplay (loop)"),
                ("autoplay_once", "Autoplay (play once)"),
            ],
            default="autoplay_loop",
            label="Playback",
            help_text="Controls how the animation plays. Autoplay (loop) plays continuously. Autoplay (play once) plays on load then stops.",
            inline_form=True,
        )
        show_pause_button = blocks.BooleanBlock(default=False, required=False)
        aspect_ratio = blocks.ChoiceBlock(
            choices=VIDEO_ASPECT_RATIO_CHOICES,
            default="",
            required=False,
            label="Aspect Ratio",
            help_text="Match this to the file's real dimensions so it isn't stretched or cropped. Leave as Default if already 16:9.",
        )

        class Meta:
            label = "Animation (no audio)"
            label_format = "Animation - {source}"
            template = "cms/blocks/animation.html"
            value_class = VideoSourceValue
            form_layout = blocks.BlockGroup(
                children=["source", "alt"],
                settings=["playback", "show_pause_button", "aspect_ratio"],
            )

    return _AnimationBlock(*args, **kwargs)


class QRCodeBlock(blocks.StructBlock):
    data = QRCodeURLBlock()
    background = ImageChooserBlock(
        required=False,
        help_text="This QR Code background should be 1200x675, expecting a 300px square directly in the center. "
        "This image will be cropped to a square on mobile.",
    )

    class Meta:
        label = "QR Code"
        label_format = "QR Code - {data}"
        template = "cms/blocks/qr-code.html"


class ReferralControlsBlock(blocks.StructBlock):
    """Copy / QR / share controls for a referral invite link.

    Two different URLs are in play, and these controls must only ever expose the
    second one:

    * ``/invite/?ref_key=TEST23456X000000`` -- the referrer's own hub page. Private.
    * ``/get-firefox/?invitation=1ABCDEFGHJKMNPQRS`` -- the link handed to friends.

    ``ReferralHubPage.get_context`` maps the first to the second and publishes it
    as ``invite_url`` on the template context, so the URL is deliberately not
    editable here; editors only control the labels. Renders nothing when
    ``invite_url`` is empty, which is the case for a hub page opened without a
    ``ref_key``.
    """

    copy_label = blocks.CharBlock(default="Copy link", help_text="Label for the button that copies the invite link.")
    copy_success_label = blocks.CharBlock(default="Link copied!", help_text="Label shown briefly after the link is copied.")
    email_label = blocks.CharBlock(default="Share by email", help_text="Label for the link that opens an email draft.")
    email_subject = blocks.CharBlock(
        default="I am inviting you to try Firefox",
        help_text="Subject line of the email draft.",
    )
    email_body = blocks.TextBlock(
        default=(
            "Here's how to download Firefox. I wanted to share a browser with you "
            "that protects your privacy and gives you more control online. {invite link}"
        ),
        help_text=(
            "Body of the email draft. Use {invite link} where the invitation link should go. "
            "If you leave it out, the link is appended to the end so it is never missing."
        ),
    )
    qr_heading = blocks.CharBlock(
        default="Scan the QR code",
        required=False,
        help_text="Heading shown above the QR code. Leave empty to show no heading.",
    )
    qr_label = blocks.CharBlock(default="Scan to open the invite link", help_text="Accessible label for the QR dialog and shown under the QR code.")

    class Meta:
        label = "Referral controls"
        label_format = "Referral controls"
        template = "cms/blocks/referral-controls.html"


class SharingLinksBlock(blocks.StructBlock):
    """A row of buttons for sharing a URL: copy it, email it or show it as a QR code."""

    copy_label = blocks.CharBlock(default="Copy link", label="Share this button label", help_text="Label for the button that copies the link.")
    copy_success_label = blocks.CharBlock(default="Link copied!", help_text="Label shown briefly after the link is copied.")
    url = blocks.URLBlock(label="Share this URL", help_text="The link that is copied, emailed and encoded in the QR code.")
    show_url = blocks.BooleanBlock(required=False, default=True, label="Show URL", help_text="Show the URL as a link above the buttons.")
    email_label = blocks.CharBlock(
        default="Share by email",
        help_text="Read by screen readers for the email button, which only shows an icon.",
    )
    email_subject = blocks.CharBlock(required=False, label="E-mail subject")
    email_body = blocks.TextBlock(
        required=False,
        label="E-mail body",
        help_text="A short paragraph for the email draft. The shared URL is added to the end.",
    )
    qr_label = blocks.CharBlock(
        default="Show QR code",
        label="QR code button label",
        help_text="Read by screen readers for the QR code button, which only shows an icon, and for its modal.",
    )
    qr_heading = blocks.RichTextBlock(features=HEADING_TEXT_FEATURES, required=False, label="QR code modal heading")
    qr_text = blocks.RichTextBlock(features=EXPANDED_TEXT_FEATURES, required=False, label="QR code modal text")
    analytics_id = UUIDBlock(
        label="Analytics ID",
        help_text="Unique identifier for analytics tracking. Leave blank to auto-generate.",
        required=False,
    )

    class Meta:
        label = "Sharing Links"
        label_format = "Sharing Links - {url}"
        icon = "link"
        template = "cms/blocks/sharing-links.html"
        form_layout = blocks.BlockGroup(
            children=["copy_label", "url", "email_subject", "email_body", "qr_heading", "qr_text"],
            settings=["show_url", "copy_success_label", "email_label", "qr_label", "analytics_id"],
        )


class TabReferralControlsBlock(blocks.StreamBlock):
    """Wrapper making ReferralControlsBlock a genuinely optional tab field.

    A nested StructBlock cannot be used directly: StructValue is an OrderedDict
    that is always populated with its children's defaults, so it is always
    truthy and the template could never tell "not added" from "added". A
    StreamBlock capped at one child is the same approach MediaBlock uses.
    """

    referral_controls = ReferralControlsBlock()

    class Meta:
        label = "Referral controls"


class BadgeBlock(blocks.StructBlock):
    """One milestone marker in an impact dashboard.

    ``number`` does double duty: it is the threshold compared against the
    referrer's install count, and the number rendered on the badge. There is
    deliberately no separate "display" field to drift out of sync with it.

    ``heading`` and ``message`` are the dashboard's summary for the stretch of
    the journey where this badge is the last one earned, so they belong to the
    badge rather than to the dashboard.
    """

    image = ImageChooserBlock(required=False, help_text="Badge artwork. Optional.")
    number = blocks.IntegerBlock(
        min_value=1,
        help_text=(
            "The milestone this badge marks, and the number shown on it. The badge is "
            "marked achieved once the referrer's install count reaches this number."
        ),
        classname="compact-input",
    )
    singular_label = blocks.CharBlock(
        default="person",
        help_text='Word after the number when the number is exactly 1, e.g. "person" in "1 person".',
    )
    plural_label = blocks.CharBlock(
        default="people",
        help_text='Word after the number for any other number, e.g. "people" in "5 people".',
    )
    badge_name = blocks.CharBlock(
        required=True,
        help_text='Badge name, like "Connector", "Supporter", etc.',
    )
    heading = blocks.CharBlock(
        required=True,
        label="Summary heading",
        help_text=(
            "Heading shown above the badges while this is the highest badge unlocked, e.g. "
            '"You are a Supporter!" Use {install count} where the number of successful '
            "installs should go."
        ),
    )
    message = blocks.CharBlock(
        required=True,
        label="Message",
        help_text=(
            "Line shown under the summary heading while this is the highest badge unlocked. "
            "Use {install count} where the number of successful installs should go, e.g. "
            '"You have helped {install count} people switch to Firefox."'
        ),
    )

    class Meta:
        label = "Badge"
        label_format = "{badge_name} - {number}"
        # No template: rendered by the loop in cms/blocks/impact-dash.html, the
        # same way RoadmapItemBlock is rendered by roadmap-list-section.html.


class ImpactDashBlock(blocks.StructBlock):
    """Badge array showing a referrer's progress against invite milestones.

    Above the badges sits one summary -- a heading and a message -- chosen by
    progress: the pair belonging to the furthest badge unlocked, or
    ``locked_heading``/``locked_content`` while none is.
    """

    #: Placeholder an editor writes in a heading or message to mark where the install
    #: count goes. Same convention as {invite link} in ReferralControlsBlock.email_body.
    INSTALL_COUNT_TOKEN = "{install count}"

    locked_heading = blocks.CharBlock(
        required=True,
        label="Heading if no badge is unlocked",
        help_text=(
            "Heading shown above the badges while no badge has been unlocked yet. Once a badge "
            "is unlocked, that badge's own heading replaces it. Use {install count} where the "
            "number of successful installs should go."
        ),
    )
    locked_content = blocks.CharBlock(
        required=True,
        label="Message if no badge is unlocked",
        help_text=(
            "Line shown under the heading while no badge has been unlocked yet. Once a badge is "
            "unlocked, that badge's own message replaces it. Use {install count} where the "
            "number of successful installs should go."
        ),
    )
    badges = blocks.ListBlock(BadgeBlock(), min_num=1, label="Badges")

    class Meta:
        icon = "list-ul"
        label = "Impact dashboard"
        label_format = "Impact dashboard"
        template = "cms/blocks/impact-dash.html"

    def get_context(self, value, parent_context=None):
        """Resolve each badge against the referrer's install count."""
        context = super().get_context(value, parent_context=parent_context)
        install_count = self._coerce_count((parent_context or {}).get("install_count"))
        badges = [self._badge_context(badge, install_count) for badge in value.get("badges") or []]
        heading, content = self._summary_source(value, badges)
        context["install_count"] = install_count
        context["badges"] = badges
        context["summary_heading"] = self._resolve_summary(heading, install_count)
        context["summary_content"] = self._resolve_summary(content, install_count)
        return context

    @staticmethod
    def _summary_source(value, badges) -> tuple[str, str]:
        """The heading and message to show above the badges, before token substitution.

        Both halves come from one source, never mixed across milestones.

        The furthest milestone reached is the badge achieved with the largest number,
        picked by number rather than by position, because the editor's list is not guaranteed to be sorted.

        With nothing unlocked there is no badge summary to show, so the
        dashboard's own locked pair stands in. Both halves are required of the
        editor, but a half left blank in legacy or imported JSON renders as
        nothing.
        """
        achieved = [badge for badge in badges if badge["is_achieved"]]
        if not achieved:
            return value.get("locked_heading") or "", value.get("locked_content") or ""

        furthest = max(achieved, key=lambda badge: badge["number"])
        return furthest["heading"], furthest["message"]

    @classmethod
    def _resolve_summary(cls, raw, install_count: int) -> str:
        """Substitute the editor's {install count} token with the resolved count."""
        summary = (raw or "").strip()
        if not summary:
            return ""

        return summary.replace(cls.INSTALL_COUNT_TOKEN, str(install_count))

    @staticmethod
    def _coerce_count(raw) -> int:
        """Never let a missing, empty or non-numeric context value raise."""
        try:
            return max(int(raw), 0)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _badge_context(badge, install_count: int) -> dict:
        number = max(badge.get("number") or 0, 1)
        singular = (badge.get("singular_label") or "").strip()
        # Only reachable via legacy/imported JSON, as both fields are required
        # with defaults. Falling back means a badge can never render a bare
        # number with no word after it.
        plural = (badge.get("plural_label") or "").strip() or singular
        return {
            "image": badge.get("image"),
            "number": number,
            "label": singular if number == 1 else plural,
            "badge_name": (badge.get("badge_name") or "").strip(),
            "is_achieved": install_count >= number,
            # Exactly on this milestone, the connector to the next badge shows no progress.
            "is_at_milestone": install_count == number,
            # Read by _summary_source, not by the badge itself: only the highest
            # achieved badge's pair is rendered, above the badge array.
            "heading": (badge.get("heading") or "").strip(),
            "message": (badge.get("message") or "").strip(),
        }


class TabImpactDashBlock(blocks.StreamBlock):
    """Wrapper making ImpactDashBlock a genuinely optional tab field.

    Same reason as TabReferralControlsBlock: a nested StructBlock's StructValue
    is an always-populated OrderedDict, so it is always truthy and the template
    could never tell "not added" from "added".
    """

    impact_dash = ImpactDashBlock()

    class Meta:
        label = "Impact dashboard"


class TabComparisonTableBlock(blocks.StreamBlock):
    """Wrapper making ComparisonTableBlock a genuinely optional tab field.

    Same reason as TabReferralControlsBlock: a nested StructBlock's StructValue
    is an always-populated OrderedDict, so it is always truthy and the template
    could never tell "not added" from "added".
    """

    comparison_table = ComparisonTableBlock()

    class Meta:
        label = "Comparison table"


class TabBrowserComparisonTableBlock(blocks.StreamBlock):
    """Wrapper making BrowserComparisonTableBlock a genuinely optional tab field.

    Same reason as TabComparisonTableBlock: a nested StructBlock's StructValue
    is an always-populated OrderedDict, so it is always truthy and the template
    could never tell "not added" from "added".
    """

    browser_comparison_table = BrowserComparisonTableBlock()

    class Meta:
        label = "Browser comparison table"


class TabMediaBlock(blocks.StreamBlock):
    image = ImageVariantsBlock(required=False)
    animation = AnimationBlock(required=False)

    class Meta:
        label = "Media"
        template = "cms/blocks/media.html"


class TabBlock(blocks.StructBlock):
    tab_name = blocks.CharBlock(label="Tab name")
    icon = IconChoiceBlock(required=False, label="Tab icon", help_text="Optional icon shown before the tab name in the tab list.")
    detected_browser = blocks.ChoiceBlock(
        choices=DETECTED_BROWSER_CHOICES,
        default="",
        required=False,
        label="Detected browser",
        help_text="Auto-select this tab for visitors using this browser. Leave empty to never auto-select it. "
        "Visitors on Firefox, or on a browser no tab claims, get the Chrome tab.",
    )
    heading = RichTextBlock(features=HEADING_TEXT_FEATURES, required=False)
    media = TabMediaBlock(max_num=1, required=False)
    description = RichTextBlock(features=EXPANDED_TEXT_FEATURES, required=False)
    referral_controls = TabReferralControlsBlock(max_num=1, min_num=0, required=False)
    impact_dash = TabImpactDashBlock(max_num=1, min_num=0, required=False)
    comparison_table = TabComparisonTableBlock(max_num=1, min_num=0, required=False)
    browser_comparison_table = TabBrowserComparisonTableBlock(max_num=1, min_num=0, required=False)
    supporting_text = RichTextBlock(
        features=LIMITED_TEXT_FEATURES,
        required=False,
        label="Supporting text",
        help_text="Optional short text shown at the end of the tab.",
    )

    class Meta:
        label = "Tab"
        label_format = "{tab_name}"
        template = "cms/blocks/tab.html"
        value_class = IconStructValue


class TabsBlock(blocks.StructBlock):
    section_id = blocks.CharBlock(
        label="Section ID",
        help_text="Unique identifier used to namespace the tab element IDs. Must be unique across the page.",
    )
    tabs = blocks.ListBlock(TabBlock(), required=False)

    class Meta:
        label = "Tabs"
        label_format = "{section_id}"
        template = "cms/blocks/tabs.html"


class NonReferralTabBlock(TabBlock):
    """A tab without Referral controls or Impact dashboard, which only work on referral pages."""

    referral_controls = None
    impact_dash = None


class NonReferralTabsBlock(TabsBlock):
    tabs = blocks.ListBlock(NonReferralTabBlock(), required=False)


def MediaBlock(allow_tabs=False, allow_referral_tabs=False, *args, **kwargs):
    """
    Args:
        allow_referral_tabs: If True, tabs offer Referral controls and Impact dashboard.
    """
    local_blocks = []
    if allow_tabs:
        tabs_block = TabsBlock if allow_referral_tabs else NonReferralTabsBlock
        local_blocks.append(("tabs", tabs_block(required=False)))

    class _MediaBlock(blocks.StreamBlock):
        image = ImageVariantsBlock(required=False)
        video = VideoBlock(required=False)
        animation = AnimationBlock(required=False)
        qr_code = QRCodeBlock(required=False)

        class Meta:
            label = "Media"
            template = "cms/blocks/media.html"

    return _MediaBlock(local_blocks or None, *args, **kwargs)


# Content


class SmartWindowInstructionsBlock(blocks.StructBlock):
    pre_typewriter_text = blocks.CharBlock(default="Prompt to try", required=False)
    typewriter_text = blocks.CharBlock(required=False, help_text="This text will animated as if being typed, mimicking a Smart Window prompt.")
    instructions = RichTextBlock(features=HEADING_TEXT_FEATURES, label="Instructions")

    class Meta:
        label = "Smart Window Instructions"
        label_format = "Smart Window Instructions - {instructions}"
        template = "cms/blocks/smart-window-instructions.html"


def BaseContentBlock(allow_uitour=False, allow_sharing_links=False, **kwargs):
    """Content stream for heading-led blocks.

    Args:
        allow_sharing_links: If True, adds the Sharing Links block. Only used in BannerBlock.
    """
    local_blocks = []
    if allow_sharing_links:
        local_blocks.append(("sharing_links", SharingLinksBlock()))

    class _BaseContentBlock(blocks.StreamBlock):
        tags = TagsBlock(min_num=0, max_num=3, default=[])
        rich_text = RichTextBlock(features=EXPANDED_TEXT_FEATURES, template="cms/blocks/rich_text_block_body.html")
        buttons = MixedButtonsBlock(
            button_types=get_button_types(allow_uitour),
            min_num=0,
            max_num=5,
            required=False,
        )

        class Meta:
            label = "Content"
            label_format = "Content"
            template = "cms/blocks/base_content.html"

    return _BaseContentBlock(local_blocks or None, **kwargs)


class MediaContentSettings(blocks.StructBlock):
    media_after = blocks.BooleanBlock(
        required=False,
        default=False,
        label="Media After",
        inline_form=True,
        help_text="Place media after text content on desktop",
    )
    narrow = blocks.BooleanBlock(
        required=False,
        default=False,
        label="Narrow Layout",
        inline_form=True,
        help_text="Narrow the media element",
    )
    show_to = ConditionalDisplayBlock(
        label="Show To",
        help_text="Control which users can see this content block",
    )
    remove_border_radius = blocks.BooleanBlock(required=False, default=False, help_text="Remove rounded borders from media.")

    class Meta:
        icon = "cog"
        collapsed = True
        label = "Settings"
        label_format = "Media After: {media_after} - Show to: {show_to}"
        form_classname = "compact-form struct-block"


def MediaContentBlock(allow_uitour=False, *args, **kwargs):
    """Factory function to create MediaContentBlock with appropriate button types.

    Args:
        allow_uitour: If True, allows both regular buttons and UI Tour buttons.
                      If False, only allows regular buttons.
    """

    class _MediaContentBlock(SpringfieldStructBlock):
        settings = MediaContentSettings()
        media = MediaBlock(max_num=1)
        heading = HeadingBlock(required=False)
        content = blocks.StreamBlock(
            [
                ("tags", TagsBlock(min_num=0, max_num=3, default=[])),
                ("rich_text", RichTextBlock(features=EXPANDED_TEXT_FEATURES, template="cms/blocks/rich_text_block_body.html")),
                ("smart_window_instructions", SmartWindowInstructionsBlock()),
                ("contact_form", ContactFormBlock()),
                (
                    "buttons",
                    MixedButtonsBlock(
                        button_types=get_button_types(allow_uitour),
                        min_num=0,
                        max_num=2,
                        required=False,
                    ),
                ),
                ("sharing_links", SharingLinksBlock()),
            ]
        )

        class Meta:
            label = "Media + Content"
            label_format = "{heading}"
            template = "cms/blocks/media-content.html"

    return _MediaContentBlock(*args, **kwargs)


class IconListItemValue(blocks.StructValue):
    @property
    def icon_name(self):
        return self.get("icon") or ""

    @property
    def icon_url(self):
        icon_block = self.block.child_blocks["icon"]
        return icon_block.get_thumbnail_url(self.get("icon") or "")


class IconListItemBlock(blocks.StructBlock):
    icon = IconChoiceBlock()
    text = RichTextBlock(features=HEADING_TEXT_FEATURES)

    class Meta:
        icon = "list-ul"
        label = "Icon List Item"
        label_format = "{text}"
        value_class = IconListItemValue


class IconListWithImageBlock(RequireAltTextMixin, blocks.StructBlock):
    alt_text_fields = ("image",)

    image = ImageChooserBlock()
    image_alt = blocks.CharBlock(
        label="Alt Text",
        required=False,
        default="",
        help_text="Text for screen readers describing the image.",
    )
    list_items = blocks.ListBlock(IconListItemBlock())

    class Meta:
        label = "Icon List with Image"
        label_format = "Icon List with Image"
        template = "cms/blocks/icon-list-with-image.html"


CODE_PROSE_LANGUAGES = {"prompt", "output"}

CODE_LANGUAGE_CHOICES = [
    ("", "Plain text"),
    ("prompt", "Prompt"),
    ("output", "Model output"),
    ("javascript", "JavaScript"),
    ("typescript", "TypeScript"),
    ("python", "Python"),
    ("cpp", "C++"),
    ("rust", "Rust"),
    ("bash", "Shell"),
    ("json", "JSON"),
    ("html", "HTML"),
    ("css", "CSS"),
]

# Programming language names shown above the block; the template labels prompts and output with Fluent strings.
CODE_LANGUAGE_LABELS = {value: label for value, label in CODE_LANGUAGE_CHOICES if value and value not in CODE_PROSE_LANGUAGES}


def highlight_code(language: str, code: str) -> str:
    """Return Pygments HTML for the code, using classes rather than inline styles (CSP blocks those).

    A language Pygments doesn't know, e.g. one later removed from the choices, falls back to escaped plain text.
    """
    try:
        lexer = get_lexer_by_name(language)
    except ClassNotFound:
        return escape(code)
    return highlight(code, lexer, HtmlFormatter(nowrap=True, classprefix="tok-"))


class CodeBlockValue(blocks.StructValue):
    def language_label(self) -> str:
        return CODE_LANGUAGE_LABELS.get(self.get("language") or "", "")

    def is_prose(self) -> bool:
        return self.get("language") in CODE_PROSE_LANGUAGES

    def highlighted_code(self) -> str:
        language = self.get("language") or ""
        code = self.get("code") or ""
        if not language or language in CODE_PROSE_LANGUAGES:
            return escape(code)
        # Pygments escapes the source, and the fallback is escaped too.
        return mark_safe(highlight_code(language, code))


class CodeBlock(blocks.StructBlock):
    language = blocks.ChoiceBlock(
        choices=CODE_LANGUAGE_CHOICES,
        default="",
        required=False,
        label="Language",
        help_text="Adds colours and a label. Prompt and Model output wrap long lines; code scrolls sideways.",
    )
    code = blocks.TextBlock(
        label="Code",
        help_text="Paste the code snippet here. Code isn't sent for translation; Prompt and Model output text is.",
    )
    caption = blocks.CharBlock(
        required=False,
        default="",
        label="Caption",
        help_text="Optional, e.g. the file the code comes from.",
    )

    class Meta:
        label = "Code"
        label_format = "Code - {code}"
        template = "cms/blocks/code.html"
        value_class = CodeBlockValue
        form_classname = "struct-block fl-admin-code-block"

    def get_translatable_segments(self, value):
        """Send the caption for translation, and the text too when it's a prompt or model output, never code."""
        fields = ["caption", "code"] if value.get("language") in CODE_PROSE_LANGUAGES else ["caption"]
        return [StringSegmentValue(field, value.get(field) or "") for field in fields]

    def restore_translated_segments(self, value, segments):
        for segment in segments:
            value[segment.path] = segment.render_text()
        return value


class QuoteBlock(blocks.StructBlock):
    style = blocks.ChoiceBlock(
        choices=[
            ("", "Standard"),
            ("pull", "Pull quote"),
            ("passage", "Passage"),
        ],
        required=False,
        default="",
        label="Style",
        help_text=(
            "Standard for someone quoted. Pull quote for one short line from the article; "
            "it adds its own quotation mark, so leave yours out. Passage for long extracts, definitions or lists of comments."
        ),
    )
    quote = blocks.RichTextBlock(
        features=HEADING_TEXT_FEATURES,
        label="Quote",
        help_text="The quoted text.",
    )
    author = blocks.CharBlock(
        required=False,
        label="Author",
        help_text="Optional attribution for the quote.",
    )
    authors_title = blocks.CharBlock(
        required=False,
        default="",
        label="Author's title",
        help_text="Optional title for the author of the quote.",
    )

    class Meta:
        label = "Quote"
        label_format = "Quote - {author}"
        template = "cms/blocks/quote.html"


class IconListBlock(blocks.StructBlock):
    list_items = blocks.ListBlock(IconListItemBlock(), min_num=1)

    class Meta:
        icon = "list-ul"
        label = "Icon List"
        label_format = "Icon List"
        template = "cms/blocks/icon-list.html"


class NumberedListItemBlock(blocks.StructBlock):
    heading = blocks.RichTextBlock(features=HEADING_TEXT_FEATURES)
    text = blocks.RichTextBlock(features=HEADING_TEXT_FEATURES)

    class Meta:
        icon = "list-ol"
        label = "Numbered List Item"
        label_format = "{heading}"


class NumberedListBlock(blocks.StructBlock):
    list_items = blocks.ListBlock(NumberedListItemBlock(), min_num=1)

    class Meta:
        icon = "list-ol"
        label = "Numbered List"
        label_format = "Numbered List"
        template = "cms/blocks/numbered-list.html"


class TimelineBlock(blocks.StructBlock):
    list_items = blocks.ListBlock(HeadingBlock(required=True, all_required=True), min_num=1)

    class Meta:
        icon = "time"
        label = "Timeline"
        label_format = "Timeline"
        template = "cms/blocks/timeline.html"


# Cards


class StepCardSettings(blocks.StructBlock):
    expand_link = blocks.BooleanBlock(
        required=False,
        default=False,
        help_text="Expand the link click area to the whole card",
    )


def StepCardBlock(allow_uitour=False, *args, **kwargs):
    """Factory function to create StepCardBlock with appropriate button types.

    Args:
        allow_uitour: If True, allows both regular buttons and UI Tour buttons.
                      If False, only allows regular buttons.
    """

    class _StepCardBlock(blocks.StructBlock):
        settings = StepCardSettings()
        image = ImageVariantsBlock()
        eyebrow = RichTextBlock(features=HEADING_TEXT_FEATURES, required=False)
        headline = RichTextBlock(features=HEADING_TEXT_FEATURES)
        content = RichTextBlock(features=HEADING_TEXT_FEATURES, required=False)
        buttons = MixedButtonsBlock(
            button_types=get_button_types(allow_uitour),
            themes=[BUTTON_LINK],
            min_num=0,
            max_num=1,
            required=False,
        )

        class Meta:
            template = "cms/blocks/step-card.html"
            label = "Step Card"
            label_format = "{headline}"

    return _StepCardBlock(*args, **kwargs)


def StepCardListBlock(allow_uitour=False, *args, **kwargs):
    """Factory function to create StepCardListBlock with appropriate button types.

    Args:
        allow_uitour: If True, allows both regular buttons and UI Tour buttons.
                      If False, only allows regular buttons.
    """

    class _StepCardListBlock(blocks.StructBlock):
        cards = blocks.ListBlock(StepCardBlock(allow_uitour=allow_uitour))

        class Meta:
            template = "cms/blocks/step-cards-list.html"
            label = "Step Cards List"
            label_format = "Step Cards List"

    return _StepCardListBlock(*args, **kwargs)


class CardTestimonialBlock(blocks.StructBlock):
    content = RichTextBlock(features=HEADING_TEXT_FEATURES)
    attribution = RichTextBlock(
        features=HEADING_TEXT_FEATURES,
        required=False,
        help_text="Optional. Leave blank to show the quote with no attribution.",
    )
    attribution_role = RichTextBlock(features=HEADING_TEXT_FEATURES, required=False)
    attribution_image = ImageVariantsBlock(required=False)

    class Meta:
        template = "cms/blocks/card-testimonial.html"
        label = "Testimonial"
        label_format = "Testimonial - {attribution}"


class CardMediaBlock(blocks.StreamBlock):
    icon = IconChoiceBlock(template="cms/blocks/card-icon.html", label="Icon")
    pictogram = ImageVariantsBlock(template="cms/blocks/card-pictogram.html", label="Pictogram")
    media = MediaBlock(max_num=1, label="Full width media")

    class Meta:
        max_num = 1
        label = "Media"


def CardBlock(allow_uitour=False, max_buttons=3, *args, **kwargs):
    class _CardSettings(blocks.StructBlock):
        variant = blocks.ChoiceBlock(
            choices=[
                ("", "Default"),
                ("outline", "Outline"),
                ("filled", "Filled"),
            ],
            required=False,
            default="",
            inline_form=True,
        )
        align = blocks.ChoiceBlock(
            choices=[
                ("start", "Start"),
                ("center", "Center"),
                ("end", "End"),
            ],
            required=False,
            default="start",
            inline_form=True,
        )
        expand_link = blocks.BooleanBlock(
            required=False,
            default=False,
            help_text="Expand the link click area to the whole card",
        )
        show_to = ConditionalDisplayBlock(
            label="Show To",
            help_text="Control which users can see this content block",
        )

        class Meta:
            icon = "cog"
            collapsed = True
            label = "Settings"
            label_format = "Variant: {variant} - Align: {align} - Show to: {show_to}"
            form_classname = "compact-form struct-block"

    class _CardBlock(blocks.StructBlock):
        settings = _CardSettings()
        media = CardMediaBlock(required=False)
        content = blocks.StreamBlock(
            [
                ("heading", HeadingBlock()),
                ("tags_list", TagsBlock(min_num=0, max_num=3, default=[])),
                ("content", RichTextBlock(features=EXPANDED_TEXT_FEATURES, required=False)),
                ("pictogram", ImageVariantsBlock(template="cms/blocks/card-pictogram.html", label="Pictogram")),
                ("testimonial", CardTestimonialBlock()),
                ("buttons", ButtonRowBlock(allow_uitour=allow_uitour, max_buttons=max_buttons)),
            ]
        )

        class Meta:
            template = "cms/blocks/card.html"
            label = "Card"
            label_format = "Card - {settings}"

    return _CardBlock(*args, **kwargs)


CARD_VIDEO_DEFAULT_ASPECT_RATIO = Fraction(17, 20)


def get_full_width_media_aspect_ratio(card: blocks.StreamValue.StreamChild) -> Fraction | None:
    """The width / height of the card's full width media, or None when the card has none or its shape is unknown."""
    card_media = card.value["media"]
    if not card_media or card_media[0].block_type != "media" or not card_media[0].value:
        return None
    media = card_media[0].value[0]
    if media.block_type == "image":
        image = media.value["image"]
        return Fraction(image.width, image.height) if image else None
    if media.block_type in ("video", "animation"):
        aspect_ratio = media.value["aspect_ratio"]
        return Fraction(aspect_ratio) if aspect_ratio else CARD_VIDEO_DEFAULT_ASPECT_RATIO
    return None


class CardsListValue(InnerHeadingsValue):
    def get_media_aspect_ratio(self) -> str:
        """The `width / height` all cards' full width media is shown at, or "" when any card lacks full width media.

        "tallest" picks the narrowest ratio, so shorter media sit at the bottom with space above.
        "smallest" picks the widest ratio, so taller media are cropped to it.
        """
        aspect_ratios = [get_full_width_media_aspect_ratio(card) for card in self["cards"]]
        if not aspect_ratios or None in aspect_ratios:
            return ""
        if self["settings"]["image_alignment"] == "smallest":
            aspect_ratio = max(aspect_ratios)
        else:
            aspect_ratio = min(aspect_ratios)
        return f"{aspect_ratio.numerator} / {aspect_ratio.denominator}"


def CardsListBlock(allow_uitour=False, max_buttons=3, *args, **kwargs):
    """Factory function to create CardsListBlock with appropriate button types.

    Args:
        allow_uitour: If True, allows both regular buttons and UI Tour buttons.
                      If False, only allows regular buttons.
        max_buttons: Maximum number of buttons allowed in each card's button row.
    """

    class _CardsListSettings(blocks.StructBlock):
        container_width = blocks.ChoiceBlock(
            choices=[
                ("", "Default (934px)"),
                ("narrow", "Narrow (725px)"),
                ("wide", "Wide (1170px)"),
                ("fill", "Fill (no max width)"),
                ("scroll", "Scroll"),
            ],
            required=False,
            default="",
            help_text="Max width of the card grid. Use 'Scroll' for a horizontally scrollable row.",
        )
        cards_per_row = blocks.ChoiceBlock(
            choices=[
                ("", "Auto (based on number of cards)"),
                ("2", "2 columns"),
                ("3", "3 columns"),
            ],
            required=False,
            default="",
            help_text="Number of columns on desktop (md+). Leave empty to use the default auto layout.",
        )
        two_wide_xs = blocks.BooleanBlock(
            required=False,
            default=False,
            help_text="Display 2 cards wide on mobile",
        )
        image_alignment = blocks.ChoiceBlock(
            choices=[
                ("tallest", "Tallest image"),
                ("smallest", "Smallest image"),
            ],
            default="tallest",
            help_text="When every card has full width media, line the media up to the tallest one, leaving space above "
            "the shorter ones, or to the smallest one, cropping the taller ones. The light mode desktop images set the "
            "shape, so give dark mode images the same shape.",
        )

        class Meta:
            icon = "cog"
            collapsed = True
            label = "Settings"
            form_classname = "compact-form struct-block"

    class _CardsListBlock(blocks.StructBlock):
        settings = _CardsListSettings()
        cards = blocks.StreamBlock(
            [
                ("card", CardBlock(allow_uitour=allow_uitour, max_buttons=max_buttons)),
            ]
        )

        class Meta:
            value_class = CardsListValue
            template = "cms/blocks/cards-list.html"
            label = "Cards List"
            label_format = "Cards List"

    return _CardsListBlock(*args, **kwargs)


class CardLineItemBlock(blocks.StructBlock):
    pictogram = ImageChooserBlock(
        required=False,
        help_text="Optional custom pictogram image to be displayed on the left of the headings.",
    )
    superheading = RichTextBlock(features=HEADING_TEXT_FEATURES, required=False)
    headline = RichTextBlock(features=HEADING_TEXT_FEATURES)
    content = RichTextBlock(features=EXPANDED_TEXT_FEATURES)
    buttons = MixedButtonsBlock(
        button_types=get_button_types(allow_uitour=False),
        min_num=0,
        max_num=2,
        required=False,
    )


class LineCardsBlock(blocks.StructBlock):
    cards = blocks.ListBlock(CardLineItemBlock())

    class Meta:
        value_class = InnerHeadingsValue
        template = "cms/blocks/line-cards.html"
        label = "Line Cards"
        label_format = "Line Cards"


# Resources


class ResourcesColumnBlock(blocks.StructBlock):
    headline = RichTextBlock(features=HEADING_TEXT_FEATURES)
    list_items = blocks.StreamBlock(
        [
            ("subheading", RichTextBlock(features=HEADING_TEXT_FEATURES)),
            ("link", CTABlock(template="cms/blocks/resources-link.html")),
        ],
        min_num=1,
        label="Items",
    )

    class Meta:
        icon = "list-ul"
        label = "Resources Column"
        label_format = "{headline}"


class ResourcesBlock(blocks.StructBlock):
    columns = blocks.ListBlock(ResourcesColumnBlock(), min_num=1)

    class Meta:
        value_class = InnerHeadingsValue
        template = "cms/blocks/resources.html"
        icon = "list-ul"
        label = "Resources"
        label_format = "Resources"


# Article Cards


class BaseArticleOverridesBlock(RequireAltTextMixin, blocks.StructBlock):
    alt_text_fields = ("image",)

    image = ImageChooserBlock(
        required=False,
        help_text="Optional custom image to override the article's featured image.",
    )
    image_alt = blocks.CharBlock(
        label="Alt Text",
        required=False,
        default="",
        help_text="Text for screen readers describing the image. Used only when a custom image is chosen above.",
    )
    sticker = ImageChooserBlock(
        required=False,
        help_text="Optional custom pictogram image to override the article's pictogram.",
    )
    icon = IconChoiceBlock(
        required=False,
        inline_form=True,
        help_text="Optional icon to display on icon cards.",
    )
    superheading = blocks.CharBlock(
        required=False,
        help_text="Optional custom superheading to override the article's original tag. Only available for illustration and pictogram cards.",
    )
    title = RichTextBlock(
        features=HEADING_TEXT_FEATURES,
        required=False,
        help_text="Optional custom title to override the article's original title.",
    )
    description = RichTextBlock(
        features=HEADING_TEXT_FEATURES,
        required=False,
        help_text="Optional custom description to override the article's original description.",
    )
    link_label = blocks.CharBlock(
        required=False,
        help_text="Optional custom link label to override the article's original call to action text.",
    )
    link = LinkBlock(
        required=False,
        verbose_name="Link override",
        help_text="Optional custom link to override the article's original call to action link. Note: This field is meant to be temporary.",
    )

    class Meta:
        icon = "cog"
        collapsed = True
        label = "Overrides"


class BaseArticleValue(blocks.StructValue):
    def get_article(self) -> ArticleDetailPage | ArticleThemePage:
        return self["article"].specific.localized

    def get_title(self) -> str:
        from springfield.cms.templatetags.cms_tags import remove_p_tag

        overrides = self.get("overrides", {})
        if title := overrides.get("title"):
            return remove_p_tag(richtext(title))
        article_page = self.get_article()
        return article_page.title if article_page else ""

    def get_description(self) -> str:
        from springfield.cms.templatetags.cms_tags import remove_p_tag

        overrides = self.get("overrides", {})
        if description := overrides.get("description"):
            return remove_p_tag(richtext(description))
        article_page = self.get_article()
        if article_page:
            article_page = article_page.specific
            if hasattr(article_page, "description") and article_page.description:
                return remove_p_tag(richtext(article_page.description))
        return ""

    def get_superheading(self) -> str:
        overrides = self.get("overrides", {})
        if superheading := overrides.get("superheading"):
            return superheading
        article_page = self.get_article()
        if article_page:
            article_page = article_page.specific
            if hasattr(article_page, "get_tag") and (tag := article_page.get_tag()):
                return tag.name
        return ""

    def get_link_label(self) -> str:
        overrides = self.get("overrides", {})
        if link_label := overrides.get("link_label"):
            return link_label
        article_page = self.get_article()
        if article_page:
            article_page = article_page.specific
            if hasattr(article_page, "link_text") and article_page.link_text:
                return article_page.link_text
        return ftl("ui-learn-more", ftl_files=["ui"])

    def get_featured_image(self) -> SpringfieldImage | None:
        overrides = self.get("overrides", {})
        if image := overrides.get("image"):
            return image
        article_page = self.get_article()
        if article_page:
            article_page = article_page.specific
            if hasattr(article_page, "featured_image"):
                return article_page.featured_image
        return None

    def get_featured_image_alt(self) -> str:
        """Alt text for whichever image get_featured_image() returned.

        The override's alt only applies when the override supplied the image;
        otherwise the article's own alt describes the article's own picture.
        """
        overrides = self.get("overrides", {})
        if overrides.get("image"):
            return overrides.get("image_alt") or ""
        article_page = self.get_article()
        if article_page:
            return getattr(article_page.specific, "featured_image_alt", "")
        return ""

    def get_pictogram(self) -> SpringfieldImage | None:
        overrides = self.get("overrides", {})
        if pictogram := overrides.get("sticker"):
            return pictogram
        article_page = self.get_article()
        if article_page:
            article_page = article_page.specific
            if hasattr(article_page, "sticker"):
                return article_page.sticker
        return None

    def get_icon(self) -> str:
        overrides = self.get("overrides", {})
        if icon := overrides.get("icon"):
            return icon
        article_page = self.get_article()
        if article_page:
            article_page = article_page.specific
            if hasattr(article_page, "icon") and article_page.icon:
                return article_page.icon
        return "globe"

    def get_link_url(self) -> str:
        overrides = self.get("overrides", {})
        if link := overrides.get("link"):
            url = link.get_url()
            if url:
                return url

        article_page = self.get_article()
        return article_page.get_active_locale_url() if article_page else ""


class ArticleBlock(blocks.StructBlock):
    article = blocks.PageChooserBlock(target_model=("cms.ArticleDetailPage", "cms.ArticleThemePage"))
    overrides = BaseArticleOverridesBlock(required=False)

    class Meta:
        label = "Article"
        label_format = "{article}"
        form_classname = "compact-form struct-block"
        value_class = BaseArticleValue


class ArticlesListSettings(blocks.StructBlock):
    card_type = blocks.ChoiceBlock(
        choices=[
            ("sticker_card", "Pictogram Card"),
            ("illustration_card", "Illustration Card"),
            ("icon_card", "Icon Card"),
            ("sticker_row", "Pictogram Row"),
        ],
        default="sticker_card",
        label="Card Type",
        inline_form=True,
    )

    class Meta:
        icon = "cog"
        collapsed = True
        label = "Settings"
        label_format = "Card Type: {card_type}"
        form_classname = "compact-form struct-block"


class ArticleCardsListBlock(blocks.StructBlock):
    settings = ArticlesListSettings()
    cards = blocks.ListBlock(ArticleBlock())

    class Meta:
        template = "cms/blocks/article-cards-list.html"
        label = "Article Cards List"
        label_format = "Article Cards List"


class RelatedArticleBlock(blocks.StructBlock):
    article = blocks.PageChooserBlock(target_model=("cms.ArticleDetailPage", "cms.ArticleThemePage"))
    overrides = BaseArticleOverridesBlock(required=False)
    tags = blocks.ListBlock(TagBlock(), min_num=0, max_num=3, default=[])

    class Meta:
        label = "Related Article"
        label_format = "{article}"
        form_classname = "compact-form struct-block"
        value_class = BaseArticleValue
        template = "cms/blocks/related-article-card.html"


class RelatedArticlesListBlock(blocks.StructBlock):
    cards = blocks.ListBlock(RelatedArticleBlock())

    class Meta:
        template = "cms/blocks/related-articles-list.html"
        label = "Related Articles List"
        label_format = "Related Articles List"


# Two Column Cards


class TwoColumnCardsSettings(blocks.StructBlock):
    show_to = ConditionalDisplayBlock(
        label="Show To",
        help_text="Control which users can see this content block",
    )
    anchor_id = blocks.CharBlock(
        required=False,
        help_text="Add an ID to make this section linkable from navigation (e.g., 'pricing', 'plans')",
    )
    theme = blocks.ChoiceBlock(
        (
            ("light-dark", "1 - Second card with darker color"),
            ("light-light", "2 - Both cards with lighter color"),
        ),
        default="light-dark",
        help_text=(
            "The combinations are:"
            "- 1: on light mode, the second card will be darker, and on dark mode, the second card will be outlined;"
            "- 2: both cards with similar colors both on light and dark modes."
        ),
    )

    reduce_card_padding = blocks.BooleanBlock(
        required=False,
        default=False,
        label="Reduce Card Padding",
        help_text="Reduce the padding inside the card and the border radius for a tighter layout.",
    )

    class Meta:
        icon = "cog"
        collapsed = True
        label = "Settings"
        label_format = "Anchor ID: {anchor_id} - Show to: {show_to}"
        form_classname = "compact-form struct-block"


class TwoColumnCardSettings(blocks.StructBlock):
    image_position = blocks.ChoiceBlock(
        choices=[
            ("default", "Default"),
            ("top", "Top"),
            ("bottom", "Bottom"),
            ("left", "Left"),
            ("right", "Right"),
            ("bottom-right", "Bottom Right"),
            ("bottom-left", "Bottom Left"),
            ("top-left", "Top Left"),
            ("top-right", "Top Right"),
            ("full-top", "Full Top"),
            ("full-bottom", "Full Bottom"),
        ],
        required=False,
        label="Image Position",
        help_text="Change the position to bleed the image to the edges of the card.",
    )

    class Meta:
        icon = "cog"
        collapsed = True
        label = "Card Settings"
        label_format = "Image Position: {image_position}"
        form_classname = "compact-form struct-block"


def TwoColumnCardBlock(allow_uitour=False, *args, **kwargs):
    class _TwoColumnCardBlock(blocks.StructBlock):
        settings = TwoColumnCardSettings()
        tag = blocks.CharBlock(required=False, label="Card Tag")
        content = blocks.StreamBlock(
            [
                ("heading", HeadingBlock()),
                ("pricing_heading", PricingHeadingBlock()),
                ("rich_text", blocks.RichTextBlock(features=EXPANDED_TEXT_FEATURES)),
                ("icon_list", IconListBlock()),
                ("button_row", ButtonRowBlock(allow_uitour=allow_uitour)),
                ("sharing_links", SharingLinksBlock()),
                ("media", MediaBlock(max_num=1, min_num=0, required=False)),
                ("numbered_list", NumberedListBlock()),
                ("timeline", TimelineBlock()),
            ],
            required=False,
        )

        def clean(self, value):
            value = super().clean(value)
            image_position = value["settings"]["image_position"]
            if not image_position or image_position == "default":
                return value

            content_blocks = list(value["content"])
            media_indices = [index for index, block in enumerate(content_blocks) if block.block_type == "media"]
            if not media_indices:
                return value

            if "top" in image_position and media_indices[0] != 0:
                raise blocks.StructBlockValidationError(
                    non_block_errors=ErrorList(
                        [
                            ValidationError(
                                "When Settings -> Image Position is set to a top option, the Media block must be the first block in the content."
                            )
                        ]
                    )
                )
            elif "bottom" in image_position and media_indices[0] != len(content_blocks) - 1:
                raise blocks.StructBlockValidationError(
                    non_block_errors=ErrorList(
                        [
                            ValidationError(
                                "When Settings -> Image Position is set to a bottom option, the Media block must be the last block in the content."
                            )
                        ]
                    )
                )
            return value

        class Meta:
            label = "Card"
            label_format = "Card"
            template = "cms/blocks/two-column-card.html"

    return _TwoColumnCardBlock(*args, **kwargs)


def TwoColumnCardsBlock(allow_uitour=False, *args, **kwargs):
    class _TwoColumnCardsBlock(blocks.StructBlock):
        settings = TwoColumnCardsSettings()
        cards = blocks.StreamBlock(
            [("card", TwoColumnCardBlock(allow_uitour=allow_uitour))],
            min_num=2,
            max_num=2,
        )

        class Meta:
            template = "cms/blocks/two-column-cards.html"
            label = "Two Column Cards"
            label_format = "Two Column Cards"

    return _TwoColumnCardsBlock(*args, **kwargs)


# Section blocks
class NotificationSettings(blocks.StructBlock):
    icon = IconChoiceBlock(required=False, inline_form=True)
    color = blocks.ChoiceBlock(
        choices=[
            ("purple", "Purple"),
            ("green", "Green"),
            ("orange", "Orange"),
            ("red", "Red"),
        ],
        required=False,
        inline_form=True,
    )
    stacked = blocks.BooleanBlock(
        required=False,
        default=False,
        inline_form=True,
        help_text="Stack icon above message",
    )
    closable = blocks.BooleanBlock(
        required=False,
        default=False,
        inline_form=True,
        help_text="Show close button. Not available for stacked layout.",
    )
    show_to = ConditionalDisplayBlock(
        label="Show To",
        help_text="Control which users can see this content block",
    )
    anchor_id = blocks.CharBlock(
        required=False,
        help_text="Add an ID to make this section linkable from navigation. "
        "Use 'firefox-has-been-updated' on a What's New page to hide the notification "
        "when the user comes from a context where they shouldn't see this message.",
    )

    class Meta:
        icon = "cog"
        collapsed = True
        label = "Settings"
        label_format = "Color: {color} - Icon: {icon} - Stacked: {stacked} - Closable: {closable} - Show to: {show_to}"
        form_classname = "compact-form struct-block"
        value_class = IconStructValue


class NotificationBlock(SpringfieldStructBlock):
    settings = NotificationSettings()
    headline = RichTextBlock(features=HEADING_TEXT_FEATURES, required=False)
    message = RichTextBlock(features=HEADING_TEXT_FEATURES)

    class Meta:
        template = "cms/blocks/notification.html"
        label = "Notification"
        label_format = "{message}"
        form_classname = "compact-form struct-block"
        value_class = NotificationValue


class IntroBlockSettings(blocks.StructBlock):
    layout = blocks.ChoiceBlock(
        choices=(
            ("vertical", "Vertical"),
            ("right", "Media Right"),
            ("left", "Media Left"),
        ),
        default="vertical",
        label="Layout",
        inline_form=True,
    )
    full_width = blocks.BooleanBlock(
        required=False,
        default=False,
        label="Full Width",
        inline_form=True,
        help_text="Renders content using all available horizontal space.",
    )
    slim = blocks.BooleanBlock(
        required=False,
        default=False,
        label="Slim Layout",
        inline_form=True,
        help_text="Use a more compact layout with reduced spacing.",
    )
    show_to = ConditionalDisplayBlock(
        label="Show To",
        help_text="Control which users can see this content block",
    )
    anchor_id = blocks.CharBlock(
        required=False,
        help_text="Add an ID to make this section linkable from navigation (e.g., 'overview', 'features')",
    )
    remove_border_radius = blocks.BooleanBlock(required=False, default=False, help_text="Remove rounded borders from media.")

    class Meta:
        icon = "cog"
        collapsed = True
        label = "Settings"
        label_format = "Layout: {layout} - Slim: {slim} - Anchor ID: {anchor_id} - Show to: {show_to}"
        form_classname = "compact-form struct-block"


def IntroBlock(allow_uitour=False, *args, **kwargs):
    """Factory function to create IntroBlock with appropriate button types.

    Args:
        allow_uitour: If True, allows both regular buttons and UI Tour buttons.
                      If False, only allows regular buttons.
    """

    class _IntroBlock(SpringfieldStructBlock):
        settings = IntroBlockSettings()
        media = MediaBlock(max_num=1, min_num=0, required=False)
        heading = HeadingBlock()
        content = BaseContentBlock(allow_uitour=allow_uitour, required=False)

        class Meta:
            template = "cms/blocks/sections/intro.html"
            label = "Intro"
            label_format = "{heading}"

    return _IntroBlock(*args, **kwargs)


class SectionBlockSettings(blocks.StructBlock):
    show_to = ConditionalDisplayBlock(
        label="Show To",
        help_text="Control which users can see this content block",
    )
    anchor_id = blocks.CharBlock(
        required=False,
        help_text="Add an ID to make this section linkable from navigation (e.g., 'overview', 'features')",
    )

    class Meta:
        icon = "cog"
        collapsed = True
        label = "Settings"
        label_format = "Anchor ID: {anchor_id} - Show to: {show_to}"
        form_classname = "compact-form struct-block"


def SectionBlock(allow_uitour=False, require_heading=True, *args, **kwargs):
    """Factory function to create SectionBlock with appropriate button types.

    Args:
        allow_uitour: If True, allows both regular buttons and UI Tour buttons.
                      If False, only allows regular buttons.
    """

    class _SectionBlock(SpringfieldStructBlock):
        settings = SectionBlockSettings()
        pictogram = ImageChooserBlock(
            required=False,
            help_text=("Optional small (100px) image displayed centered above the heading."),
        )
        heading = HeadingBlock(required=require_heading)
        content = blocks.StreamBlock(
            [
                (
                    "media_content",
                    MediaContentBlock(allow_uitour=allow_uitour),
                ),
                ("form_content", FormContentBlock()),
                ("cards_list", CardsListBlock(allow_uitour=allow_uitour)),
                ("step_cards", StepCardListBlock(allow_uitour=allow_uitour)),
                ("article_cards_list", ArticleCardsListBlock()),
                ("icon_list_with_image", IconListWithImageBlock()),
                ("banner", BannerBlock(allow_uitour=allow_uitour)),
                ("kit_banner", KitBannerBlock(allow_uitour=allow_uitour)),
                ("line_cards", LineCardsBlock(allow_uitour=allow_uitour)),
                ("resources", ResourcesBlock()),
                ("two_column_cards", TwoColumnCardsBlock(allow_uitour=allow_uitour)),
                ("button_row", ButtonRowBlock(allow_uitour=allow_uitour)),
                ("sharing_links", SharingLinksBlock()),
                ("comparison_table", ComparisonTableBlock()),
                ("browser_comparison_table", BrowserComparisonTableBlock()),
                ("certification_list", CertificationListBlock()),
            ],
            required=False,
        )
        buttons = MixedButtonsBlock(
            button_types=get_button_types(allow_uitour),
            min_num=0,
            max_num=1,
            required=False,
        )

        class Meta:
            template = "cms/blocks/sections/section.html"
            label = "Section"
            label_format = "{heading}"

    return _SectionBlock(*args, **kwargs)


def FeaturedImageSectionBlock(allow_uitour=False, *args, **kwargs):
    class _FeaturedImageSectionBlock(SpringfieldStructBlock):
        scroll_to_see_more_snippet = LocalizedLiveSnippetChooserBlock(
            "cms.ScrollToSeeMoreSnippet", label="Scroll To See More Snippet", required=False
        )
        heading = HeadingBlock()
        content = blocks.StreamBlock(
            [
                ("media_content", MediaContentBlock(allow_uitour=allow_uitour)),
                ("cards_list", CardsListBlock(allow_uitour=allow_uitour)),
                ("step_cards", StepCardListBlock(allow_uitour=allow_uitour)),
                ("article_cards_list", ArticleCardsListBlock()),
                ("icon_list_with_image", IconListWithImageBlock()),
                ("banner", BannerBlock(allow_uitour=allow_uitour)),
                ("kit_banner", KitBannerBlock(allow_uitour=allow_uitour)),
                ("line_cards", LineCardsBlock(allow_uitour=allow_uitour)),
                ("button_row", ButtonRowBlock(allow_uitour=allow_uitour)),
                ("sharing_links", SharingLinksBlock()),
            ],
            required=False,
        )
        media = MediaBlock(max_num=1)

        class Meta:
            template = "cms/blocks/featured-image-section.html"
            label = "Featured Image Section"
            label_format = "{heading}"
            form_layout = blocks.BlockGroup(
                children=["heading", "content", "media"],
                settings=["scroll_to_see_more_snippet"],
            )

    return _FeaturedImageSectionBlock(*args, **kwargs)


# Topic list


def TopicBlock(allow_uitour=False, *args, **kwargs):
    class _TopicBlock(RequireAltTextMixin, blocks.StructBlock):
        alt_text_fields = ("image",)

        short_title = blocks.CharBlock(
            label="Short Title",
            help_text="Text to be used on the sidebar link.",
        )
        anchor_id = blocks.CharBlock(
            help_text="Add an ID to make this section linkable from the sidebar (e.g., 'privacy-online', 'data-control')",
        )
        image = ImageChooserBlock(
            label="Image",
            help_text="Image shown at the top of the topic heading.",
        )
        image_alt = blocks.CharBlock(
            label="Alt Text",
            required=False,
            default="",
            help_text="Text for screen readers describing the image.",
        )
        heading = HeadingBlock()
        content = RichTextBlock(features=HEADING_TEXT_FEATURES)
        buttons = MixedButtonsBlock(
            button_types=get_button_types(allow_uitour),
            min_num=0,
            max_num=3,
            required=False,
        )

        class Meta:
            template = "cms/blocks/topic.html"
            label = "Topic"
            label_format = "{heading}"

    return _TopicBlock(*args, **kwargs)


def TopicListBlock(allow_uitour=False, *args, **kwargs):
    class _TopicListBlock(blocks.StructBlock):
        topics = blocks.ListBlock(TopicBlock(allow_uitour=allow_uitour), min=1)

        class Meta:
            value_class = InnerHeadingsValue
            template = "cms/blocks/sections/topic-list.html"
            label = "Topic List"
            label_format = "{heading}"

    return _TopicListBlock(*args, **kwargs)


# Banners


class BannerSettings(blocks.StructBlock):
    theme = blocks.ChoiceBlock(
        (
            ("default", "Default"),
            ("outlined", "Outlined"),
            ("purple-radial-gradient", "Purple Radial Gradient"),
            ("dark-purple-gradient", "Dark Purple Gradient"),
            ("dark-purple-gradient-inverted", "Dark Purple Gradient Inverted"),
        ),
        default="default",
        inline_form=True,
    )
    media_after = blocks.BooleanBlock(
        required=False,
        default=False,
        label="Media After",
        inline_form=True,
        help_text="Place media after text content on desktop.",
    )
    show_to = ConditionalDisplayBlock(
        label="Show To",
        help_text="Control which users can see this content block",
    )
    anchor_id = blocks.CharBlock(
        required=False,
        help_text="Add an ID to make this section linkable from navigation (e.g., 'overview', 'features')",
    )
    slim = blocks.BooleanBlock(
        required=False,
        default=False,
        label="Slim Layout",
        inline_form=True,
        help_text="Use a more compact layout with reduced spacing and a smaller headline.",
    )
    remove_border_radius = blocks.BooleanBlock(required=False, default=False, help_text="Remove rounded borders from media.")
    centralize_content = blocks.BooleanBlock(required=False, default=False)

    class Meta:
        icon = "cog"
        collapsed = True
        label = "Settings"
        label_format = "Theme: {theme} - Media After: {media_after} - Anchor ID: {anchor_id} - Show to: {show_to}"
        form_classname = "compact-form struct-block"


def BannerBlock(allow_uitour=False, *args, **kwargs):
    """Factory function to create BannerBlock with appropriate button types."""

    class _BannerBlock(SpringfieldStructBlock):
        settings = BannerSettings()
        media = MediaBlock(max_num=1, min_num=0, required=False)
        heading = HeadingBlock()
        content = BaseContentBlock(allow_uitour=allow_uitour, allow_sharing_links=True, required=False)

        class Meta:
            template = "cms/blocks/sections/banner.html"
            label = "Banner"
            label_format = "{heading}"

    return _BannerBlock(*args, **kwargs)


class KitBannerSettings(blocks.StructBlock):
    theme = blocks.ChoiceBlock(
        (
            ("filled", "No Kit Image"),
            ("filled-small", "With Small Curious Kit"),
            ("filled-large", "With Large Curious Kit"),
            ("filled-face", "With Sitting Kit"),
            ("filled-tail", "With Kit Tail"),
            ("curious-animation", "With Curious Kit Animation"),
        ),
        default="filled",
        inline_form=True,
    )
    background_theme = blocks.ChoiceBlock(
        (("purple-radial-gradient", "Purple Radial Gradient"), ("dark-purple-gradient", "Dark Purple Gradient")),
        default="purple-radial-gradient",
        inline_form=True,
    )
    show_to = ConditionalDisplayBlock(
        label="Show To",
        help_text="Control which users can see this content block",
    )
    anchor_id = blocks.CharBlock(
        required=False,
        help_text="Add an ID to make this section linkable from navigation (e.g., 'overview', 'features')",
    )

    class Meta:
        icon = "cog"
        collapsed = True
        label = "Settings"
        label_format = "Theme: {theme} - Anchor ID: {anchor_id} - Show to: {show_to}"
        form_classname = "compact-form struct-block"


def KitBannerBlock(allow_uitour=False, button_themes=BUTTON_THEMES, *args, **kwargs):
    """Factory function to create KitBannerBlock with appropriate button types."""

    class _KitBannerBlock(SpringfieldStructBlock):
        settings = KitBannerSettings()
        heading = HeadingBlock()
        content = BaseContentBlock(allow_uitour=allow_uitour, required=False)

        class Meta:
            template = "cms/blocks/sections/kit-banner.html"
            label = "Kit Banner"
            label_format = "{heading}"

    return _KitBannerBlock(*args, **kwargs)


# Homepage


class KitBlockSettings(blocks.StructBlock):
    slim = blocks.BooleanBlock(
        required=False,
        default=False,
        label="Slim Layout",
        inline_form=True,
        help_text="Use a more compact layout with reduced spacing.",
    )
    show_to = ConditionalDisplayBlock(
        label="Show To",
        help_text="Control which users can see this content block",
    )

    class Meta:
        icon = "cog"
        collapsed = True
        label = "Settings"
        label_format = "Slim: {slim} - Show to: {show_to}"
        form_classname = "compact-form struct-block"


def KitIntroBlock(allow_uitour=False, allow_referral_download=False, allow_media_above_buttons=False, *args, **kwargs):
    """Kit Intro hero section.

    Args:
        allow_media_above_buttons: If True, adds an optional media field rendered
            between the heading and the buttons. Only used in ShareFirefoxPage.
    """
    local_blocks = []
    if allow_media_above_buttons:
        local_blocks.append(
            (
                "media_above_buttons",
                MediaBlock(
                    max_num=1,
                    min_num=0,
                    required=False,
                    help_text="Sits between the heading and the buttons.",
                ),
            )
        )

    class _KitIntroBlock(SpringfieldStructBlock):
        settings = KitBlockSettings()
        scroll_to_see_more_snippet = LocalizedLiveSnippetChooserBlock(
            "cms.ScrollToSeeMoreSnippet",
            label="Scroll To See More Snippet",
            required=False,
            help_text="Only shown when the block has media.",
        )
        heading = HeadingBlock()
        buttons = MixedButtonsBlock(
            button_types=get_button_types(allow_uitour=allow_uitour, allow_referral_download=allow_referral_download),
            min_num=0,
            max_num=2,
            required=False,
        )
        # The referral download CTA renders fixed IDs, so the page allows only one, and only in the first row.
        buttons_below = MixedButtonsBlock(
            button_types=get_button_types(allow_uitour=allow_uitour),
            min_num=0,
            max_num=2,
            required=False,
            label="Buttons below",
            help_text="A second row of buttons, below the first row and its privacy notice.",
        )
        media = MediaBlock(
            max_num=1,
            min_num=0,
            required=False,
            help_text="Sits below the buttons, flush with the bottom edge of the section.",
        )

        class Meta:
            template = "cms/blocks/kit-intro.html"
            label = "Kit Intro"
            label_format = "{heading}"
            form_layout = blocks.BlockGroup(
                children=["heading", *(["media_above_buttons"] if allow_media_above_buttons else []), "buttons", "buttons_below", "media"],
                settings=["settings", "scroll_to_see_more_snippet"],
            )

    return _KitIntroBlock(local_blocks or None, *args, **kwargs)


class CarouselSlide(blocks.StructBlock):
    headline = RichTextBlock(features=HEADING_TEXT_FEATURES)
    image = ImageVariantsBlock()


class CarouselSettings(blocks.StructBlock):
    show_to = ConditionalDisplayBlock(
        label="Show To",
        help_text="Control which users can see this content block",
    )
    anchor_id = blocks.CharBlock(
        required=False,
        default="",
        help_text="Add an ID to make this section linkable from navigation (e.g., 'overview', 'features')",
    )

    class Meta:
        icon = "cog"
        collapsed = True
        label = "Settings"
        label_format = "Anchor ID: {anchor_id} - Show to: {show_to}"
        form_classname = "compact-form struct-block"


class CarouselBlock(SpringfieldStructBlock):
    settings = CarouselSettings()
    heading = HeadingBlock()
    buttons = MixedButtonsBlock(
        button_types=get_button_types(allow_uitour=False),
        min_num=0,
        max_num=2,
        required=False,
    )
    slides = blocks.ListBlock(CarouselSlide(), min_num=2, max_num=5)

    class Meta:
        template = "cms/blocks/sections/home-carousel.html"
        label = "Carousel"
        label_format = "{heading}"


class SlidingCarouselItemBlock(blocks.StructBlock):
    heading = HeadingBlock(all_required=True)
    media = MediaBlock(max_num=1)

    class Meta:
        label = "Slide"
        label_format = "{heading}"


class SlidingCarouselBlock(blocks.StructBlock):
    settings = CarouselSettings()
    slides = blocks.ListBlock(SlidingCarouselItemBlock(), min_num=2, max_num=6)

    class Meta:
        value_class = InnerHeadingsValue
        template = "cms/blocks/sliding-carousel.html"
        label = "Sliding Carousel"
        label_format = "Sliding Carousel"


class ShowcaseSettings(blocks.StructBlock):
    layout = blocks.ChoiceBlock(
        choices=[
            ("default", "Default"),
            ("expanded", "Expanded"),
            ("full", "Full Width"),
        ],
        default="default",
        inline_form=True,
    )

    class Meta:
        icon = "cog"
        collapsed = True
        label = "Settings"
        label_format = "Layout: {layout}"
        form_classname = "compact-form struct-block"


def ShowcaseBlock(allow_tabs=False, allow_referral_tabs=False, *args, **kwargs):
    class _ShowcaseBlock(SpringfieldStructBlock):
        settings = ShowcaseSettings()
        headline = RichTextBlock(features=HEADING_TEXT_FEATURES)
        description = RichTextBlock(features=HEADING_TEXT_FEATURES, required=False)
        media = MediaBlock(allow_tabs=allow_tabs, allow_referral_tabs=allow_referral_tabs, max_num=1)
        caption_title = RichTextBlock(features=HEADING_TEXT_FEATURES, required=False)
        caption_description = RichTextBlock(features=HEADING_TEXT_FEATURES, required=False)
        buttons = MixedButtonsBlock(
            button_types=get_button_types(),
            min_num=0,
            max_num=2,
            required=False,
        )

        class Meta:
            template = "cms/blocks/sections/showcase.html"
            label = "Showcase"
            label_format = "{headline}"

    return _ShowcaseBlock(*args, **kwargs)


class CardGalleryCard(blocks.StructBlock):
    icon = IconChoiceBlock()
    superheading = RichTextBlock(features=HEADING_TEXT_FEATURES, required=False)
    headline = RichTextBlock(features=HEADING_TEXT_FEATURES)
    description = RichTextBlock(features=EXPANDED_TEXT_FEATURES)
    buttons = MixedButtonsBlock(
        button_types=get_button_types(),
        min_num=0,
        max_num=1,
        required=False,
    )
    image = ImageVariantsBlock()

    class Meta:
        value_class = IconStructValue


class CardGalleryCallout(blocks.StructBlock):
    superheading = RichTextBlock(features=HEADING_TEXT_FEATURES, required=False)
    headline = RichTextBlock(features=HEADING_TEXT_FEATURES)
    description = RichTextBlock(features=EXPANDED_TEXT_FEATURES)


class CardGalleryBlock(SpringfieldStructBlock):
    show_to = ConditionalDisplayBlock(
        label="Show To",
        help_text="Control which users can see this content block",
    )
    heading = HeadingBlock()
    main_card = CardGalleryCard()
    secondary_card = CardGalleryCard()
    callout_card = CardGalleryCallout()
    buttons = MixedButtonsBlock(
        button_types=get_button_types(),
        min_num=0,
        max_num=1,
        required=False,
    )

    class Meta:
        template = "cms/blocks/sections/card-gallery.html"
        label = "Card Gallery"
        label_format = "{heading}"
        form_layout = blocks.BlockGroup(
            children=["heading", "main_card", "secondary_card", "callout_card", "buttons"],
            settings=["show_to"],
        )


class HomeKitBannerSettings(blocks.StructBlock):
    show_to = ConditionalDisplayBlock(
        label="Show To",
        help_text="Control which users can see this content block",
    )
    anchor_id = blocks.CharBlock(
        required=False,
        help_text="Add an ID to make this section linkable from navigation (e.g., 'overview', 'features')",
    )

    class Meta:
        icon = "cog"
        collapsed = True
        label = "Settings"
        label_format = "Anchor ID: {anchor_id} - Show to: {show_to}"
        form_classname = "compact-form struct-block"


def HomeKitBannerBlock(allow_uitour=False, *args, **kwargs):
    """Factory function to create KitBannerBlock with appropriate button types."""

    class _HomeKitBannerBlock(SpringfieldStructBlock):
        settings = HomeKitBannerSettings()
        heading = HeadingBlock()
        qr_code = QRCodeURLBlock(required=False)
        buttons = MixedButtonsBlock(
            button_types=get_button_types(allow_uitour),
            min_num=0,
            max_num=2,
            required=False,
        )

        class Meta:
            template = "cms/blocks/sections/home-kit-banner.html"
            label = "Home Kit Banner"
            label_format = "{heading}"

    return _HomeKitBannerBlock(*args, **kwargs)


# Mobile


class MobileStoreQRCodeBlock(RequireAltTextMixin, SpringfieldStructBlock):
    """Block for displaying mobile app store buttons with a QR code."""

    alt_text_fields = ("mobile_image",)

    heading = HeadingBlock()
    qr_code_data = QRCodeURLBlock()
    mobile_image = ImageChooserBlock(
        label="Mobile Image",
        help_text="Image shown on mobile instead of the QR code.",
    )
    mobile_image_alt = blocks.CharBlock(
        label="Alt Text",
        required=False,
        default="",
        help_text="Text for screen readers describing the image.",
    )

    class Meta:
        template = "cms/blocks/sections/mobile-store-qr-code.html"
        label = "Mobile Store Button / QR Code"
        label_format = "{heading}"


# Roadmap Page

ROADMAP_STATUS_LABELS = {
    "exploring": ftl_lazy("roadmap-status-exploring", ftl_files=["cms/roadmap"]),
    "in-progress": ftl_lazy("roadmap-status-in-progress", ftl_files=["cms/roadmap"]),
    "testing": ftl_lazy("roadmap-status-testing", ftl_files=["cms/roadmap"]),
    "coming-soon": ftl_lazy("roadmap-status-coming-soon", ftl_files=["cms/roadmap"]),
    "recently-shipped": ftl_lazy("roadmap-status-recently-shipped", ftl_files=["cms/roadmap"]),
}
ROADMAP_TAG_LABELS = {
    "android": ftl_lazy("roadmap-tag-android", ftl_files=["cms/roadmap"]),
    "ios": ftl_lazy("roadmap-tag-ios", ftl_files=["cms/roadmap"]),
    "desktop": ftl_lazy("roadmap-tag-desktop", ftl_files=["cms/roadmap"]),
}
ROADMAP_TAG_ICONS = {
    "android": "android",
    "ios": "apple",
    "desktop": "device-desktop",
}


class RoadmapItemValue(blocks.StructValue):
    def get_status_label(self) -> str:
        return ROADMAP_STATUS_LABELS.get(self.get("status"), "")

    def get_tags(self):
        tags = self.get("tags", [])
        return [{"value": tag, "label": ROADMAP_TAG_LABELS.get(tag, ""), "icon": ROADMAP_TAG_ICONS.get(tag, "")} for tag in tags]


class RoadmapItemBlock(blocks.StructBlock):
    title = blocks.CharBlock(label="Title")
    icon = IconChoiceBlock(required=False, inline_form=True, label="Icon")
    description = RichTextBlock(features=HEADING_TEXT_FEATURES)
    status = blocks.ChoiceBlock(
        choices=list(ROADMAP_STATUS_LABELS.items()),
        required=False,
    )
    tags = blocks.MultipleChoiceBlock(
        choices=list(ROADMAP_TAG_LABELS.items()),
        required=False,
        widget=CheckboxSelectMultiple(),
    )
    learn_more_link = SpringfieldLinkBlock(required=False, label="Learn More Link")
    learn_more_analytics_id = UUIDBlock(
        label="Learn More Analytics ID",
        help_text="Unique identifier for analytics tracking. Leave blank to auto-generate.",
        required=False,
    )
    # Because of time constraints, only the labels are being changed,
    # so we don't need a data migration here.
    # TODO: This should later be refactored into a button list,
    # to make it more flexible like the figma designs.
    secondary_button_link = SpringfieldLinkBlock(required=False, label="Primary Button Link")
    secondary_button_icon = IconChoiceBlock(required=False, label="Primary Button Icon")
    secondary_button_icon_position = IconPositionBlock(label="Primary Button Icon Position")
    secondary_button_label = blocks.CharBlock(required=False, label="Primary Button Label")
    secondary_button_analytics_id = UUIDBlock(
        label="Primary Button Analytics ID",
        help_text="Unique identifier for analytics tracking. Leave blank to auto-generate.",
        required=False,
    )

    class Meta:
        icon = "list-ul"
        label = "Roadmap Item"
        label_format = "{title}"
        value_class = RoadmapItemValue
        form_layout = blocks.BlockGroup(
            children=[
                blocks.BlockGroup(
                    children=[
                        "icon",
                        "title",
                        "status",
                    ],
                    heading="Heading",
                    label_format="{title}",
                ),
                blocks.BlockGroup(
                    children=[
                        "description",
                        "tags",
                    ],
                    heading="Content",
                ),
                blocks.BlockGroup(
                    children=[
                        "secondary_button_link",
                        "secondary_button_icon",
                        "secondary_button_icon_position",
                        "secondary_button_label",
                        "secondary_button_analytics_id",
                        "learn_more_link",
                        "learn_more_analytics_id",
                    ],
                    heading="Buttons",
                ),
            ],
        )


class RoadmapListSectionValue(SpringfieldStructValue):
    def get_tag_settings(self):
        return [{"value": tag, "label": ROADMAP_TAG_LABELS.get(tag, ""), "icon": ROADMAP_TAG_ICONS.get(tag, "")} for tag in ROADMAP_TAG_LABELS.keys()]


class RoadmapListSectionBlock(SpringfieldStructBlock):
    headline = blocks.CharBlock(label="Headline")
    subheadline = blocks.CharBlock(required=False, label="Subheadline")
    list_items = blocks.ListBlock(RoadmapItemBlock())

    class Meta:
        template = "cms/blocks/roadmap-list-section.html"
        label = "Roadmap List Section"
        label_format = "{headline}"
        value_class = RoadmapListSectionValue


# Thanks Page


class DownloadSupportBlock(blocks.StaticBlock):
    class Meta:
        template = "cms/blocks/download-support.html"
        label = "Download Support Message"


class EnterpriseDownloadBlock(SpringfieldStructBlock):
    """Enterprise download section."""

    section_heading = RichTextBlock(
        features=HEADING_TEXT_FEATURES,
        required=True,
        default="<p>Enterprise downloads</p>",
        help_text="Heading for the whole section, above the download menus.",
    )
    heading = RichTextBlock(
        features=HEADING_TEXT_FEATURES,
        required=False,
        help_text="Heading for the content below the download menus.",
    )

    rich_text = RichTextBlock(
        features=EXPANDED_TEXT_FEATURES,
        required=False,
        help_text="Content below the heading. Leave this and the heading blank to hide the section.",
    )
    center_content = blocks.BooleanBlock(
        required=False,
        default=False,
        label="Center content",
        help_text="Center the heading and the content below it.",
    )

    class Meta:
        template = "cms/blocks/enterprise-download.html"
        label = "Enterprise Download"
        form_layout = blocks.BlockGroup(
            children=["section_heading", "heading", "rich_text"],
            settings=["center_content"],
        )


# Contact Page Form Field Blocks


class BaseFieldValue(blocks.StructValue):
    widget_css_class = "fl-field"

    def get_field(self):
        """Override in subclasses to return the appropriate Django form field class."""
        return forms.CharField

    def get_error_messages(self):
        """Localized validation messages. Subclasses extend for field-specific keys."""
        return {"required": ftl_lazy("contact-form-error-required", ftl_files=["cms/contact"])}

    def get_form_field(self, locale=None):
        Field = self.get_field()
        kwargs = {
            "label": self.get("label"),
            "required": self.get("required", False),
            "error_messages": self.get_error_messages(),
        }
        if initial := self.get_initial_value():
            kwargs["initial"] = initial
        if widget := self.get_widget():
            kwargs["widget"] = widget
        if choices := self.get_choices(locale):
            kwargs["choices"] = choices
        form_field = Field(**kwargs)
        if self.widget_css_class and not form_field.widget.is_hidden:
            form_field.widget.attrs.setdefault("class", self.widget_css_class)
        return form_field

    def get_widget(self):
        """Override in subclasses if a specific widget is needed."""
        return None

    def get_initial_value(self):
        """Override in subclasses if the field type has a specific initial value."""
        return None

    def get_choices(self, locale=None):
        """Override in subclasses if the field type has specific choices (e.g., for select fields).

        `locale` is the language code of the page being rendered, for choices with localized labels.
        """
        return None


class BaseField(blocks.StructBlock):
    label = blocks.CharBlock(label="Field Label")
    internal_identifier = UntranslatableCharBlock(
        label="Internal Identifier",
        help_text="Internal name for the field (e.g., 'name', 'email', 'phone_number')",
    )
    required = blocks.BooleanBlock(
        required=False,
        default=False,
        label="Required field",
    )

    def clean(self, value):
        value = super().clean(value)
        internal_identifier = value.get("internal_identifier", "")
        if internal_identifier == "office_fax":
            raise ValidationError("The internal identifier 'office_fax' is reserved and cannot be used.")
        return value


class TextFieldBlock(BaseField):
    class Meta:
        template = "cms/blocks/form_fields/field.html"
        label = "Text Field"
        label_format = "Text - {label}"
        value_class = BaseFieldValue


class TextAreaFieldValue(BaseFieldValue):
    def get_widget(self):
        # A False attribute is omitted from the rendered HTML: the textarea is sized by CSS,
        # so Django's default cols is dropped.
        attrs = {"cols": False, "rows": self.get("rows", 4)}
        if max_length := self.get("max_length"):
            attrs["maxlength"] = max_length
        return forms.Textarea(attrs=attrs)


class TextAreaFieldBlock(BaseField):
    rows = blocks.IntegerBlock(
        required=False,
        default=4,
        label="Rows",
        help_text="Number of visible text lines.",
    )
    max_length = blocks.IntegerBlock(
        required=False,
        label="Max Length",
        help_text="Maximum number of characters allowed. Leave blank for no limit.",
    )

    class Meta:
        template = "cms/blocks/form_fields/field.html"
        label = "Text Area Field"
        label_format = "Text Area - {label}"
        value_class = TextAreaFieldValue


class EmailFieldValue(BaseFieldValue):
    def get_field(self):
        return forms.EmailField

    def get_error_messages(self):
        messages = super().get_error_messages()
        messages["invalid"] = ftl_lazy("contact-form-error-email", ftl_files=["cms/contact"])
        return messages


class EmailFieldBlock(BaseField):
    class Meta:
        template = "cms/blocks/form_fields/field.html"
        label = "Email Field"
        label_format = "Email - {label}"
        value_class = EmailFieldValue


class PhoneFieldValue(BaseFieldValue):
    def get_widget(self):
        return TelInput()


class PhoneFieldBlock(BaseField):
    class Meta:
        template = "cms/blocks/form_fields/field.html"
        label = "Phone Field"
        label_format = "Phone - {label}"
        value_class = PhoneFieldValue


class SelectOptionBlock(blocks.StructBlock):
    value = UntranslatableCharBlock(label="Option Value")
    label = blocks.CharBlock(label="Option Label")

    class Meta:
        label = "Select Option"
        label_format = "{label}"


class SelectFieldValue(BaseFieldValue):
    def get_field(self):
        return forms.ChoiceField

    def get_blank_choice(self):
        """Placeholder option shown until the user picks a value."""
        return ("", ftl_lazy("contact-form-select-option", ftl_files=["cms/contact"]))

    def get_choices(self, locale=None):
        options = self.get("options", [])
        return [self.get_blank_choice(), *((option["value"], option["label"]) for option in options)]

    def get_error_messages(self):
        messages = super().get_error_messages()
        messages["invalid_choice"] = ftl_lazy("contact-form-error-choice", ftl_files=["cms/contact"])
        return messages


class SelectFieldBlock(BaseField):
    options = blocks.ListBlock(
        SelectOptionBlock(),
        min_num=1,
        label="Options",
    )

    class Meta:
        template = "cms/blocks/form_fields/field.html"
        label = "Select Field"
        label_format = "Select - {label}"
        value_class = SelectFieldValue


class CheckboxOptionBlock(blocks.StructBlock):
    value = UntranslatableCharBlock(label="Option Value")
    label = blocks.RichTextBlock(label="Option Label", features=HEADING_TEXT_FEATURES)

    class Meta:
        label = "Checkbox Option"
        label_format = "{label}"


class CheckboxGroupFieldValue(BaseFieldValue):
    widget_css_class = "fl-checkbox"

    def get_field(self):
        return forms.MultipleChoiceField

    def get_choices(self, locale=None):
        options = self.get("options", [])
        return [(option["value"], option["label"]) for option in options]

    def get_widget(self):
        return forms.CheckboxSelectMultiple()

    def get_error_messages(self):
        messages = super().get_error_messages()
        messages["invalid_choice"] = ftl_lazy("contact-form-error-choice", ftl_files=["cms/contact"])
        return messages


class CheckboxGroupFieldBlock(BaseField):
    options = blocks.ListBlock(
        CheckboxOptionBlock(),
        min_num=1,
        label="Options",
    )

    class Meta:
        template = "cms/blocks/form_fields/checkbox_group_field.html"
        label = "Checkbox Group Field"
        label_format = "Checkbox Group - {label}"
        value_class = CheckboxGroupFieldValue


class CheckboxFieldValue(BaseFieldValue):
    widget_css_class = "fl-checkbox"

    def get_field(self):
        return forms.BooleanField


class CheckboxFieldBlock(BaseField):
    label = blocks.RichTextBlock(label="Field Label", features=HEADING_TEXT_FEATURES)

    class Meta:
        template = "cms/blocks/form_fields/checkbox_field.html"
        label = "Checkbox Field"
        label_format = "Checkbox - {label}"
        value_class = CheckboxFieldValue


class HiddenFieldValue(BaseFieldValue):
    def get_initial_value(self):
        return self.get("default_value", "")

    def get_widget(self):
        return forms.HiddenInput()


class HiddenFieldBlock(BaseField):
    default_value = UntranslatableCharBlock(
        label="Default value",
        help_text="Value submitted with the form for this hidden field.",
    )
    query_param_override = UntranslatableCharBlock(
        required=False,
        label="Query param override for default value",
        help_text="If this query param is sent on the request, its value will be used instead of the default value. "
        'Ex: ?my_param=custom_value will render <input value="custom_value" name="{internal_identifier}" type="hidden"/>',
    )

    class Meta:
        template = "cms/blocks/form_fields/hidden_field.html"
        label = "Hidden Field"
        label_format = "Hidden - {label}"
        value_class = HiddenFieldValue


class CountrySelectFieldValue(SelectFieldValue):
    def get_choices(self, locale=None):
        """Country codes paired with names localized for the page being rendered."""
        countries = sorted(
            ((code.upper(), name) for code, name in product_details.get_regions(locale or settings.LANGUAGE_CODE).items()),
            key=lambda item: item[1],
        )
        return [self.get_blank_choice(), *countries]


class CountrySelectFieldBlock(BaseField):
    class Meta:
        template = "cms/blocks/form_fields/field.html"
        label = "Country Select Field"
        label_format = "Country Select - {label}"
        value_class = CountrySelectFieldValue


class QueryParamBlock(blocks.StructBlock):
    key = UntranslatableCharBlock(label="Key")
    value = UntranslatableCharBlock(label="Value")

    class Meta:
        label_format = "{key}={value}"


class FieldsetAndLegendBlock(blocks.StructBlock):
    """A block for a fieldgroup around the form fields that follow it."""

    legend = blocks.CharBlock(
        label="Legend",
        help_text=(
            "Short name for the group, e.g. 'What you're interested in'. A screen reader announces it before the label of every field in the group."
        ),
    )
    help_text = RichTextBlock(
        features=EXPANDED_TEXT_FEATURES,
        required=False,
        label="Help text",
        help_text="Optional text under the legend, describing the group as a whole.",
    )

    class Meta:
        icon = "list-ul"
        label = "Fieldset and Legend"
        label_format = "Fieldset - {legend}"


class ContactFormBlock(blocks.StructBlock):
    """Loads a chosen contact page's form into another page.

    The form is fetched from the contact page with htmx after the host page loads, so
    the host page carries no per-visitor CSRF token and stays cacheable. The contact
    page owns rendering and submission handling.
    """

    contact_page = blocks.PageChooserBlock(target_model="cms.ContactPage")
    two_column = blocks.BooleanBlock(
        required=False,
        default=False,
        label="Two Column Layout",
        help_text="Render the form fields in two columns on large screens.",
    )
    query_params = blocks.ListBlock(
        QueryParamBlock(),
        default=[],
        label="Query Params",
        help_text="Sent with the form to set hidden fields' query param overrides. "
        "The same params on the page's URL take precedence over anything set here.",
    )

    class Meta:
        icon = "mail"
        template = "cms/blocks/contact-form.html"
        label = "Contact Form"
        label_format = "Contact Form - {contact_page}"
        form_layout = blocks.BlockGroup(
            children=["contact_page"],
            settings=["two_column", "query_params"],
        )

    def contact_page_is_invalid(self, contact_page):
        if not contact_page.live:
            return "The selected contact page is not published."
        elif contact_page.get_view_restrictions():
            return "The selected contact page is private, so its form cannot be shown on another page."
        elif not contact_page.url:
            return "The selected contact page has no public URL."
        return None

    def get_shown_contact_page(self, value):
        """The chosen contact page in the active locale, or None when its form may not be shown."""
        contact_page = value.get("contact_page")
        if contact_page:
            contact_page = contact_page.localized
            if not self.contact_page_is_invalid(contact_page):
                return contact_page
        return None

    def clean(self, value):
        cleaned = super().clean(value)
        contact_page = cleaned["contact_page"]
        error = self.contact_page_is_invalid(contact_page)
        if error:
            raise StructBlockValidationError(block_errors={"contact_page": ValidationError(error)})
        return cleaned

    def get_context(self, value, parent_context=None):
        context = super().get_context(value, parent_context=parent_context)
        # Set on every render so a `form_url` from the parent context never leaks in.
        context["form_url"] = None
        request = context.get("request")
        contact_page = self.get_shown_contact_page(value)
        if not (request and contact_page):
            return context

        request.needs_htmx = True
        # Query params feed hidden fields' query_param_override on the contact page.
        params = QueryDict(mutable=True)
        for query_param in value.get("query_params", []):
            params[query_param["key"]] = query_param["value"]
        for key in request.GET:
            params.setlist(key, request.GET.getlist(key))
        params["form_instance"] = contact_page.next_form_number(request)
        if value.get("two_column"):
            params["two_column"] = "1"
        else:
            params.pop("two_column", None)
        context["form_url"] = f"{contact_page.url}?{params.urlencode()}"
        return context


class FormContentBlock(SpringfieldStructBlock):
    """A contact page's form beside a heading and content. On mobile the form always follows the content."""

    form_before = blocks.BooleanBlock(
        required=False,
        default=False,
        label="Form Before",
        help_text="Place the form before the text content on desktop. On mobile the form always comes after the content.",
    )
    show_to = ConditionalDisplayBlock(
        label="Show To",
        help_text="Control which users can see this content block",
    )
    form = ContactFormBlock()
    heading = HeadingBlock(required=False)
    content = blocks.StreamBlock(
        [
            ("tags", TagsBlock(min_num=0, max_num=3, default=[])),
            ("rich_text", RichTextBlock(features=EXPANDED_TEXT_FEATURES, template="cms/blocks/rich_text_block_body.html")),
            (
                "buttons",
                MixedButtonsBlock(
                    button_types=get_button_types(allow_uitour=True),
                    min_num=0,
                    max_num=2,
                    required=False,
                ),
            ),
            ("sharing_links", SharingLinksBlock()),
        ]
    )

    class Meta:
        icon = "form"
        label = "Form + Content"
        label_format = "{heading}"
        template = "cms/blocks/form-content.html"
        form_layout = blocks.BlockGroup(
            children=["form", "heading", "content"],
            settings=["form_before", "show_to"],
        )

    def get_context(self, value, parent_context=None):
        context = super().get_context(value, parent_context=parent_context)
        # The block is built around its form, so it is hidden entirely when the form can't be shown.
        context["form_is_shown"] = self.child_blocks["form"].get_shown_contact_page(value["form"]) is not None
        return context


# Navigation


class NavLinkValue(blocks.StructValue):
    def is_external(self):
        link = self["link"]
        if link.get("link_to") == "custom_url":
            return (link.get("custom_url") or "").startswith(("http://", "https://"))
        return False


class NavLinkBlock(LabelSourceMixin, blocks.StructBlock):
    link = SpringfieldLinkBlock()
    icon = IconChoiceBlock(required=False, label="Icon")
    icon_position = IconPositionBlock(default="before", required=False)
    has_button_style = blocks.BooleanBlock(
        required=False,
        default=False,
        label="Has button style",
        help_text="Render this link as a button instead of a plain nav link.",
    )
    analytics_id = UUIDBlock(
        required=False,
        label="Analytics ID",
        help_text="Unique identifier for analytics tracking. Leave blank to auto-generate.",
    )

    class Meta:
        value_class = NavLinkValue
        template = "cms/blocks/nav-link.html"
        icon = "link"
        label = "Nav Link"
        label_format = "Nav Link - {custom_label} {pretranslated_label}"
        form_layout = blocks.BlockGroup(
            children=["pretranslated_label", "custom_label", "link"],
            settings=["icon", "icon_position", "has_button_style", "analytics_id"],
        )


class NavSeparatorBlock(blocks.StaticBlock):
    """A horizontal rule separating groups of links within a column."""

    class Meta:
        template = "cms/blocks/nav-separator.html"
        label = "Horizontal Rule"
        icon = "minus"
        admin_text = "Horizontal rule — separates groups of links."


class NavWhatsNewLinkBlock(LabelSourceMixin, blocks.StructBlock):
    """A link to the What's New Index page when available for the active locale"""

    icon = IconChoiceBlock(required=False, label="Icon")
    icon_position = IconPositionBlock(default="before", required=False)
    has_button_style = blocks.BooleanBlock(
        required=False,
        default=False,
        label="Has button style",
        help_text="Render this link as a button instead of a plain nav link.",
    )
    analytics_id = UUIDBlock(
        required=False,
        label="Analytics ID",
        help_text="Unique identifier for analytics tracking. Leave blank to auto-generate.",
    )

    class Meta:
        template = "cms/blocks/whats-new-link.html"
        icon = "link"
        label = "What's New Link"
        label_format = "What's New Link - {custom_label} {pretranslated_label}"
        form_layout = blocks.BlockGroup(
            children=["pretranslated_label", "custom_label"],
            settings=["icon", "icon_position", "has_button_style", "analytics_id"],
        )


class NavWhatsNextLinkBlock(LabelSourceMixin, blocks.StructBlock):
    """A link to the What's Next page when available for the active locale"""

    icon = IconChoiceBlock(required=False, label="Icon")
    icon_position = IconPositionBlock(default="before", required=False)
    has_button_style = blocks.BooleanBlock(
        required=False,
        default=False,
        label="Has button style",
        help_text="Render this link as a button instead of a plain nav link.",
    )
    analytics_id = UUIDBlock(
        required=False,
        label="Analytics ID",
        help_text="Unique identifier for analytics tracking. Leave blank to auto-generate.",
    )

    class Meta:
        template = "cms/blocks/whats-next-link.html"
        icon = "link"
        label = "What's Next Link"
        label_format = "What's Next Link - {custom_label} {pretranslated_label}"
        form_layout = blocks.BlockGroup(
            children=["pretranslated_label", "custom_label"],
            settings=["icon", "icon_position", "has_button_style", "analytics_id"],
        )


class NavColumnBlock(blocks.StreamBlock):
    """A single column within a folder: a sequence of links and horizontal rules."""

    link = NavLinkBlock()
    separator = NavSeparatorBlock()
    whats_new_link = NavWhatsNewLinkBlock()
    whats_next_link = NavWhatsNextLinkBlock()

    class Meta:
        template = "cms/blocks/nav-column.html"
        label = "Column"
        icon = "list-ul"


class NavFolderBlock(LabelSourceMixin, blocks.StructBlock):
    sub_items = blocks.ListBlock(NavColumnBlock(), label="Sub-items")

    class Meta:
        template = "cms/blocks/nav-folder.html"
        icon = "folder-open-1"
        label = "Folder"
        label_format = "Folder - {custom_label} {pretranslated_label}"
        form_layout = blocks.BlockGroup(
            children=["pretranslated_label", "custom_label", "sub_items"],
        )


class TopLevelLinkBlock(LabelSourceMixin, blocks.StructBlock):
    link = SpringfieldLinkBlock()
    analytics_id = UUIDBlock(
        required=False,
        label="Analytics ID",
        help_text="Unique identifier for analytics tracking. Leave blank to auto-generate.",
    )

    class Meta:
        value_class = NavLinkValue
        template = "cms/blocks/nav-top-level-link.html"
        icon = "link"
        label = "Top Level Link"
        label_format = "Top Level Link - {custom_label} {pretranslated_label}"
        form_layout = blocks.BlockGroup(
            children=["pretranslated_label", "custom_label", "link"],
            settings=["analytics_id"],
        )


SYNCED_BLOCK_TYPES = ("comparison_table", "cards_list", "section")


def get_freeform_page_blocks(allow_uitour=True, allow_kit_intro=False):
    """Factory function to create block list for FreeFormPage2026 with appropriate button types.

    Args:
        allow_uitour: If True, allows both regular buttons and UI Tour buttons in blocks.
                      If False, only allows regular buttons.

    Returns:
        List of tuples containing block names and instances configured
        with the appropriate button types.
    """
    base_blocks = [
        ("notification", NotificationBlock(group="Notification")),
        ("intro", IntroBlock(allow_uitour=allow_uitour, group="Intro")),
        ("section", SectionBlock(allow_uitour=allow_uitour, group="Main")),
        ("showcase", ShowcaseBlock(allow_tabs=True, group="Media")),
        ("carousel", CarouselBlock(group="Media")),
        ("sliding_carousel", SlidingCarouselBlock(group="Media")),
        ("card_gallery", CardGalleryBlock(group="Media")),
        ("media_content", MediaContentBlock(group="Media", template="cms/blocks/sections/media-content-section.html")),
        (
            "form_content",
            FormContentBlock(group="Main", template="cms/blocks/sections/form-content-section.html"),
        ),
        ("cards_list", CardsListBlock(template="cms/blocks/sections/cards-list-section.html", allow_uitour=allow_uitour, group="Main")),
        ("featured_image_section", FeaturedImageSectionBlock(allow_uitour=allow_uitour, group="Media")),
        ("mobile_store_qr_code", MobileStoreQRCodeBlock(group="Media")),
        ("banner", BannerBlock(allow_uitour=allow_uitour, group="Banners")),
        ("topic_list", TopicListBlock(allow_uitour=allow_uitour, group="Main")),
        ("line_cards", LineCardsBlock(allow_uitour=allow_uitour, template="cms/blocks/sections/line-cards-section.html", group="Main")),
        ("resources", ResourcesBlock(template="cms/blocks/sections/resources-section.html", group="Main")),
        ("button_row", ButtonRowBlock(allow_uitour=allow_uitour, group="Main")),
        ("comparison_table", ComparisonTableBlock(group="Main")),
        ("browser_comparison_table", BrowserComparisonTableBlock(group="Main")),
        ("enterprise_download", EnterpriseDownloadBlock(group="Main")),
        ("contact_form", ContactFormBlock(template="cms/blocks/sections/contact-form-section.html", group="Main")),
        ("kit_banner", KitBannerBlock(allow_uitour=allow_uitour, group="Banners")),
        (
            "banner_snippet",
            LocalizedLiveSnippetChooserBlock(
                target_model="cms.BannerSnippet",
                template="cms/snippets/banner-snippet.html",
                label="Banner Snippet",
                group="Banners",
            ),
        ),
        ("image_caption", ImageCaptionBlock(group="Media")),
        (
            "rich_text",
            PageRichTextBlock(features=settings.WAGTAIL_RICHTEXT_FEATURES_FULL, group="Main", template="cms/blocks/sections/rich-text-section.html"),
        ),
    ]
    if allow_kit_intro:
        return base_blocks + [
            ("kit_intro", KitIntroBlock(allow_uitour=allow_uitour, group="Intro")),
        ]
    return base_blocks


class SyncableStreamBlock(blocks.StreamBlock):
    """A StreamBlock whose editor offers a synced block in place of a newly inserted syncable block."""


class SyncableStreamBlockAdapter(StreamBlockAdapter):
    js_constructor = "springfield.cms.SyncableStreamBlock"

    def js_args(self, block: SyncableStreamBlock) -> list:
        args = super().js_args(block)
        # Meta is the last argument; replacing it by position survives arguments added before it.
        return [*args[:-1], {**args[-1], "syncableTypes": list(SYNCED_BLOCK_TYPES)}]

    @cached_property
    def media(self) -> forms.Media:
        return super().media + forms.Media(js=[static("js/wagtailadmin-syncable-stream-block.js")])


register(SyncableStreamBlockAdapter(), SyncableStreamBlock)
