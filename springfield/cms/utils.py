# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
import logging
from contextvars import ContextVar

from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Subquery
from django.http import Http404
from django.utils.html import format_html

from wagtail.models import Locale, Page, Site

from springfield.base.i18n import split_path_and_normalize_language
from springfield.settings.base import get_deployment_environment

logger = logging.getLogger(__name__)

# Request attribute a page can set to say "my 404 is deliberate -- do not try to
# locale-fall-back it". Needed because CMSLocaleFallbackMiddleware treats a 404 as "no page
# matched this path", which is false for a page that rejects its own request; the
# fallback lookup would rediscover that page and redirect to it in a loop.
# Set it via mark_locale_fallback_exempt() before raising Http404.
LOCALE_FALLBACK_EXEMPT_ATTR = "cms_locale_fallback_exempt"

# The request being served, for code that builds page URLs without one (e.g. page.url
# in templates and blocks). Set by CurrentRequestMiddleware.
current_request = ContextVar("current_request", default=None)


def mark_locale_fallback_exempt(request):
    """Exempt this request's 404 from CMS locale-fallback redirection."""
    setattr(request, LOCALE_FALLBACK_EXEMPT_ATTR, True)


def get_page_for_request(*, request):
    """For the given HTTPRequest (and its path) find the corresponding Wagtail
    page, if one exists"""

    lang_code, path, _ = split_path_and_normalize_language(request.path)
    try:
        locale = Locale.objects.get(language_code=lang_code)
    except Locale.DoesNotExist:
        locale = None

    try:
        page = Page.find_for_request(request=request, path=path)
        if page and locale and locale != page.locale:
            page = page.get_translation(locale=locale)

    except (ObjectDoesNotExist, Http404):
        page = None

    return page


def route_fallback_page_for_locale(request, locale_code, url_path):
    """
    For an alias locale (e.g. 'es-AR'), route url_path through the fallback locale's
    page tree (e.g. 'es-MX') the way Wagtail routes any request, so a RoutablePage's
    routes (e.g. the blog's feed/ and topics/) are found as well as plain pages.
    url_path is the bare path without locale prefix.
    Returns Wagtail's RouteResult (page, args, kwargs) or None. Its page is the specific
    instance (e.g. a BlogIndexPage, not a bare Page), so its serve() can be called directly.
    """
    fallback_locale_code = getattr(settings, "FALLBACK_LOCALES", {}).get(locale_code)
    if not fallback_locale_code:
        return None

    try:
        fallback_locale = Locale.objects.get(language_code=fallback_locale_code)
    except Locale.DoesNotExist:
        return None

    # Resolve the locale root page via the default site — avoids hard-coding slug conventions.
    site = Site.objects.filter(is_default_site=True).select_related("root_page").first()
    if not site:
        return None
    try:
        locale_root = site.root_page.get_translation(fallback_locale)
    except Page.DoesNotExist:
        logger.exception("No root page translation found for fallback locale %r", fallback_locale_code)
        return None

    path_components = [component for component in url_path.split("/") if component]
    try:
        # Page.route() calls .specific on each child it descends into, but returns `self`
        # for an empty path, so the root must be specific too for a homepage request.
        return locale_root.specific.route(request, path_components)
    except Http404:
        return None


def get_cms_page_content_locales(page: Page) -> list[str]:
    """Locales the page has real content in: its own, then each live, public translation.
    Aliases of the page don't count, because they repeat its content."""
    content_locales = [page.locale.language_code]
    try:
        _actual_translations = (
            page.get_translations()
            .live()
            .public()
            .exclude(
                id__in=Subquery(
                    page.aliases.all().values_list("id", flat=True),
                )
            )
        )
        content_locales += [x.locale.language_code for x in _actual_translations]
    except ValueError:
        # when there's no draft and no potential for aliases, etc, the above lookup will fail
        pass

    return content_locales


def get_locales_with_aliases(content_locales: list[str]) -> list[str]:
    """`content_locales` followed by the alias locales in FALLBACK_LOCALES that fall back to
    one of them, e.g. es-AR and es-CL when es-MX is present. An alias locale serves its
    fallback locale's content, so a page can be viewed in it too."""
    alias_locales = [alias for alias, fallback in getattr(settings, "FALLBACK_LOCALES", {}).items() if fallback in content_locales]
    return list(dict.fromkeys(content_locales + alias_locales))


def is_alias_locale(locale: Locale) -> bool:
    return locale.language_code in settings.FALLBACK_LOCALES


def get_locale_name_with_alias_badge(locale: Locale) -> str:
    """The locale's display name, with an "alias → X" badge for alias locales. Scripts find aliases by the badge."""
    if not is_alias_locale(locale):
        return locale.get_display_name()
    return format_html(
        '{} <span class="w-status w-status--label locale-role-badge">alias → {}</span>',
        locale.get_display_name(),
        settings.FALLBACK_LOCALES[locale.language_code],
    )


def get_locales_for_cms_page(page):
    # Patch in a list of CMS-available locales for pages that are
    # translations, not just aliases
    return get_locales_with_aliases(get_cms_page_content_locales(page))


def get_cms_locales_for_path(request):
    locales = []

    if page := get_page_for_request(request=request):
        locales = get_locales_for_cms_page(page=page)

    return locales


def get_cms_environment():
    """Return a short environment label derived from APP_NAME.

    Shares its parsing with the audit log environment so the admin UI and audit
    lines always name the same environment.
    """
    return get_deployment_environment(getattr(settings, "APP_NAME", "springfield"))
