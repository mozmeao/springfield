# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import logging.config
import os
import sys
import tempfile
from copy import deepcopy
from urllib.parse import urlparse

import csp.constants

from .base import *  # noqa: F403, F405

# This file:
# 1. Handles setting specific settings based on the site Springfield is serving - currently Firefox.com
# 2. Tweaks some settings if Django can detect we're running tests
# 3. django_csp settings
# 4. Sets a number of general settings applicable to all site modes


ROOT_URLCONF = "springfield.urls"

# CSP settings, expanded upon later:
# NOTE: We are providing all settings to django-csp as sets, not lists.
# - This is for de-duping, and because django-csp will convert them to `sorted` lists for us.

# NOTE: Any URLs that contain a path, not just the origin, trailing slashes are important.
# - if no path is provided, all resources are allowed from the origin.
# - if path is provided with no trailing slash: an exact-match is required.
#   - e.g. `https://example.com/api` will only match `https://example.com/api`
# - if path is provided with trailing slash: the path is a prefix-match.
#   - e.g. `https://example.com/api/` will match anything that starts with `https://example.com/api/`


CSP_ASSETS_HOST = config("CSP_ASSETS_HOST", default="")

_csp_default_src = {
    # Keep `default-src` minimal. Best to set resources in the specific directives.
    csp.constants.SELF,
}
_csp_connect_src = {
    # NOTE: Check if these need to be in the `_csp_form_action` list as well since we often
    # progressively enhance forms by using Javascript.
    csp.constants.SELF,
    CSP_ASSETS_HOST,
    BASKET_URL,
    "googletagmanager.com",
    "*.googletagmanager.com",
    "google-analytics.com",
    "*.google-analytics.com",
    "analytics.google.com",  # WT-1453
    "*.analytics.google.com",  # WT-1453
    "o1069899.sentry.io",
    "o1069899.ingest.sentry.io",
    "o1069899.ingest.us.sentry.io",
    FXA_ENDPOINT,  # noqa: F405
}
_csp_font_src = {
    csp.constants.SELF,
    CSP_ASSETS_HOST,
}
_csp_form_action = {
    csp.constants.SELF,
    # NOTE: Check if these need to be in the `_csp_connect_src` list as well since we often
    # progressively enhance forms by using Javascript.
    BASKET_URL,
    FXA_ENDPOINT,
}
# On hosts with wagtail admin enabled, we need to allow the admin to frame itself for previews.
_csp_frame_ancestors = {
    csp.constants.SELF if WAGTAIL_ENABLE_ADMIN else csp.constants.NONE,
}
_csp_frame_src = {
    csp.constants.SELF,
    "www.googletagmanager.com",
    "www.google-analytics.com",
    "accounts.firefox.com",
    "www.youtube.com",
    "www.youtube-nocookie.com",
}
_csp_img_src = {
    csp.constants.SELF,
    CSP_ASSETS_HOST,
    "data:",
    "www.mozilla.org",  # mainly for release notes images. TODO: investigate removing
    "www.firefox.com",  # for release notes images when loading from nonprod or origin hosts
    "googletagmanager.com",
    "*.googletagmanager.com",
    "google-analytics.com",
    "*.google-analytics.com",
}
_csp_media_src = {
    csp.constants.SELF,
    CSP_ASSETS_HOST,
    "www.mozilla.org",  # mainly for release notes videos. TODO: investigate removing
    "www.firefox.com",  # for release notes videos when loading from nonprod or origin hosts
    "assets.mozilla.net",
    "videos.cdn.mozilla.net",
}
_csp_script_src = {
    csp.constants.SELF,
    CSP_ASSETS_HOST,
    # TODO change settings so we don't need unsafes even in dev
    # Note: if changing settings so we don't need unsafes even in dev, also
    # remove `blob:` from the CMS admin `worker-src` below at the same time.
    csp.constants.UNSAFE_INLINE,
    csp.constants.UNSAFE_EVAL,
    "googletagmanager.com",
    "*.googletagmanager.com",
    "google-analytics.com",
    "*.google-analytics.com",
    "tagmanager.google.com",
    "www.youtube.com",
    "s.ytimg.com",
}
_csp_style_src = {
    csp.constants.SELF,
    CSP_ASSETS_HOST,
}

# When server-side GTM is enabled, our own tagging server receives measurement
# hits. Google documents `connect-src`, `img-src` and `frame-src` as all required
# for the tagging server URL, since hits fall back from fetch to an image beacon,
# and some tags redirect via an iframe. `script-src` is pre-wired here too, ahead
# of the tagging server also serving gtm.js itself in a later change.
# See https://developers.google.com/tag-platform/tag-manager/server-side/send-data
# GTM_SERVER_URL is an origin with no path.
if GTM_SERVER_URL:
    _csp_script_src.add(GTM_SERVER_URL)
    _csp_connect_src.add(GTM_SERVER_URL)
    _csp_img_src.add(GTM_SERVER_URL)
    _csp_frame_src.add(GTM_SERVER_URL)

# TODO change settings so we don't need unsafes even in dev
if config("ENABLE_DJANGO_PATTERN_LIBRARY", parser=bool, default="False"):
    _csp_style_src.add(csp.constants.UNSAFE_INLINE)

if PLAUSIBLE_DOMAIN:
    _plausible_host = urlparse(PLAUSIBLE_SCRIPT_URL).netloc
    if _plausible_host:
        _csp_script_src.add(_plausible_host)
        _csp_connect_src.add(_plausible_host)

# 2. TEST-SPECIFIC SETTINGS
# TODO: make this selectable by an env var, like the other modes
if (len(sys.argv) > 1 and sys.argv[1] == "test") or "pytest" in sys.modules:
    # Using the CachedStaticFilesStorage for tests breaks all the things.
    STORAGES["staticfiles"]["BACKEND"] = "django.contrib.staticfiles.storage.StaticFilesStorage"  # noqa: F405
    # TEMPLATE_DEBUG has to be True for Jinja to call the template_rendered
    # signal which Django's test client uses to save away the contexts for your
    # test to look at later.
    TEMPLATES[0]["OPTIONS"]["debug"] = True  # noqa: F405
    # use default product-details data
    PROD_DETAILS_STORAGE = "product_details.storage.PDFileStorage"

    # If we're using sqlite, run tests on an in-memory version, else use the configured default DB engine
    if DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3":
        DATABASES["default"] = {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}

    # Use test-specific task queues, so that jobs enqueued during a test run
    # don't end up on the queues that a local worker is processing
    RQ_DEFAULT_QUEUE = f"test_{RQ_DEFAULT_QUEUE}"
    RQ_IMAGE_RENDITIONS_QUEUE = f"test_{RQ_IMAGE_RENDITIONS_QUEUE}"
    RQ_EMAIL_DEFAULT_QUEUE = f"test_{RQ_EMAIL_DEFAULT_QUEUE}"
    RQ_QUEUES = {f"test_{queue_name}": queue_config for queue_name, queue_config in RQ_QUEUES.items()}

    # Uploads and renditions would otherwise land in the local dev site's media folder, and tests
    # never remove what they save. Set here, before springfield.urls reads it for the media route.
    # Named per process so parallel workers stay apart and tests that reload settings reuse it.
    MEDIA_ROOT = os.path.join(tempfile.gettempdir(), f"springfield-test-media-{os.getpid()}")


# 3. DJANGO-CSP SETTINGS
if extra_csp_default_src := config("CSP_DEFAULT_SRC", default="", parser=ListOf(str, allow_empty=False)):  # noqa: F405
    _csp_default_src |= set(extra_csp_default_src)
if extra_csp_connect_src := config("CSP_CONNECT_SRC", default="", parser=ListOf(str, allow_empty=False)):  # noqa: F405
    _csp_connect_src |= set(extra_csp_connect_src)
if csp_extra_frame_src := config("CSP_EXTRA_FRAME_SRC", default="", parser=ListOf(str, allow_empty=False)):  # noqa: F405
    _csp_frame_src |= set(csp_extra_frame_src)
csp_report_uri = config("CSP_REPORT_URI", default="") or None  # noqa: F405

CONTENT_SECURITY_POLICY = {
    # Default report percentage to 1% just in case the env var isn't set, we don't want to bombard Sentry.
    "REPORT_PERCENTAGE": config("CSP_REPORT_PERCENTAGE", default="1.0", parser=float),  # noqa: F405
    "DIRECTIVES": {
        "default-src": _csp_default_src,
        "base-uri": {csp.constants.NONE},
        "connect-src": _csp_connect_src,
        "font-src": _csp_font_src,
        "form-action": _csp_form_action,
        "frame-ancestors": _csp_frame_ancestors,
        "frame-src": _csp_frame_src,
        "img-src": _csp_img_src,
        "media-src": _csp_media_src,
        "object-src": {csp.constants.NONE},
        "script-src": _csp_script_src,
        "style-src": _csp_style_src,
        # WebKit applies this to http://localhost (Chromium and Firefox exempt it), so its scripts
        # never load there. The PR integration tests serve a plain-http container and turn it off.
        "upgrade-insecure-requests": config("CSP_UPGRADE_INSECURE_REQUESTS", default=str(not DEBUG), parser=bool),  # noqa: F405
        "report-uri": csp_report_uri,
    },
}


def _build_report_only_csp(
    directives: dict[str, set[str]],
    report_uri: str | None,
    report_percentage: float,
) -> dict | None:
    if not (report_uri and directives):
        return None
    return {
        "REPORT_PERCENTAGE": report_percentage,
        # django-csp adds `default-src 'self'` to any settings policy that doesn't set one, which
        # would report on every directive the trial doesn't cover. A default-src trial still wins.
        "DIRECTIVES": {"default-src": None, **directives, "report-uri": report_uri},
    }


# CSP directives we're testing that we hope to move to the enforced policy. Give each
# directive's full value, e.g. {"style-src": _csp_style_src - {csp.constants.UNSAFE_INLINE}}.
# Only these directives are sent in the report-only policy, so the rest of the enforced policy
# isn't reported twice. A resource that breaks both an enforced directive and its stricter
# trial version is still reported by both policies.
_csp_ro_directives = {}

CONTENT_SECURITY_POLICY_REPORT_ONLY = _build_report_only_csp(_csp_ro_directives, csp_report_uri, CONTENT_SECURITY_POLICY["REPORT_PERCENTAGE"])

# `CSP_PATH_OVERRIDES` and `CSP_PATH_OVERRIDES_REPORT_ONLY` are mainly for overriding CSP settings
# for CMS admin, but can override other paths.  Works in conjunction with the
# `springfield.base.middleware.CSPMiddlewareByPathPrefix` middleware.


def _override_csp(
    csp: dict[str, dict[str, set[str]]],
    append: dict[str, set[str]] = None,
    replace: dict[str, set[str]] = None,
) -> dict[str, dict[str, set[str]]]:
    # Don't modify the original CSP settings.
    csp = deepcopy(csp)

    if append is not None:
        for key, value in append.items():
            csp["DIRECTIVES"][key] = csp["DIRECTIVES"].get(key, set()) | value

    if replace is not None:
        for key, value in replace.items():
            csp["DIRECTIVES"][key] = value

    return csp


def _only_existing_directives(csp: dict[str, dict[str, set[str]]], directives: dict[str, set[str]]) -> dict[str, set[str]]:
    # Appending to a directive the report-only policy doesn't test would create a new,
    # narrower directive there and report everything it doesn't allow.
    return {key: value for key, value in directives.items() if csp["DIRECTIVES"].get(key) is not None}


#
# Path based overrides.
#

# /cms-admin/images/ loads just-uploaded images as blobs.
CMS_ADMIN_IMAGES_CSP = _override_csp(CONTENT_SECURITY_POLICY, append={"img-src": {"blob:"}})
CMS_ADMIN_IMAGES_CSP_RO = CONTENT_SECURITY_POLICY_REPORT_ONLY and _override_csp(
    CONTENT_SECURITY_POLICY_REPORT_ONLY, append=_only_existing_directives(CONTENT_SECURITY_POLICY_REPORT_ONLY, {"img-src": {"blob:"}})
)
# The CMS admin needs unsafe-inline styles for now.
_cms_admin_directives = {
    "style-src": {csp.constants.UNSAFE_INLINE},
    # The media upload forms load a video encoder. It runs its alpha splitter
    # in a Worker created from a `blob:` URL. Without `worker-src`, workers fall
    # back to `script-src`, which carries no `blob:`.
    # `blob:` does not pose any security risk as long as `script-src` above
    # keeps `unsafe-inline` and `unsafe-eval`, which already let a script on
    # these pages run generated code. If `script-src` changes, this setting
    # should change too.
    "worker-src": {csp.constants.SELF, "blob:"},
}
CMS_ADMIN_CSP = _override_csp(CONTENT_SECURITY_POLICY, append=_cms_admin_directives)
CMS_ADMIN_CSP_RO = CONTENT_SECURITY_POLICY_REPORT_ONLY and _override_csp(
    CONTENT_SECURITY_POLICY_REPORT_ONLY,
    append=_only_existing_directives(CONTENT_SECURITY_POLICY_REPORT_ONLY, _cms_admin_directives),
)

CSP_PATH_OVERRIDES = {
    # Order them from most specific to least.
    "/cms-admin/images/": CMS_ADMIN_IMAGES_CSP,
    "/cms-admin/": CMS_ADMIN_CSP,
}

# Path based overrides for report-only CSP.
if CONTENT_SECURITY_POLICY_REPORT_ONLY:
    CSP_PATH_OVERRIDES_REPORT_ONLY = {
        # Order them from most specific to least.
        "/cms-admin/images/": CMS_ADMIN_IMAGES_CSP_RO,
        "/cms-admin/": CMS_ADMIN_CSP_RO,
    }

if not DEV:  # noqa: F405
    MIDDLEWARE += ["springfield.base.middleware.FrameOptionsHeader"]  # noqa: F405


if CACHES["default"]["BACKEND"] == "django_pylibmc.memcached.PyLibMCCache":  # noqa: F405
    CACHES["default"]["BINARY"] = True  # noqa: F405
    CACHES["default"]["OPTIONS"] = {  # Maps to pylibmc "behaviors"  # noqa: F405
        "tcp_nodelay": True,
        "ketama": True,
    }

# cache for Fluent files
CACHES["fluent"] = {  # noqa: F405
    "BACKEND": "springfield.base.cache.SimpleDictCache",
    "LOCATION": "fluent",
    "TIMEOUT": FLUENT_CACHE_TIMEOUT,  # noqa: F405
    "OPTIONS": {
        "MAX_ENTRIES": 5000,
        "CULL_FREQUENCY": 4,  # 1/4 entries deleted if max reached
    },
}

# cache for product details
CACHES["product-details"] = {  # noqa: F405
    "BACKEND": "springfield.base.cache.SimpleDictCache",
    "LOCATION": "product-details",
    "OPTIONS": {
        "MAX_ENTRIES": 200,  # currently 104 json files
        "CULL_FREQUENCY": 4,  # 1/4 entries deleted if max reached
    },
}

# cache for release notes
CACHES["release-notes"] = {  # noqa: F405
    "BACKEND": "springfield.base.cache.SimpleDictCache",
    "LOCATION": "release-notes",
    "TIMEOUT": 5,
    "OPTIONS": {
        "MAX_ENTRIES": 300,  # currently 564 json files but most are rarely accessed
        "CULL_FREQUENCY": 4,  # 1/4 entries deleted if max reached
    },
}

# cache for generated QR codes
CACHES["qrcode"] = {  # noqa: F405
    "BACKEND": "springfield.base.cache.SimpleDictCache",
    "LOCATION": "qrcode",
    "TIMEOUT": None,
    "OPTIONS": {
        "MAX_ENTRIES": 20,
        "CULL_FREQUENCY": 4,  # 1/4 entries deleted if max reached
    },
}

MEDIA_URL = CDN_BASE_URL + MEDIA_URL  # noqa: F405
STATIC_URL = CDN_BASE_URL + STATIC_URL  # noqa: F405
logging.config.dictConfig(LOGGING)  # noqa: F405
