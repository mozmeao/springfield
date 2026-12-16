# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import copy
from collections import defaultdict
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.http import HttpRequest
from django.utils import translation
from django.utils.cache import add_never_cache_headers
from django.utils.decorators import method_decorator
from django.utils.functional import cached_property
from django.views.decorators.cache import never_cache

from wagtail.admin.panels import FieldPanel
from wagtail.models import Locale, Page as WagtailBasePage, Site
from wagtail.search import index
from wagtail_localize.fields import SynchronizedField

from lib import l10n_utils
from springfield.base.context_processors import canonical_path, i18n
from springfield.base.i18n import normalize_language
from springfield.base.templatetags.helpers import static
from springfield.cms.fields import StreamField
from springfield.cms.forms import SpringfieldCopyForm
from springfield.cms.structured_data import ORGANIZATION_ID, WEBSITE_ID, WEBSITE_NODE
from springfield.cms.utils import current_request, get_cms_page_content_locales, get_locales_with_aliases
from springfield.firefox.templatetags.misc import absolute_url


class TypeScale(models.TextChoices):
    REGULAR = "regular", "Regular"
    COMPACT = "compact", "Compact"


class QROpenBehavior(models.TextChoices):
    """Starting state for the floating QR code snippet.

    Shared between the snippet model and the per-page override mixin, so it
    lives here in the dependency-free base module rather than in either.
    """

    OPEN = "open", "Open on page load"
    CLOSED = "closed", "Closed"
    DELAYED = "delayed", "Closed, then opens automatically"


class MarketingAttributionMode(models.TextChoices):
    """When a page renders as an externally promoted landing page."""

    DISABLED = "", "Disabled"
    ALWAYS = "enabled", "Enabled (always promoted)"
    URL_PARAM = "param", "Enabled only with ?promoted=1"


def _sample_rates_in_raw_block_data(data):
    """Recursively yield every sample rate set inside a block's raw StreamField data.
    Walks the raw (unparsed) JSON-ish data rather than resolved block values to avoid
    Wagtail rebuilding the data.
    """

    if isinstance(data, dict):
        sample_rate = data.get("sample_rate")
        if sample_rate:
            yield Decimal(str(sample_rate))
        for child_value in data.values():
            yield from _sample_rates_in_raw_block_data(child_value)
    elif isinstance(data, list):
        for item in data:
            yield from _sample_rates_in_raw_block_data(item)


class ImageAltTextMixin:
    """Validation for models with images that have a sibling alt text field.

    Each item in `image_alt_fields` is an image field with a corresponding
    alt text field with the `_alt` suffix. Call `clean_image_alt_text()`
    from `clean()` and raise its errors.
    """

    image_alt_fields = ()

    def clean_image_alt_text(self):
        """Errors for each image field left without alt text, keyed by alt field name.

        A decorative image may be left without alt text.
        """
        errors = {}
        for image_field_name in self.image_alt_fields:
            image = getattr(self, image_field_name, None)
            alt_field_name = f"{image_field_name}_alt"
            if image and not image.is_decorative and not (getattr(self, alt_field_name, "") or "").strip():
                errors[alt_field_name] = translation.gettext(
                    "Describe what this image shows, so it can be read out to someone who cannot see it. "
                    "Tick 'Image is decorative' on the image itself if it shows nothing worth describing."
                )
        return errors


class PromotedPageMixin(models.Model):
    """Mixin for pages that can receive externally promoted traffic (e.g. Google Ads, Meta)."""

    marketing_attribution_mode = models.CharField(
        max_length=16,
        choices=MarketingAttributionMode,
        blank=True,
        default=MarketingAttributionMode.DISABLED,
        verbose_name="Marketing attribution",
        help_text=(
            "Treat this page as an externally promoted landing page: adds the 'Share how you "
            "discovered Firefox' opt-out checkbox, consent banner support for EU visitors, and "
            "stub attribution for CPA tracking. Pick 'only with ?promoted=1' for a page that "
            "serves both organic and paid traffic; paid links must then add ?promoted=1. Must "
            "not be used together with the 'Set as default browser' checkbox on download buttons."
        ),
    )
    # Deprecated: superseded by `marketing_attribution_mode`, which is backfilled and the only
    # field read. Kept so the column can be dropped in a separate, deploy-safe follow-up migration.
    enable_marketing_attribution = models.BooleanField(default=False)

    promoted_panels = [
        FieldPanel("marketing_attribution_mode"),
    ]

    class Meta:
        abstract = True

    @cached_property
    def is_site_homepage(self):
        """Whether this is a site's root page, or a translation or alias of one. Copies of the
        homepage, such as landing pages, are not."""
        return Site.objects.filter(root_page__translation_key=self.translation_key).exists()

    @property
    def marketing_attribution_active(self):
        """Whether the current request renders the page with marketing attribution. Templates
        read this rather than the field: a site's homepage is never always promoted, since that
        would hide it from search engines."""
        if self.marketing_attribution_mode == MarketingAttributionMode.URL_PARAM:
            request = current_request.get()
            return request is not None and request.GET.get("promoted") == "1"
        # Checked when rendering as well as in clean(), which only runs on an editor's save:
        # a script, a data migration or a promoted page swapped in as the site root can
        # still carry the setting onto the real homepage.
        return self.marketing_attribution_mode == MarketingAttributionMode.ALWAYS and not self.is_site_homepage

    @property
    def noindex(self):
        # Pages that are promoted only with ?promoted=1 stay indexable so their organic version can rank.
        return self.marketing_attribution_mode == MarketingAttributionMode.ALWAYS and self.marketing_attribution_active

    def clean(self):
        super().clean()
        if self.marketing_attribution_mode == MarketingAttributionMode.ALWAYS and self.is_site_homepage:
            raise ValidationError(
                {
                    "marketing_attribution_mode": (
                        "The site's homepage can't be always promoted, as that would hide it from search engines. "
                        "Use 'Enabled only with ?promoted=1' or a copy of the homepage."
                    )
                }
            )


@method_decorator(never_cache, name="serve_password_required_response")
class AbstractSpringfieldCMSPage(WagtailBasePage):
    """Base page class for all Wagtail pages within Springfield

    Things we do to in particular are:

    * Use our l10n_utils.render() method so that templates can use Fluent string

    * Ensure private pages are not cached:
        By default, Wagtail is unopinionated about cache-control headers,
        so we need to be sure that pages with acecss restrictions are _not_
        cached anywhere in a shared resource (e.g. the CDN)
        Taking our lead from the relevant Wagtail issue
        https://github.com/wagtail/wagtail/issues/5072#issuecomment-949397013, we:
        1) Override the default `serve()` method with cache-control settings
        for pages with view restrictions.
        2) Apply `never_cache` headers to the `wagtail.Page` class's
        `serve_password_required_response` method, via the @method_decorator above
    """

    ftl_files = None

    # Names of analytics-ID fields held directly on the model. Copying a page regenerates
    # these; see regenerate_analytics_ids_on_copy.
    analytics_id_fields: tuple[str, ...] = ()

    # Page types for dense or utility content set this to TypeScale.COMPACT.
    default_type_scale = TypeScale.REGULAR

    # The schema.org type of the WebPage node in the page's JSON-LD graph.
    json_ld_webpage_type = "WebPage"

    internal_title = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text=("Editor-only label for organizing pages in the CMS. Not shown to the public; the public title is used when blank."),
    )

    og_image = models.ForeignKey(
        "cms.SpringfieldImage",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        help_text="Image displayed when this page is shared on social media. Recommended size: 1200×630 pixels (PNG).",
    )

    custom_navigation = models.ForeignKey(
        "cms.NavigationSnippet",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text=(
            "Override the page header navigation with this menu. If unset, the page "
            "inherits its nearest ancestor's custom navigation, then the site default "
            "navigation, then the built-in navigation."
        ),
    )

    content_panels = [
        *WagtailBasePage.content_panels,
        FieldPanel("internal_title"),
    ]

    promote_panels = WagtailBasePage.promote_panels + [
        FieldPanel("og_image"),
    ]

    settings_panels = WagtailBasePage.settings_panels + [
        FieldPanel("custom_navigation"),
    ]

    search_fields = WagtailBasePage.search_fields + [
        index.AutocompleteField("internal_title"),
    ]

    override_translatable_fields = [
        SynchronizedField("slug"),
        SynchronizedField("custom_navigation"),
        SynchronizedField("internal_title"),
    ]

    # Add the "Keep analytics IDs" opt-out checkbox to the admin copy form.
    copy_form_class = SpringfieldCopyForm

    class Meta:
        abstract = True

    def get_type_scale(self):
        return self.default_type_scale

    @property
    def type_scale_class(self):
        """Body class for the page's heading type scale; Regular needs none."""
        return "fl-scale-compact" if self.get_type_scale() == TypeScale.COMPACT else ""

    @classmethod
    def can_create_at(cls, parent):
        """Only allow users to add new child pages that are permitted by configuration."""
        page_model_signature = f"{cls._meta.app_label}.{cls._meta.object_name}"
        if settings.CMS_ALLOWED_PAGE_MODELS == ["__all__"] or page_model_signature in settings.CMS_ALLOWED_PAGE_MODELS:
            return super().can_create_at(parent)
        return False

    def get_admin_display_title(self):
        # Show the editor-only `internal_title` throughout the admin (page explorer,
        # choosers, move/copy/delete confirmations). Falls back to Wagtail's default
        # (draft_title or title) when no internal title has been set, so unlabeled
        # pages always reflect their current public title.
        return self.internal_title or super().get_admin_display_title()

    def _is_cms_domain_request(self, request):
        """Whether this page's URLs should point at the CMS domain: a private page, viewed
        on a deployment with the admin through the CMS domain."""
        return (
            settings.WAGTAIL_ENABLE_ADMIN
            and settings.CMS_HOSTNAME
            and request is not None
            and request.get_host() == settings.CMS_HOSTNAME
            and self.get_view_restrictions().exists()
        )

    def _switch_to_cms_domain_if_private(self, url_parts, request):
        """Swap the site root URL in a get_url_parts() tuple for the CMS domain when this page is private."""
        request = request or current_request.get()
        if url_parts is None or url_parts[1] is None or not self._is_cms_domain_request(request):
            return url_parts
        site_id, root_url, page_path = url_parts
        return (site_id, f"{request.scheme}://{settings.CMS_HOSTNAME}", page_path)

    def get_url_parts(self, request=None):
        return self._switch_to_cms_domain_if_private(super().get_url_parts(request), request)

    def get_url(self, request=None, current_site=None):
        """Always return a full URL for private pages linked from the CMS domain.

        When an admin user is viewing a private page through the CMS domain,
        they should remain on the same domain since the CMS admin is necessary for
        the private page authentication.
        """
        if self._is_cms_domain_request(request or current_request.get()):
            return self.get_full_url(request)
        return super().get_url(request, current_site)

    url = property(get_url)

    def get_content_locales(self) -> list[str]:
        """Locales this page has real content in. hreflang lists these; the language picker
        also offers their alias locales."""
        return get_cms_page_content_locales(self)

    def _patch_request_for_springfield(self, request, content_locales: list[str] | None = None):
        """Add hints that help us integrate CMS pages with core Springfield logic.

        `content_locales` replaces get_content_locales() for a response that offers other
        languages than the page's, such as a blog listing route."""

        # Quick annotation to help us track the origin of the page
        request.is_cms_page = True

        if content_locales is None:
            content_locales = self.get_content_locales()
        request._content_locales_via_cms = content_locales
        request._locales_available_via_cms = get_locales_with_aliases(content_locales)
        return request

    def _render_with_fluent_string_support(self, request, *args, **kwargs):
        # Normally, Wagtail's serve() returns a TemplateResponse, so we
        # can swap that for our Fluent-compatible rendering method
        template = self.get_template(request, *args, **kwargs)
        if request.is_preview:
            context = self.get_preview_context(request, *args, **kwargs)
        else:
            context = self.get_context(request, *args, **kwargs)
        # If we need any special Fluent files to accompany CMS content, spec them as the ftl_files attribute (a List)
        # on the page class. If None is specced, we default to what's in settings.FLUENT_DEFAULT_FILES
        return l10n_utils.render(request, template, context, ftl_files=self.ftl_files)

    def _get_dummy_headers(self, original_request=None):
        """Override Wagtail's fake request for previews to include the query string"""
        dummy_values = super()._get_dummy_headers(original_request)
        if original_request and original_request.META.get("QUERY_STRING"):
            dummy_values["QUERY_STRING"] = original_request.META["QUERY_STRING"]
        return dummy_values

    def serve(self, request, *args, **kwargs):
        # Need to replicate behaviour in https://github.com/wagtail/wagtail/blob/stable/5.2.x/wagtail/models/__init__.py#L1928
        request.is_preview = False

        request = self._patch_request_for_springfield(request)

        response = self._render_with_fluent_string_support(request, *args, **kwargs)

        # Django flags the request whenever a CSRF token is rendered; a shared cache
        # would hand that per-visitor token to every subsequent visitor.
        if len(self.get_view_restrictions()) or request.META.get("CSRF_COOKIE_NEEDS_UPDATE"):
            add_never_cache_headers(response)
        return response

    def serve_password_required_response(self, request, form, action_url):
        """
        Serve Wagtail's password-required response (for pages locked via the CMS's
        "Restrict access" privacy option) through l10n_utils.render(), same as
        serve()/serve_preview(), so its template can use Fluent strings and other
        context CMS templates expect (e.g. base-flare.html).
        """
        request = self._patch_request_for_springfield(request)

        if not hasattr(request, "is_preview"):
            request.is_preview = False
        if not hasattr(request, "preview_mode"):
            request.preview_mode = None

        template = self.password_required_template or getattr(
            settings,
            "WAGTAIL_PASSWORD_REQUIRED_TEMPLATE",
            "wagtailcore/password_required.html",
        )
        context = self.get_context(request)
        context["form"] = form
        context["action_url"] = action_url
        return l10n_utils.render(request, template, context, ftl_files=self.ftl_files)

    def get_preview_context(self, request, mode_name):
        context = super().get_preview_context(request, mode_name)
        hide_preview = request.GET.get("hide_preview", False)
        context["is_preview"] = not hide_preview
        return context

    def serve_preview(self, request, *args, **kwargs):
        request = self._patch_request_for_springfield(request)
        request.is_preview = True
        return self._render_with_fluent_string_support(request, *args, **kwargs)

    @property
    def localized(self):
        """
        Extends Wagtail's localized to handle alias locales in FALLBACK_LOCALES.

        When the active locale is an alias (e.g. pt-PT → pt-BR) and the page has
        no translation in that alias locale, returns the fallback locale's translation
        instead of the source-locale original.
        """
        localized = super().localized

        lang_code = normalize_language(translation.get_language())

        if localized.locale.language_code == lang_code:
            return localized

        fallback_locales = getattr(settings, "FALLBACK_LOCALES", {})
        if lang_code in fallback_locales:
            fallback_code = fallback_locales[lang_code]
            try:
                fallback_locale = Locale.objects.get(language_code=fallback_code)
                if localized.locale_id != fallback_locale.id:
                    fallback_page = self.get_translation_or_none(fallback_locale)
                    if fallback_page:
                        return fallback_page
            except Locale.DoesNotExist:
                pass

        return localized

    def get_active_locale_url(self, request=None):
        """
        Replace the URLs locale with the active locale if the page is a fallback
        so that the user doesn't navigate away from it's preferred language.

        If the active locale is an alias (e.g. pt-PT → pt-BR) and the page is in the
        fallback locale (e.g. pt-BR), return a URL with the alias locale (e.g. pt-PT).
        host/pt-BR/page/ → host/pt-PT/page/
        """
        url = super().get_url(request)

        if not url:
            return url

        active_language = normalize_language(translation.get_language())
        fallback_locales = getattr(settings, "FALLBACK_LOCALES", {})

        if active_language in fallback_locales:
            fallback_code = fallback_locales[active_language]
            if self.locale.language_code == fallback_code:
                url = url.replace(f"/{fallback_code}/", f"/{active_language}/", 1)

        return url

    @property
    def og_title(self):
        return self.seo_title or self.title or "Firefox"

    @property
    def og_description(self):
        return self.search_description

    @property
    def noindex(self):
        """By default, don't add the robots meta tag to CMS pages, but allow child classes to override this if needed."""
        return False

    def get_breadcrumb_ancestors(self):
        """Live, publicly-visible ancestors of this page for a BreadcrumbList.

        Restricts the ancestor chain to pages within the current Site's
        routable subtree by matching `url_path` prefixes against the cached
        `Site.get_site_root_paths()`. Pages above the routable subtree — the
        Wagtail system root (depth 1) and per-locale root pages (depth 2 in
        production, see migration 0060_create_alias_locale_records) — have
        `url_path`s outside every SiteRootPath prefix and are excluded.

        Applies `.public()` so ancestors with a `PageViewRestriction`
        (password-required, group-restricted, login-required) never leak
        into public JSON-LD.

        Filters on `url_path` rather than calling `get_site()` / iterating
        `full_url` on each ancestor — both would fire extra queries per
        page render. Don't refactor to `full_url is not None` in Python.
        """
        for site_root_path in Site.get_site_root_paths():
            if self.url_path.startswith(site_root_path.root_path):
                return self.get_ancestors().live().public().filter(url_path__startswith=site_root_path.root_path).order_by("path")
        return WagtailBasePage.objects.none()

    def get_json_ld_data(self, request: HttpRequest) -> dict:
        """The schema.org JSON-LD graph describing this page: the website, the page and its
        breadcrumbs. Page types extend the graph by modifying or appending to the nodes this returns.
        """
        canonical_lang = i18n(request)["CANONICAL_LANG"]
        webpage_url = f"{settings.CANONICAL_URL}/{canonical_lang}{canonical_path(request)['canonical_path']}"
        if self.og_image:
            image_url = self.og_image.get_rendition("width-1200").url
        else:
            image_url = static("img/firefox/flare/og.png")
        webpage = {
            "@type": self.json_ld_webpage_type,
            "@id": f"{webpage_url}#webpage",
            "url": webpage_url,
            "name": self.og_title,
            "inLanguage": canonical_lang,
            "primaryImageOfPage": absolute_url(image_url),
            "isPartOf": {"@id": WEBSITE_ID},
            "publisher": {"@id": ORGANIZATION_ID},
        }
        if self.og_description:
            webpage["description"] = self.og_description
        if modified_at := self.last_published_at or self.first_published_at:
            webpage["dateModified"] = modified_at.isoformat()
        graph = [copy.deepcopy(WEBSITE_NODE), webpage]

        breadcrumb_ancestors = list(self.get_breadcrumb_ancestors())
        if breadcrumb_ancestors:
            breadcrumb_items = [{"@type": "ListItem", "name": ancestor.title, "item": ancestor.full_url} for ancestor in breadcrumb_ancestors]
            breadcrumb_items.append({"@type": "ListItem", "name": self.title})
            breadcrumb_list = {
                "@type": "BreadcrumbList",
                "@id": f"{webpage_url}#breadcrumb",
                "itemListElement": [{**item, "position": position} for position, item in enumerate(breadcrumb_items, start=1)],
            }
            webpage["breadcrumb"] = {"@id": breadcrumb_list["@id"]}
            graph.append(breadcrumb_list)

        return {"@context": "https://schema.org", "@graph": graph}

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        context["custom_navigation"] = self.get_navigation()
        return context

    def get_navigation(self):
        """Resolve this page's custom navigation: its own, else the nearest
        ancestor's, walking up the tree; each candidate must resolve in the
        active locale. Returns None when neither the page nor any ancestor has
        one — the site default navigation is supplied separately by the header
        template via the get_default_navigation() tag.
        """
        candidate_pages = [self, *self.get_ancestors().live().specific().order_by("-depth")]
        for page in candidate_pages:
            # Ancestors above the routable subtree (the Wagtail root and per-locale
            # root pages) are plain wagtailcore Pages without this field.
            if getattr(page, "custom_navigation_id", None):
                navigation = page.custom_navigation.get_localized()
                if navigation:
                    return navigation
        return None

    def iter_sample_rated_blocks(self):
        """Yield (field_name, block_index, block_type, sample_rate) for every top-level
        block on this page whose Conditional Display settings, at any nesting depth,
        set a sample rate. A top-level block yields one entry per distinct rate it
        contains, even when that rate is repeated across several nested Conditional
        Display blocks (e.g. multiple cards in a cards list) — so a page's block-level
        validation error doesn't list the same block more than once.
        """
        for field in self._meta.get_fields():
            if not isinstance(field, StreamField):
                continue
            for block_index, raw_block in enumerate(getattr(self, field.name).raw_data):
                sample_rates = set(_sample_rates_in_raw_block_data(raw_block.get("value")))
                for sample_rate in sample_rates:
                    yield field.name, block_index, raw_block.get("type"), sample_rate

    @cached_property
    def experiment_sample_rate(self):
        """The sample rate shared by this page's Conditional Display blocks, or None if
        none of them set one. clean() rejects a page whose blocks disagree, so by the
        time a page is saved there is never more than one distinct rate to find.
        """
        sample_rates = {sample_rate for *_, sample_rate in self.iter_sample_rated_blocks()}
        return sample_rates.pop() if len(sample_rates) == 1 else None

    def clean(self):
        super().clean()

        field_names_by_rate = defaultdict(set)
        block_labels_by_rate = defaultdict(list)
        for field_name, block_index, block_type, sample_rate in self.iter_sample_rated_blocks():
            field_names_by_rate[sample_rate].add(field_name)
            block_labels_by_rate[sample_rate].append(f"{block_index + 1} ({block_type})")

        if len(block_labels_by_rate) <= 1:
            return

        rate_descriptions = [f"{rate}%: block {', '.join(labels)}" for rate, labels in sorted(block_labels_by_rate.items())]
        message = f"Blocks set different sample rates: {'; '.join(rate_descriptions)}. Every block on a page must use the same sample rate."
        affected_field_names = set().union(*field_names_by_rate.values())
        raise ValidationError(dict.fromkeys(affected_field_names, message))
