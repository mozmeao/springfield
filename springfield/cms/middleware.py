# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
import logging
from http import HTTPStatus

from django.conf import settings
from django.http import Http404, HttpResponsePermanentRedirect, HttpResponseRedirect
from django.utils.translation.trans_real import parse_accept_lang_header

from wagtail.models import Page, Site

from springfield.base.i18n import normalize_language, path_needs_lang_code
from springfield.cms.utils import LOCALE_FALLBACK_EXEMPT_ATTR, current_request
from springfield.cms.views import _serve_fallback_page

logger = logging.getLogger(__name__)


class CurrentRequestMiddleware:
    """Make the request being served available through utils.current_request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = current_request.set(request)
        try:
            return self.get_response(request)
        finally:
            current_request.reset(token)


class CMSLocaleFallbackMiddleware:
    """Middleware that handles two locale-fallback concerns for 404 responses:

    1. Alias-locale transparent serving: if the requested locale is a
       configured alias (e.g. es-AR → es-MX) and the page exists in the
       fallback locale, serve that content at the alias URL without redirecting.

    2. Accept-Language redirect: if no alias fallback is found, redirect to
       the best available locale based on the user's Accept-Language header,
       falling back to settings.LANGUAGE_CODE. When only the trailing slash is
       missing, the URL's locale is tried first.

    Note: for alias locales where Wagtail itself cannot produce a correct
    response (no Locale DB record, or no live root page translation), the
    pre-wagtail-interception is handled by ``wagtail_serve_with_locale_fallback``
    in the URL router — not here.  This middleware only handles 404s that
    come back *after* the URL router has run.
    """

    def __init__(self, get_response):
        # One-time configuration and initialization.
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        if response.status_code == HTTPStatus.NOT_FOUND:
            if self._has_null_byte(request) is True:
                # Don't bother processing URLs with null-byte content - they
                # are fake/vuln scan requests
                return response

            if not path_needs_lang_code(request.path):
                # A miss outside the localised site (e.g. /api/, /static/) has no locale to fall back from
                return response

            if getattr(request, LOCALE_FALLBACK_EXEMPT_ATTR, False):
                # A page *was* found at this path and deliberately returned 404
                # (e.g. required query params were missing or malformed). The
                # fallback logic below assumes a 404 means no page matched, so
                # it would find that same page again and redirect to it forever.
                return response

            _path = request.path.lstrip("/")
            lang_prefix, _, sub_path = _path.partition("/")
            fallback_locales = getattr(settings, "FALLBACK_LOCALES", {})

            # At this point we have a request that has resulted in a 404,
            # which means it didn't match any Django URLs, and didn't match
            # a CMS page for the current locale+path combination in the URL.

            # Check if the requested locale is a configured alias locale (e.g. es-AR → es-MX).
            # If so, try to find and serve the fallback locale's page inline — no redirect.
            # This means that the URL will be whatever the user requested (for example,
            # /es-AR/somepage), but the page content will come from the fallback locale
            # page (for example, the /es-MX/somepage Page).
            if lang_prefix in fallback_locales:
                fallback_response = _serve_fallback_page(request, lang_prefix, sub_path, fallback_locales)
                if fallback_response is not None:
                    return fallback_response
                # Fallback page not found — fall through to Accept-Language redirect logic.

            # Let's see if there is an alternative version available in a
            # different locale that the user would actually like to see.
            # And failing that, if we have it in the default locale, we can
            # fall back to that (which is consistent with what we do with
            # Fluent-based hard-coded pages).

            # Is the requested path available in other languages, checked in
            # order of user preference?
            accept_lang_header = request.headers.get("Accept-Language")

            # We only want the language codes from parse_accept_lang_header,
            # not their weighting, and we want them to be formatted the way
            # we expect them to be

            if accept_lang_header:
                ranked_locales = [normalize_language(x[0]) for x in parse_accept_lang_header(accept_lang_header)]
            else:
                ranked_locales = []

            # Ensure the default locale is also included, as a last-ditch option.
            # NOTE: remove if controversial in terms of user intent but then
            # we'll have to make sure we pass a locale code into the call to
            # url() in templates, so that cms_only_urls.py returns a useful
            # language code

            if settings.LANGUAGE_CODE not in ranked_locales:
                ranked_locales.append(settings.LANGUAGE_CODE)

            _url_path = sub_path.lstrip("/")
            append_slash_needed = settings.APPEND_SLASH and not request.path.endswith("/")
            if append_slash_needed and _url_path:
                _url_path += "/"
            elif _url_path and not _url_path.endswith("/"):
                # Every CMS URL ends in a slash, so a slash-less path that won't be
                # canonicalised has no page to redirect to.
                return response

            if append_slash_needed:
                # If only the slash is missing, the requested locale's page wins over Accept-Language
                ranked_locales = [lang_prefix, *(code for code in ranked_locales if code != lang_prefix)]

            # Route the path from each candidate locale's root page, in ranked_locales
            # order, the way Wagtail routes any request, so that a
            # RoutablePage's routes (e.g. the blog's feed/) are found as well as plain pages.
            # The roots are the site root page's translations, which avoids hard-coding
            # the root slug.

            site = Site.objects.filter(is_default_site=True).select_related("root_page").first()
            if not site:
                return response

            locale_roots = {
                locale_root.locale.language_code: locale_root
                for locale_root in Page.objects.filter(
                    translation_key=site.root_page.translation_key,
                    locale__language_code__in=ranked_locales,
                ).select_related("locale")
            }
            path_components = [component for component in _url_path.split("/") if component]

            for locale_code in ranked_locales:
                target = self._get_routed_url(request, locale_roots.get(locale_code), path_components)
                if target is None:
                    continue
                if query_string := request.META.get("QUERY_STRING"):
                    target = f"{target}?{query_string}"
                # Pure trailing-slash canonicalisation within the same locale → 301.
                # Cross-locale fallbacks remain 302 (Accept-Language dependent).
                if append_slash_needed and locale_code == lang_prefix:
                    return HttpResponsePermanentRedirect(target)
                return HttpResponseRedirect(target)

        return response

    def _get_routed_url(self, request, locale_root, path_components):
        """The URL that path_components route to under locale_root, or None when locale_root
        is None or nothing there matches. For a RoutablePage route, the route's part of the
        path is appended to the page's own URL."""
        if locale_root is None:
            return None
        try:
            page, _args, _kwargs = locale_root.specific.route(request, path_components)
        except Http404:
            return None
        page_components = [component for component in page.url_path[len(locale_root.url_path) :].split("/") if component]
        route_components = path_components[len(page_components) :]
        return page.url + "".join(f"{component}/" for component in route_components)

    def _has_null_byte(self, request):
        if "\x00" in request.path:
            logger.warning("Null byte found in request path: %s", request.path)
            # This gets called as a 404, so let's just treat it as Not Found
            return True
        return False
