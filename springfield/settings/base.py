# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import json
import platform
import re
import socket
import struct
import sys
from os.path import abspath
from pathlib import Path
from urllib.parse import urlparse

from django.apps import apps
from django.conf.locale import LANG_INFO
from django.utils.functional import lazy

import dj_database_url
import markus
import sentry_sdk
from everett.manager import ChoiceOf, ListOf
from sentry_processor import DesensitizationProcessor
from sentry_sdk.integrations.django import DjangoIntegration
from sentry_sdk.integrations.logging import ignore_logger
from sentry_sdk.integrations.redis import RedisIntegration
from sentry_sdk.integrations.rq import RqIntegration

from springfield.base.config_manager import config

# Validates the keyring at boot. `utils.py` must stay settings-safe (see its docstring).
from springfield.firefox.referral.utils import validate_invite_code_keyring

# ROOT path of the project. A pathlib.Path object.
DATA_PATH = config("DATA_PATH", default="data")
ROOT_PATH = Path(__file__).resolve().parents[2]
DATA_PATH = ROOT_PATH / DATA_PATH
ROOT = str(ROOT_PATH)


def path(*args):
    return abspath(str(ROOT_PATH.joinpath(*args)))


def data_path(*args):
    return abspath(str(DATA_PATH.joinpath(*args)))


# Is this a development-mode deployment where we might have
# extra behaviour/helpers/URLs enabled? (eg, local dev or demo)
# (Don't infer that this specifically means our Dev _deployment_
# - it doesn't. You can use APP_NAME, below, to get that)
DEV = config("DEV", parser=bool, default="false")

# Is this particular deployment running in _production-like_ mode?
# (This will include the Dev and Staging deployments, for instance)
PROD = config("PROD", parser=bool, default="false")

DEBUG = config("DEBUG", parser=bool, default="false")

# Enable legacy CSS mode for Flare (links only CSS for legacy browsers)
FLARECSS_LEGACY_MODE = config("FLARECSS_LEGACY_MODE", parser=bool, default="false")

db_connection_max_age_secs = config("DB_CONN_MAX_AGE", default="0", parser=int)
db_conn_health_checks = config("DB_CONN_HEALTH_CHECKS", default="false", parser=bool)
db_default_url = config(
    "DATABASE_URL",
    default=f"sqlite:////{data_path('springfield.db')}",
)

DATABASES = {
    "default": dj_database_url.parse(
        db_default_url,
        conn_max_age=db_connection_max_age_secs,
        conn_health_checks=db_conn_health_checks,
    )
}
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"

TASK_QUEUE_AVAILABLE = False
RQ_QUEUES = {}

# Names of the task queues we use. When running tests, these are swapped
# for test-specific queues - see springfield/settings/__init__.py
RQ_DEFAULT_QUEUE = "default"
RQ_IMAGE_RENDITIONS_QUEUE = "image_renditions"

REDIS_URL = config("REDIS_URL", default="")
if REDIS_URL:
    TASK_QUEUE_AVAILABLE = True
    REDIS_URL = REDIS_URL.rstrip("/0")
    RQ_QUEUES = {
        # Same Redis DBs/connections
        RQ_DEFAULT_QUEUE: {"URL": f"{REDIS_URL}/0"},
        RQ_IMAGE_RENDITIONS_QUEUE: {"URL": f"{REDIS_URL}/0"},
    }

CACHE_TIME_SHORT = 60 * 10  # 10 mins
CACHE_TIME_MED = 60 * 60  # 1 hour
CACHE_TIME_LONG = 60 * 60 * 6  # 6 hours

# How long the User Routing resolver page may be reused. It is a CDN-cacheable page that freezes
# per-page state into its body — the rules' target URLs, whether routing is paused, and the
# visitor's country — and nothing purges it, so this is how long any of those may be stale.
#
# Deliberately a setting rather than a constant, and deliberately the same value the page already
# inherited from the cache middleware, so nothing about its caching changes on merge. Lowering it
# shrinks every staleness window but costs origin work on each miss, and that trade depends on
# release traffic and whether CDN shielding is on — neither knowable from here, and neither live
# until the `user_routing` waffle switch is on, because no resolver is served while it is off.
# Tunable by env var so the number can be chosen by whoever owns that trade, without a deploy.
ROUTING_RESOLVER_CACHE_SECONDS = config("ROUTING_RESOLVER_CACHE_SECONDS", default="600", parser=int)


CACHES = {
    "default": {
        "BACKEND": "springfield.base.cache.SimpleDictCache",
        "LOCATION": "default",
        "TIMEOUT": CACHE_TIME_SHORT,
        "OPTIONS": {
            "MAX_ENTRIES": 5000,
            "CULL_FREQUENCY": 4,  # 1/4 entries deleted if max reached
        },
    },
}

# Logging
LOG_LEVEL = config(
    "LOG_LEVEL",
    default="INFO",
    parser=ChoiceOf(
        str,
        ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
    ),
)
HAS_SYSLOG = True
SYSLOG_TAG = "http_app_springfield"
LOGGING_CONFIG = None

# Internationalization.

# Local time zone for this installation. Choices can be found here:
# http://en.wikipedia.org/wiki/List_of_tz_zones_by_name
# although not all choices may be available on all operating systems.
# On Unix systems, a value of None will cause Django to use the same
# timezone as the operating system.
# If running in a Windows environment this must be set to the same as your
# system time zone.
TIME_ZONE = config("TIME_ZONE", default="America/Los_Angeles")

# If you set this to False, Django will make some optimizations so as not
# to load the internationalization machinery.
USE_I18N = True

USE_TZ = True

# Use the "X-Forwarded-Host" header from the CDN to set the Hostname
# https://mozilla-hub.atlassian.net/browse/SE-4263
USE_X_FORWARDED_HOST = config("USE_X_FORWARDED_HOST", default="False", parser=bool)

# just here so Django doesn't complain
TEST_RUNNER = "django.test.runner.DiscoverRunner"

# Language code for this installation. All choices can be found here:
# http://www.i18nguy.com/unicode/language-identifiers.html
LANGUAGE_CODE = "en-US"

# Add a fallback for zh-CN, which doesn't exist in core Django
LANG_INFO["zh-CN"] = {"fallback": ["zh-hans"]}

# Languages using BiDi (right-to-left) layout. Overrides/extends Django default.
LANGUAGES_BIDI = ["ar", "ar-dz", "fa", "he", "skr", "ur"]

# Tells the product_details module where to find our local JSON files.
# This ultimately controls how LANGUAGES are constructed.
PROD_DETAILS_CACHE_NAME = "product-details"
PROD_DETAILS_CACHE_TIMEOUT = 60 * 15  # 15 min
PROD_DETAILS_STORAGE = config("PROD_DETAILS_STORAGE", default="product_details.storage.PDDatabaseStorage")
# path into which to clone the p-d json repo
PROD_DETAILS_JSON_REPO_PATH = config("PROD_DETAILS_JSON_REPO_PATH", default=data_path("product_details_json"))
PROD_DETAILS_JSON_REPO_URI = config(
    "PROD_DETAILS_JSON_REPO_URI",
    default="https://github.com/mozilla-releng/product-details.git",
)
PROD_DETAILS_JSON_REPO_BRANCH = config("PROD_DETAILS_JSON_REPO_BRANCH", default="production")
# path to updated p-d data for testing before loading into DB
PROD_DETAILS_TEST_DIR = str(Path(PROD_DETAILS_JSON_REPO_PATH).joinpath("public", "1.0"))

# Regions defined on the `/locales/` page.
LOCALES_BY_REGION = {
    "Americas": [
        "azz",
        "cak",
        "en-CA",
        "en-US",
        "es-AR",
        "es-CL",
        "es-MX",
        "gn",
        "is",
        "pt-BR",
        "trs",
    ],
    "Asia Pacific": [
        "bn",
        "gu-IN",
        "hi-IN",
        "id",
        "ja",
        "kk",
        "km",
        "kn",
        "ko",
        "lo",
        "ml",
        "mr",
        "ms",
        "my",
        "ne-NP",
        "pa-IN",
        "si",
        "ta",
        "te",
        "tg",
        "th",
        "tl",
        "ur",
        "vi",
        "zh-CN",
        "zh-TW",
    ],
    "Europe": [
        "an",
        "ast",
        "be",
        "bg",
        "br",
        "bs",
        "ca",
        "cs",
        "cy",
        "da",
        "de",
        "dsb",
        "el",
        "en-GB",
        "eo",
        "es-ES",
        "et",
        "eu",
        "fi",
        "fr",
        "fy-NL",
        "ga-IE",
        "gd",
        "gl",
        "hr",
        "hsb",
        "hu",
        "hy-AM",
        "ia",
        "it",
        "ka",
        "lij",
        "lt",
        "ltg",
        "lv",
        "mk",
        "nb-NO",
        "nl",
        "nn-NO",
        "oc",
        "pl",
        "pt-PT",
        "rm",
        "ro",
        "ru",
        "sco",
        "sk",
        "sl",
        "sq",
        "sr",
        "sv-SE",
        "tr",
        "uk",
        "uz",
    ],
    "Middle East and Africa": [
        "ach",
        "af",
        "ar",
        "az",
        "fa",
        "ff",
        "he",
        "kab",
        "skr",
        "son",
        "xh",
    ],
}


def _put_default_lang_first(langs, default_lang=LANGUAGE_CODE):
    if langs.index(default_lang):
        langs.pop(langs.index(default_lang))
    langs.insert(0, default_lang)
    return langs


# Our accepted production locales are the values from the above, plus an exception.
PROD_LANGUAGES = _put_default_lang_first(sorted(sum(LOCALES_BY_REGION.values(), [])) + ["ja-JP-mac"])


# Global L10n files.
FLUENT_DEFAULT_FILES = [
    "banners/consent-banner",
    "banners/firefox-app-store",
    "banners/m24-pencil-banner",
    "brands",
    "download_button",
    "footer-firefox",
    "footer-wnp",
    "fxa_form",
    "navigation-firefox",
    "newsletter_form",
    "send_to_device",
    "sub_navigation",
    "ui",
    "mozilla-account-promo",
    "components",
    "firefox/enterprise",
    "cms/contact",
]

FLUENT_DEFAULT_PERCENT_REQUIRED = config("FLUENT_DEFAULT_PERCENT_REQUIRED", default="80", parser=int)
FLUENT_REPO = config("FLUENT_REPO", default="mozmeao/www-firefox-l10n")
FLUENT_REPO_URL = f"https://github.com/{FLUENT_REPO}"
FLUENT_REPO_BRANCH = config("FLUENT_REPO_BRANCH", default="main")
FLUENT_REPO_PATH = DATA_PATH / "www-firefox-l10n"
# Normally just a bare GitHub token. A legacy "<github username>:<github token>"
# form is also accepted.
FLUENT_REPO_AUTH = config("FLUENT_REPO_AUTH", default="")
FLUENT_LOCAL_PATH = ROOT_PATH / "l10n"
FLUENT_L10N_TEAM_REPO = config("FLUENT_L10N_TEAM_REPO", default="mozilla-l10n/www-firefox-l10n")
FLUENT_L10N_TEAM_REPO_URL = f"https://github.com/{FLUENT_L10N_TEAM_REPO}"
FLUENT_L10N_TEAM_REPO_BRANCH = config("FLUENT_L10N_TEAM_REPO_BRANCH", default="main")
FLUENT_L10N_TEAM_REPO_PATH = DATA_PATH / "l10n-team"
# 10 seconds during dev and 10 min in prod
FLUENT_CACHE_TIMEOUT = config("FLUENT_CACHE_TIMEOUT", default="10" if DEBUG else "600", parser=int)
# Order matters. first string found wins.
FLUENT_PATHS = [
    # local FTL files
    FLUENT_LOCAL_PATH,
    # remote FTL files from l10n team
    FLUENT_REPO_PATH,
]


IGNORE_LANG_DIRS = [
    ".git",
    "configs",
    "metadata",
]


def get_dev_languages():
    try:
        return [lang.name for lang in FLUENT_REPO_PATH.iterdir() if lang.is_dir() and lang.name not in IGNORE_LANG_DIRS]
    except OSError:
        # no locale dir
        return list(PROD_LANGUAGES)


DEV_LANGUAGES = _put_default_lang_first(get_dev_languages())


# Map short locale names to long, preferred locale names. This
# will be used in urlresolvers to determine the
# best-matching locale from the user's Accept-Language header.
CANONICAL_LOCALES = {
    "en": "en-US",
    "es": "es-ES",
    "ja-JP-mac": "ja",
    "no": "nb-NO",
    "pt": "pt-BR",
    "sv": "sv-SE",
    "zh-Hant": "zh-TW",  # Bug 1263193
    "zh-Hant-TW": "zh-TW",  # Bug 1263193
    "zh-HK": "zh-TW",  # Bug 1338072
    "zh-Hant-HK": "zh-TW",  # Bug 1338072
}

# Unlocalized pages are usually redirected to the English (en-US) equivalent,
# but sometimes it would be better to offer another locale as fallback. This map
# specifies such cases.
FALLBACK_LOCALES = {
    "es-AR": "es-MX",
    "es-CL": "es-MX",
    "pt-PT": "pt-BR",
    "en-GB": "en-US",
    "en-CA": "en-US",
}

# Locales that must never be sent to Smartling. Alias locales qualify because they
# serve another locale's content, and Welsh is translated outside Smartling.
SMARTLING_EXCLUDED_LOCALES = [*FALLBACK_LOCALES.keys(), "cy"]


def lazy_lang_group():
    """Groups languages with a common prefix into a map keyed on said prefix"""
    from django.conf import settings

    groups = {}
    langs = settings.DEV_LANGUAGES if settings.DEV else settings.PROD_LANGUAGES
    for lang in langs:
        if "-" in lang:
            prefix, _ = lang.split("-", 1)
            groups.setdefault(prefix, []).append(lang)

    # add any group prefix to the group list if it is also a supported lang
    for groupid in groups:
        if groupid in langs:
            groups[groupid].append(groupid)

    # exclude groups with a single member
    return {gid: glist for gid, glist in groups.items() if len(glist) > 1}


def lazy_lang_url_map():
    from django.conf import settings

    langs = settings.DEV_LANGUAGES if settings.DEV else settings.PROD_LANGUAGES
    return {i: i for i in langs}


def lazy_langs():
    """
    Override Django's built-in with our native names

    Note: Unlike the above lazy methods, this one returns a list of tuples to
    match Django's expectations, BUT it has mixed-case lang codes, rather
    than core Django's all-lowercase codes. This is because we work with
    mixed-case codes and we'll need them in LANGUAGES when we use
    Wagtail-Localize, as that has to be configured with a subset of LANGUAGES

    :return: list of tuples

    """
    from django.conf import settings

    langs = DEV_LANGUAGES if settings.DEV else settings.PROD_LANGUAGES

    if not apps.ready:
        return [(lang, lang) for lang in langs]

    # Deferred: must stay below the apps.ready guard above, otherwise this
    # reintroduces the startup DB access that guard exists to avoid.
    from product_details import product_details

    return [(lang, product_details.languages[lang]["native"]) for lang in langs if lang in product_details.languages]


def language_url_map_with_fallbacks():
    """
    Return a complete dict of language -> URL mappings, including the canonical
    short locale maps (e.g. es -> es-ES and en -> en-US), as well as fallback
    mappings for language variations we don't support directly but via a nearest
    match

    :return: dict
    """
    lum = lazy_lang_url_map()
    langs = dict(list(lum.items()) + list(CANONICAL_LOCALES.items()))
    # Add missing short locales to the list. By default, this will automatically
    # map en to en-GB (not en-US), etc. in alphabetical order.
    # To override this behavior, explicitly define a preferred locale
    # map with the CANONICAL_LOCALES setting.
    langs.update((k.split("-")[0], v) for k, v in lum.items() if k.split("-")[0] not in langs)

    return langs


LANG_GROUPS = lazy(lazy_lang_group, dict)()
LANGUAGE_URL_MAP = lazy(lazy_lang_url_map, dict)()
LANGUAGE_URL_MAP_WITH_FALLBACKS = lazy(language_url_map_with_fallbacks, dict)()  # used in normalize_language
LANGUAGES = lazy(lazy_langs, list)()

# country code for GEO-IP lookup to return in dev mode
DEV_GEO_COUNTRY_CODE = config("DEV_GEO_COUNTRY_CODE", default="US")

# Paths that don't require a locale code in the URL.
# matches the first url component (e.g. firefox.com/robots.txt)
SUPPORTED_NONLOCALES = [
    # from redirects.urls
    "media",
    "static",
    "robots.txt",
    ".well-known",
    "mozilla-email-encryption-key.asc",
    "healthz",  # Needed for k8s
    "readiness",  # Needed for k8s
    "healthz-cron",  # status dash
    "revision.txt",  # from root_files
    "locales",
    "csrf_403",
    "pattern-library",
    "_documents",
    "school",  # short vanity URL that always redirects to /en-US/landing/school/
]

# Paths that can exist either with or without a locale code in the URL.
# Matches the whole URL path
SUPPORTED_LOCALE_IGNORE = [
    "/all-urls-global.xml",  # in sitemap urls (legacy alias)
    "/all-urls.xml",  # in sitemap urls (legacy alias)
    "/sitemap-global.xml",  # in sitemap urls
    "/sitemap.xml",  # in sitemap urls
]

# Pages that we don't want to be indexed by search engines.
# Only impacts sitemap generator. If you need to disallow indexing of
# specific URLs, add them to mozorg/templates/mozorg/robots.txt.
NOINDEX_URLS = [
    r"^(404|500)/",
    r"^csrf_403/",
    r"^cms-admin/",
    r"^django-admin/",
    r"^django-rq/",
    r"^oidc/",
    r"^\.well-known/",
    r"^download/unsupported-systems/",
    r"^download/installer-help/",
    r"^firefox/nightly/notes/feed/$",
    r"^landing/",
    r"/system-requirements/$",
    r"^thanks/$",
    r"^get/$",
    r"^analytics-tests/",
    r"^readiness/$",
    r"^healthz-cron/$",
    # exclude redirects
    r"^firefox/notes/$",
]

# Pages we do want indexed but don't show up in automated URL discovery
# or are only available in a non-default locale
EXTRA_INDEX_URLS = {
    "/features/free-pdf-editor/": ["fr"],
    "/features/complete-pdf/": ["fr"],
}

# Pages that have different URLs for different locales, e.g.
#   'firefox/private-browsing/': {
#       'en-US': '/features/private-browsing/',
#   },
ALT_CANONICAL_PATHS = {}

# NOTE:
# - In the infra config a pod IP is prepended with a trailing comma
# - In some environments, there might be no additional content after this comma
# - The `allow_empty=True` ensures the split operation works even when nothing follows the comma
# - We then use `filter()` to remove any resulting empty strings from the list
ALLOWED_HOSTS = list(
    filter(
        None,
        config(
            "ALLOWED_HOSTS",
            parser=ListOf(
                str,
                allow_empty=True,
            ),
            default="",
        ),
    )
)

# The canonical, production URL without a trailing slash
CANONICAL_URL = "https://www.firefox.com"

# Make this unique, and don't share it with anybody.
SECRET_KEY = config("SECRET_KEY", default="ssssshhhhh")

# Referral invite-code encryption (FF1).
# Symmetric keyring for turning a Firefox referral ID into a public invite code
# and back. Each key is a dedicated 256-bit AES key, hex-encoded (64 hex chars)
# in its own per-environment secret. These keys must not be reused for cookies,
# CSRF, sessions, or anything else. Add new versions to the dict as rotations
# happen (a two-deploy operation: add the key first, flip the active version in
# a later deploy). Version identifiers are single Crockford base32 characters.
# There is deliberately no default: a key committed here would be the live key
# anywhere the secret is missing, so every environment must supply its own. The
# shared non-production value is in `.env-dist` for local dev and in the env
# files for CI and the demo servers.
REFERRAL_INVITE_CODE_KEYS = {
    "1": bytes.fromhex(config("REFERRAL_INVITE_CODE_KEY_V1")),
}
REFERRAL_INVITE_CODE_ACTIVE_KEY_VERSION = config("REFERRAL_INVITE_CODE_ACTIVE_KEY_VERSION", default="1")

# Fail loudly at boot on a broken keyring rather than lazily on the first request.
validate_invite_code_keyring(REFERRAL_INVITE_CODE_KEYS, REFERRAL_INVITE_CODE_ACTIVE_KEY_VERSION)

# Countries where the referral hub and invitee download page are available.
# Defaults to US-only; can be extended via env without a code deploy.
FF_REFERRAL_COUNTRY_CODES = {c.strip() for c in config("FF_REFERRAL_COUNTRY_CODES", default="US").split(",") if c.strip()}

# If config is available, we use Google Cloud Storage, else (for local dev)
# fall back to filesytem storage

GS_BUCKET_NAME = config("GS_BUCKET_NAME", default="")
GS_PROJECT_ID = config("GS_PROJECT_ID", default="")

# Distinct GCS bucket where Data Engineering publishes periodic
# (referral_id, install_count) snapshots consumed by update_referral_data.
# Data Eng writes one CSV per publish, named
# `{REFERRAL_DATA_GCS_OBJECT_NAME_PREFIX}-YYYY-MM-DD.csv`; the
# command picks the lex-newest name (which sorts chronologically for that
# date format). Empty bucket name disables the import as a no-op.
REFERRAL_DATA_GCS_BUCKET = config("REFERRAL_DATA_GCS_BUCKET", default="")
REFERRAL_DATA_GCS_OBJECT_NAME_PREFIX = config("REFERRAL_DATA_GCS_OBJECT_NAME_PREFIX", default="referral_data")

STORAGES = {
    # In production only the CMS/Editing deployment has write access
    # to the cloud storage bucket. As such, be careful if you introduce
    # file uploads to other parts of springfield that use "default" storage -
    # it will not allow uploads for the Web deployment. You will have to
    # specify a different, dedicated storage backend for the file-upload process.
    "default": {
        "BACKEND": (
            "storages.backends.gcloud.GoogleCloudStorage" if GS_BUCKET_NAME and GS_PROJECT_ID else "django.core.files.storage.FileSystemStorage"
        ),
    },
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage" if DEBUG else "django.contrib.staticfiles.storage.ManifestStaticFilesStorage"
        ),
    },
}

MEDIA_URL = config("MEDIA_URL", default="/custom-media/")
MEDIA_ROOT = config("MEDIA_ROOT", default=path("custom-media"))
STATIC_URL = config("STATIC_URL", default="/media/")
STATIC_ROOT = config("STATIC_ROOT", default=path("static"))
STATICFILES_DIRS = (path("assets"),)
STATICFILES_FINDERS = [
    "django.contrib.staticfiles.finders.FileSystemFinder",
    "django.contrib.staticfiles.finders.AppDirectoriesFinder",
]
if DEBUG:
    STATICFILES_DIRS += (path("media"),)

GS_OBJECT_PARAMETERS = {
    "cache_control": "max-age=2592000, public, immutable"  # 2592000 == 30 days / 1 month
}


def _get_media_cdn_hostname_for_storage_backend(media_url):
    # settings.MEDIA_URL (passed in here as media_url) is a custom route on our CDN
    # that points to a cloud bucket, which we use for uploaded media from the CMS.
    #
    # Specifically, due to infra constraints, it has to point to a _sub-path_ in the bucket,
    # not the top/root of it. It also needs to be distinct from the CDN route that points to our
    # collected static assets (which are at https://<CDN_HOSTNAME>/media/ - that is STATIC_URL)
    #
    # With all this in mind, MEDIA_URL, when set, points to https://<CDN_HOSTNAME>/media/cms/
    #
    # When django-storages computes the URL for a object in that CMS bucket, it wants
    # just the hostname of the bucket, not the full CDN/proxy path to the subdir in the bucket,
    # because it opinionatedly concatenates it with GS_LOCATION (defined below, which ensures
    # the files are uploaded to the sub-path mentioned above).
    #
    # TLDR: We just need the root of the CDN, from MEDIA_URL.

    if media_url.startswith("http"):
        media_url_parsed = urlparse(media_url)
        media_cdn_hostname = f"{media_url_parsed.scheme}://{media_url_parsed.hostname}"
    else:
        media_cdn_hostname = media_url

    return media_cdn_hostname


if GS_BUCKET_NAME and GS_PROJECT_ID:
    GS_CUSTOM_ENDPOINT = _get_media_cdn_hostname_for_storage_backend(MEDIA_URL)  # hostname that proxies the storage bucket
    GS_FILE_OVERWRITE = False
    GS_LOCATION = "media/cms"  # path within the bucket to upload to

    # The GCS bucket has a uniform policy (public read, authenticated write) so we don't want
    # to try to sign URLs with querystrings here, as that will cause GCS to respond with
    # 400 Bad Request because signed URLs are not compatible with uniform access control.
    # See the notes for https://django-storages.readthedocs.io/en/latest/backends/gcloud.html#gs-default-acl
    GS_QUERYSTRING_AUTH = False
else:
    SUPPORTED_NONLOCALES += [
        "custom-media",  # using local filesystem storage (for dev)
    ]


def set_whitenoise_headers(headers, path, url):
    if "/fonts/" in url:
        headers["Cache-Control"] = "public, max-age=604800"  # one week

    if url.startswith("/.well-known/matrix/"):
        headers["Content-Type"] = "application/json"

    if url == "/.well-known/apple-app-site-association":
        headers["Content-Type"] = "application/json"


WHITENOISE_ADD_HEADERS_FUNCTION = set_whitenoise_headers
WHITENOISE_ROOT = config("WHITENOISE_ROOT", default=path("root_files"))
WHITENOISE_MAX_AGE = 6 * 60 * 60  # 6 hours

PROJECT_MODULE = "springfield"  # TODO: remove me? - seems redundant


def get_app_name(hostname):
    """
    Get the app name from the host name.

    The hostname in our deployments will be in the form `springfield-{version}-{type}-{random-ID}`
    where {version} is "dev", "stage", or "prod", and {type} is the process type
    (e.g. "web" or "clock"). Everywhere else the hostname won't be in this form and
    this helper will just return a default string.
    """
    if hostname.startswith("springfield-"):
        app_mode = hostname.split("-")[1]
        return "springfield-" + app_mode

    return "springfield"


def get_deployment_environment(app_name):
    """
    Get the deployment environment from the app name, which our deployments set to
    `springfield-{environment}` or `springfield-cms-{environment}`. Returns "local"
    for any other app name.
    """
    match = re.fullmatch(r"springfield(?:-cms)?-(dev|stage|prod|test)", app_name)
    return match.group(1) if match else "local"


HOSTNAME = platform.node()
# Prefer APP_NAME from env, but fall back to hostname parsing. TODO: remove get_app_name() usage once fully redundant
APP_NAME = config("APP_NAME", default=get_app_name(HOSTNAME))
CLUSTER_NAME = config("CLUSTER_NAME", default="")

# Stamped on every line sent to the audit.wagtail logger, so lines from each deployment can be told apart
AUDIT_LOG_TENANT = "springfield"
AUDIT_LOG_ENVIRONMENT = config("AUDIT_LOG_ENVIRONMENT", default=get_deployment_environment(APP_NAME))

ENABLE_HOSTNAME_MIDDLEWARE = config("ENABLE_HOSTNAME_MIDDLEWARE", default=str(bool(APP_NAME)), parser=bool)
# set this to enable basic auth for the entire site
# e.g. BASIC_AUTH_CREDS="thedude:thewalrus"
BASIC_AUTH_CREDS = config("BASIC_AUTH_CREDS", default="")
ENABLE_METRICS_VIEW_TIMING_MIDDLEWARE = config("ENABLE_METRICS_VIEW_TIMING_MIDDLEWARE", default="false", parser=bool)

# Optional token that arms SyntheticServerErrorMiddleware. When set (via a k8s
# Secret in webservices-infra), requests carrying the same token in the
# X-Mozilla-Ops-Canary header receive HTTP 500. Used to force user-facing
# 5xx for testing Fastly's failover cascade without breaking the /healthz/
# probe. When unset (the default in every environment) the middleware is a
# no-op and this setting has no effect.
SYNTHETIC_5XX_TOKEN = config("SYNTHETIC_5XX_TOKEN", default="")

MIDDLEWARE = [
    # IMPORTANT: this may be extended later in this file or via settings/__init__.py
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "springfield.base.middleware.HostnameMiddleware",
    "django.middleware.http.ConditionalGetMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "springfield.base.middleware.BasicAuthMiddleware",
    "springfield.base.middleware.SyntheticServerErrorMiddleware",
    "springfield.base.middleware.CatchDisallowedRedirect",
    "springfield.redirects.middleware.RedirectsMiddleware",  # must come before SpringfieldLocaleMiddleware
    "springfield.base.middleware.SpringfieldLangCodeFixupMiddleware",  # must come after RedirectsMiddleware
    "springfield.base.middleware.SpringfieldLocaleMiddleware",  # wraps django.middleware.locale.LocaleMiddleware
    "springfield.base.middleware.ClacksOverheadMiddleware",
    "springfield.base.middleware.MetricsStatusMiddleware",
    "springfield.base.middleware.MetricsViewTimingMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "springfield.base.middleware.CacheMiddleware",
    "wagtail.contrib.redirects.middleware.RedirectMiddleware",
    "springfield.cms.middleware.CurrentRequestMiddleware",
    "springfield.cms.middleware.CMSLocaleFallbackMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
]

ENABLE_CSP_MIDDLEWARE = config("ENABLE_CSP_MIDDLEWARE", default="true", parser=bool)
if ENABLE_CSP_MIDDLEWARE:
    MIDDLEWARE.append("springfield.base.middleware.CSPMiddlewareByPathPrefix")

# A conditionally installed app that deployments enable (not just local dev) must
# have its flag set in docker/bin/build_staticfiles.sh too, or its static files
# won't be in the built image.
INSTALLED_APPS = [
    # Django contrib apps
    "django.contrib.sessions",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.staticfiles",
    "django.contrib.messages",
    # Third-party apps, patches, fixes
    "commonware.response.cookies",
    # L10n
    "product_details",
    # third-party apps
    "django_htmx",
    "django_jinja_markdown",
    "django_jinja",
    "waffle",
    "watchman",
    "includecontents",
    # Wagtail CMS and related, necessary apps
    "wagtail.contrib.redirects",
    "wagtail.contrib.routable_page",
    "wagtail.documents",
    "wagtail.embeds",
    "wagtail.sites",
    "springfield.users.apps.UsersConfig",  # replaces "wagtail.users"
    "wagtail.snippets",
    "wagtail.images",
    "wagtailmedia",
    "wagtail_localize_smartling",  # Has to come before wagtail_localize
    "wagtail_localize_intentional_blanks",  # Must be before wagtail_localize for template overrides
    "wagtail_localize",
    "wagtail_localize.locales",  # This replaces "wagtail.locales"
    "wagtail.search",
    "wagtaildraftsharing",  # has to come before wagtail.admin due to template overriding; also needs wagtail.snippets
    "wagtail.admin",
    "wagtail",
    "wagtail_thumbnail_choice_block",
    "modelcluster",
    "taggit",
    "csp",
    "wagtail_link_block",
    # Local apps
    # Should be loaded after Wagtail for hooks like springfield.cms.wagtail_hooks.register_uid_link_handlers
    "springfield.base",
    "springfield.cms",  # Wagtail-based CMS bases
    "springfield.blog",  # needs to be loaded after springfield.cms
    "springfield.firefox",
    "springfield.newsletter",
    "springfield.privacy",
    "springfield.releasenotes",
    "springfield.utils",
    "springfield.sitemaps",
    # last so that redirects here will be last
    "springfield.redirects",
    # libs
    "django_extensions",
    "lib.l10n_utils",
    "django_rq",
    "django_rq_email_backend",
    "mozilla_django_oidc",  # needs to be loaded after django.contrib.auth
    "wagtail_localize_dashboard",
]

# Sessions
#
# NB: There are no sessions in Springfield - it's currently stateless.
# Django's messages framework is configured to use cookie storage,
# not session storage - see MESSAGE_STORAGE below

# legacy setting. backward compat.
DISABLE_SSL = config("DISABLE_SSL", default="true", parser=bool)
# SecurityMiddleware settings
SECURE_REFERRER_POLICY = config("SECURE_REFERRER_POLICY", default="strict-origin-when-cross-origin")
SECURE_HSTS_SECONDS = config("SECURE_HSTS_SECONDS", default="0", parser=int)
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_CONTENT_TYPE_NOSNIFF = config("SECURE_CONTENT_TYPE_NOSNIFF", default="true", parser=bool)
SECURE_SSL_REDIRECT = config("SECURE_SSL_REDIRECT", default=str(not DISABLE_SSL), parser=bool)
SECURE_REDIRECT_EXEMPT = [
    r"^readiness/$",
    r"^healthz-cron/$",
]
if config("USE_SECURE_PROXY_HEADER", default=str(SECURE_SSL_REDIRECT), parser=bool):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

STRFTIME_FORMAT_INTERNAL_USE = "%Y-%m-%d %H:%M:%S"

# watchman
WATCHMAN_DISABLE_APM = True
WATCHMAN_CHECKS = (
    "watchman.checks.caches",
    "watchman.checks.databases",
)


def _is_springfield_custom_app(app_name):
    return app_name.startswith("springfield.")


TEMPLATES = [
    {
        "BACKEND": "django_jinja.jinja2.Jinja2",
        "APP_DIRS": False,
        "DIRS": [f"springfield/{name.split('.')[1]}/templates" for name in INSTALLED_APPS if _is_springfield_custom_app(name)],
        "OPTIONS": {
            "match_extension": None,
            "finalize": lambda x: x if x is not None else "",
            "context_processors": [
                "django.contrib.auth.context_processors.auth",
                "django.template.context_processors.debug",
                "django.template.context_processors.media",
                "django.template.context_processors.request",
                "django.contrib.messages.context_processors.messages",
                "springfield.base.context_processors.i18n",
                "springfield.base.context_processors.globals",
                "springfield.base.context_processors.geo",
                "springfield.base.context_processors.canonical_path",
                "springfield.base.context_processors.current_year",
                "springfield.firefox.context_processors.latest_firefox_versions",
                "springfield.cms.pattern_contexts.pattern_library_l10n_context",
            ],
            "extensions": [
                "jinja2.ext.do",
                "jinja2.ext.i18n",
                "jinja2.ext.loopcontrols",
                "django_jinja.builtins.extensions.CsrfExtension",
                "django_jinja.builtins.extensions.StaticFilesExtension",
                "django_jinja.builtins.extensions.DjangoFiltersExtension",
                "django_jinja_markdown.extensions.MarkdownExtension",
                "wagtail.jinja2tags.core",
                "wagtail.images.jinja2tags.images",
                "includecontents.jinja2.IncludeContentsExtension",
            ],
            "environment": "springfield.jinja2.custom_environment",
        },
    },
    {
        # Wagtail needs the standard Django template backend
        # https://docs.wagtail.org/en/stable/reference/jinja2.html#configuring-django
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "DIRS": [
            "springfield/admin/templates",
        ],
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "wagtail.contrib.settings.context_processors.settings",
                "springfield.cms.context_processors.cms_admin",
            ],
        },
    },
]
PATTERN_LIBRARY = {
    # Groups of templates for the pattern library navigation. The keys
    # are the group titles and the values are lists of template name prefixes that will
    # be searched to populate the groups.
    "SECTIONS": (
        ("Docs", ["pattern-library/docs"]),
        ("Base Styles", ["pattern-library/base-styles"]),
        ("Components", ["pattern-library/components/flare/"]),
        ("Context Specific Components", ["pattern-library/context-specific/"]),
    ),
    # Configure which files to detect as templates.
    "TEMPLATE_SUFFIX": ".html",
    # Set which template components should be rendered inside of,
    # so they may use page-level component dependencies like CSS.
    "PATTERN_BASE_TEMPLATE_NAME": "cms/base-pattern.html",
    # Any template in BASE_TEMPLATE_NAMES or any template that extends a template in
    # BASE_TEMPLATE_NAMES is a "page" and will be rendered as-is without being wrapped.
    "BASE_TEMPLATE_NAMES": ["base-flare.html"],
    # CUSTOM_CSS allows users to override pattern library styles by providing a path to a CSS file
    # (relative to STATIC_URL) that contains CSS custom properties. This file will be included
    # after the main bundle to override default styles.
    "CUSTOM_CSS": "css/pattern_library/theme.css",
    # SITE_TITLE allows users to customize the pattern library title displayed in the header
    "SITE_TITLE": "Mozilla Flare",
}

BASKET_URL = config("BASKET_URL", default="https://basket.mozilla.org")
BASKET_API_KEY = config("BASKET_API_KEY", default="")
# Signs requests to basket's intake endpoint, paired with BASKET_API_KEY.
BASKET_INTAKE_HMAC_SECRET = config("BASKET_INTAKE_HMAC_SECRET", default="")
BASKET_TIMEOUT = config("BASKET_TIMEOUT", parser=int, default="10")
BASKET_SUBSCRIBE_URL = f"{BASKET_URL}/news/subscribe/"

BOUNCER_URL = config("BOUNCER_URL", default="https://download.mozilla.org/")

# Use a message storage mechanism that doesn't need a database.
# This can be changed to use session once we do add a database.
MESSAGE_STORAGE = "django.contrib.messages.storage.cookie.CookieStorage"

default_email_backend = "django.core.mail.backends.smtp.EmailBackend"
if DEBUG:
    default_email_backend = "django.core.mail.backends.console.EmailBackend"
elif TASK_QUEUE_AVAILABLE is True:
    default_email_backend = "django_rq_email_backend.backends.RQEmailBackend"

# The queue that django-rq-email-backend sends emails via, when it is in use
RQ_EMAIL_DEFAULT_QUEUE = RQ_DEFAULT_QUEUE

DEFAULT_FROM_EMAIL = "Mozilla.com <noreply@mozilla.com>"

EMAIL_BACKEND = config("EMAIL_BACKEND", default=default_email_backend)
EMAIL_HOST = config("EMAIL_HOST", default="localhost")
EMAIL_PORT = config("EMAIL_PORT", default="25", parser=int)
EMAIL_USE_TLS = config("EMAIL_USE_TLS", default="false", parser=bool)
EMAIL_SUBJECT_PREFIX = config("EMAIL_SUBJECT_PREFIX", default="[springfield] ")
EMAIL_HOST_USER = config("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = config("EMAIL_HOST_PASSWORD", default="")

# Prefix for media. No trailing slash.
# e.g. '//springfield.cdn.mozilla.net'
CDN_BASE_URL = config("CDN_BASE_URL", default="")

DONATE_LINK = "https://foundation.mozilla.org/{location}"

# Official Firefox Instagram accounts
MOZILLA_INSTAGRAM_ACCOUNTS = {
    "en-US": "https://www.instagram.com/mozilla/",
    "de": "https://www.instagram.com/mozilla_deutschland/",
}

# Mozilla accounts product links
# ***This URL *MUST* end in a traling slash!***
FXA_ENDPOINT = config(
    "FXA_ENDPOINT",
    default=("https://accounts.stage.mozaws.net/" if DEV else "https://accounts.firefox.com/"),
)

# Google Play and Apple App Store settings
from .appstores import (  # noqa: E402, F401
    APPLE_APPSTORE_COUNTRY_MAP,
    APPLE_APPSTORE_FIREFOX_LINK,
    APPLE_APPSTORE_FOCUS_LINK,
    APPLE_APPSTORE_KLAR_LINK,
    APPLE_APPSTORE_VPN_LINK,
    GOOGLE_PLAY_FIREFOX_BETA_LINK,
    GOOGLE_PLAY_FIREFOX_LINK,
    GOOGLE_PLAY_FIREFOX_LINK_UTMS,
    GOOGLE_PLAY_FIREFOX_NIGHTLY_LINK,
    GOOGLE_PLAY_FIREFOX_SEND_LINK,
    GOOGLE_PLAY_FOCUS_LINK,
    GOOGLE_PLAY_KLAR_LINK,
    GOOGLE_PLAY_VPN_LINK,
    MICROSOFT_WINDOWS_STORE_FIREFOX_BETA_DIRECT_LINK,
    MICROSOFT_WINDOWS_STORE_FIREFOX_BETA_WEB_LINK,
    MICROSOFT_WINDOWS_STORE_FIREFOX_DIRECT_LINK,
    MICROSOFT_WINDOWS_STORE_FIREFOX_WEB_LINK,
)

# Download tracking only recognises these links' hosts, and release APKs on archive.mozilla.org.
# Update media/js/base/datalayer-productdownload.es6.js if a link moves to another host.
MI_STORE_FIREFOX_LINK = config("MI_STORE_FIREFOX_LINK", default="")
HUAWEI_APPGALLERY_FIREFOX_LINK = config("HUAWEI_APPGALLERY_FIREFOX_LINK", default="")
FIREFOX_ANDROID_APK_LINK = config("FIREFOX_ANDROID_APK_LINK", default="")

# Locales that should display the 'Send to Device' widget
SEND_TO_DEVICE_LOCALES = [
    "de",
    "en-GB",
    "en-US",
    "es-AR",
    "es-CL",
    "es-ES",
    "es-MX",
    "fr",
    "id",
    "pl",
    "pt-BR",
    "ru",
    "zh-TW",
]

SEND_TO_DEVICE_MESSAGE_SETS = {
    "default": {
        "email": {
            "all": "download-firefox-mobile",
        }
    },
    "fx-mobile-download-desktop": {
        "email": {
            "all": "download-firefox-mobile-reco",
        }
    },
    "fx-whatsnew": {
        "email": {
            "all": "download-firefox-mobile",
        }
    },
    "firefox-mobile-welcome": {
        "email": {
            "all": "firefox-mobile-welcome",
        }
    },
}

RELEASE_NOTES_PATH = config("RELEASE_NOTES_PATH", default=data_path("release_notes"))
RELEASE_NOTES_REPO = config("RELEASE_NOTES_REPO", default="https://github.com/mozilla/release-notes.git")
RELEASE_NOTES_BRANCH = config("RELEASE_NOTES_BRANCH", default="master")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "root": {
        "level": LOG_LEVEL,
        "handlers": ["console"],
    },
    "formatters": {
        "verbose": {"format": "%(levelname)s %(asctime)s %(module)s %(message)s"},
        # Audit messages are already JSON; written bare, Cloud Logging parses each one into jsonPayload
        "bare_message": {"format": "%(message)s"},
    },
    "handlers": {
        "null": {
            "class": "logging.NullHandler",
        },
        "console": {
            "class": "logging.StreamHandler",
            "stream": sys.stdout,
            "formatter": "verbose",
        },
        "audit_console": {
            "class": "logging.StreamHandler",
            "stream": sys.stdout,
            "formatter": "bare_message",
        },
    },
    "loggers": {
        "django.db.backends": {
            "level": "ERROR",
            "handlers": ["console"],
            "propagate": False,
        },
        "mozilla_django_oidc": {
            "handlers": ["console"],
            "level": "DEBUG",
        },
        "audit.wagtail": {
            "handlers": ["audit_console"],
            "level": "INFO",
            "propagate": False,
        },
    },
}

# DisallowedHost gets a lot of action thanks to scans/bots/scripts,
# but we need not take any action because it's already HTTP 400-ed.
# Note that we ignore at the Sentry client level
ignore_logger("django.security.DisallowedHost")
# Sentry records every log call as a breadcrumb regardless of `propagate`, and the
# user-deletion audit line carries an email address
ignore_logger("audit.wagtail")

PASSWORD_HASHERS = ["django.contrib.auth.hashers.PBKDF2PasswordHasher"]
ADMINS = MANAGERS = config("ADMINS", parser=json.loads, default="[]")

GTM_CONTAINER_ID = config("GTM_CONTAINER_ID", default="")


def _normalize_gtm_server_url(url):
    # Coerce to an https:// origin so the front-end can append a path and CSP
    # gets a valid source. A bare hostname is the likely mistake here, since the
    # adjacent CSP entries and CSP_CONNECT_SRC are all written that way, and it
    # would resolve page-relative in the browser and 404 without a CSP warning.
    host = url.removeprefix("https://").removeprefix("http://").removeprefix("//").rstrip("/")
    return f"https://{host}" if host else ""


# When empty, our own tagging server isn't receiving hits and CSP doesn't need to allow it.
GTM_SERVER_URL = _normalize_gtm_server_url(config("GTM_SERVER_URL", default=""))

# The site identifier events are attributed to (rendered as `data-domain`), not
# where the tracker is hosted. See PLAUSIBLE_SCRIPT_URL for the tracker origin.
PLAUSIBLE_DOMAIN = config("PLAUSIBLE_DOMAIN", default="")
# Served from our own subdomain so the script and its events endpoint are both
# first-party. plausible.es6.js derives /api/event on this same origin.
PLAUSIBLE_SCRIPT_URL = config("PLAUSIBLE_SCRIPT_URL", default="https://pa.firefox.com/js/script.js")

STUB_ATTRIBUTION_HMAC_KEY = config("STUB_ATTRIBUTION_HMAC_KEY", default="")
STUB_ATTRIBUTION_RATE = config("STUB_ATTRIBUTION_RATE", default=str(1 if DEV else 0), parser=float)
STUB_ATTRIBUTION_MAX_LEN = config("STUB_ATTRIBUTION_MAX_LEN", default="600", parser=int)


# via http://stackoverflow.com/a/6556951/107114
def get_default_gateway_linux():
    """Read the default gateway directly from /proc."""
    try:
        with open("/proc/net/route") as fh:
            for line in fh:
                fields = line.strip().split()
                if fields[1] != "00000000" or not int(fields[3], 16) & 2:
                    continue

                return socket.inet_ntoa(struct.pack("<L", int(fields[2], 16)))
        return "localhost"
    except OSError:
        return "localhost"


FIREFOX_MOBILE_SYSREQ_URL = "https://support.mozilla.org/kb/will-firefox-work-my-mobile-device"

MOZILLA_LOCATION_SERVICES_KEY = "a9b98c12-d9d5-4015-a2db-63536c26dc14"

DEAD_MANS_SNITCH_URL = config("DEAD_MANS_SNITCH_URL", default="")  # see cron.py
# There is also a DB_UPDATE_SCRIPT_DMS_URL defined in env vars, which is called directly from
# the bash script bin/run-db-update.sh

# SENTRY CONFIG
SENTRY_DSN = config("SENTRY_DSN", default="")
# Data scrubbing before Sentry
# https://github.com/laiyongtao/sentry-processor
SENSITIVE_FIELDS_TO_MASK_ENTIRELY = [
    # X-Mozilla-Ops-Canary carries the SYNTHETIC_5XX_TOKEN value on cascade-test
    # requests; keep it out of Sentry events so the token cannot leak via error
    # reports. Must be lowercase: DesensitizationProcessor lowercases the event
    # key before doing a substring match, but does NOT lowercase the configured
    # blocklist entries, so a mixed-case entry here would never match.
    "x-mozilla-ops-canary",
    # `ref_key` is a referral ID and `invitation` is its invite code, the plaintext
    # and ciphertext of the FF1 mapping. Both arrive as query params on public
    # pages, so the Django integration puts them in `request.query_string` on any
    # event raised during such a request, not just ones we capture deliberately.
    "ref_key",
    "invitation",
    # GIT_CONFIG_VALUE_0 carries a base64-encoded git credential in an
    # AUTHORIZATION header value, set as a git subprocess env var. The
    # default "token" blocklist entry doesn't match this key name, and it
    # can appear as a stack-frame local on a failed git subprocess call.
    "git_config_value",
    # A GitRepo(authentication=...) value is a raw, unencoded credential
    # (not even base64), and can appear as a plain dict value on a
    # stack-frame local (e.g. a params dict passed to GitRepo(**params))
    # on a failed git subprocess call.
    "authentication",
    # GitRepo.git() merges the whole of os.environ into a frame-local dict
    # (git_options["env"]) to pass through to the subprocess. FLUENT_REPO_AUTH
    # is read from that same os.environ at config-load time, so it's one of
    # the many keys carried along verbatim, unmasked by "authentication" or
    # "git_config_value" (both are our own key names, not the raw env var's).
    "fluent_repo_auth",
    # Basket's field list, minus "country" and "countryCode". A country is
    # barely PII on its own, and as a substring match it also hid the
    # country_code locals that geo-routing bugs need. Where a country sits next
    # to real PII, in a ContactPage submission, scrub_sentry_event() below
    # already masks the request body and drops the frame vars.
    "amo_id",
    "company",
    "custom_id",
    "email",
    "first_name",
    "firstname",
    "fxa_id",
    "ip_address",
    "job_title",
    "last_name",
    "lastname",
    "lead_fields",
    "mobile_number",
    "payee_id",
    "payload",
    "phone",
    "primary_email",
    "remote_addr",
    "remoteaddresschain",
    "task_fields",
    "token",
    "uid",
    "user",
    "x-forwarded-for",
]
# Exact key names, lowercased, that are never masked. The list above matches
# substrings, so "user" would otherwise also hide the User-Agent header, from
# which Sentry builds an event's browser and OS context.
SENSITIVE_FIELDS_NEVER_MASKED = {
    "user-agent",
    "user_agent",
    "http_user_agent",
}


class SpringfieldDesensitizationProcessor(DesensitizationProcessor):
    def sanitize(self, item: object, value: object) -> object:
        if item is not None:
            key = item.decode("utf-8", "replace") if isinstance(item, bytes) else str(item)
            if key.lower() in SENSITIVE_FIELDS_NEVER_MASKED:
                # A dict value is still walked, so sensitive keys nested under
                # an exempt one are masked as usual.
                return value
        return super().sanitize(item, value)


SENTRY_IGNORE_ERRORS = (
    BrokenPipeError,
    ConnectionResetError,
)

# (module, qualified-name prefix) pairs for code whose locals hold a ContactPage
# submission, whose field names editors choose, so key-based masking can't
# catch them. The frames it calls into (Django form cleaning, requests, json,
# EmailMessage) hold the same data under generic names such as `value`, so when
# any of it is on the stack, every frame's vars are dropped. The prefix also
# covers the ContactForm class that ContactPage.get_form defines.
SENTRY_FRAME_VARS_DROPPED_FOR = {
    ("springfield.cms.models.pages", "ContactPage."),
}


def get_exception_chain(exception: BaseException) -> list[BaseException]:
    """Return the exception and every exception chained to or grouped in it."""
    chain = []
    seen_ids = set()
    pending = [exception]
    while pending:
        current = pending.pop()
        if current is None or id(current) in seen_ids:
            continue
        seen_ids.add(id(current))
        chain.append(current)
        pending.extend([current.__cause__, current.__context__, *getattr(current, "exceptions", ())])
    return chain


def has_sensitive_traceback(exception: BaseException) -> bool:
    # Sentry's serialized frames record only the bare function name, which
    # can't tell ContactPage.serve from every other page's serve, so this reads
    # qualified names from the live traceback instead.
    for chained_exception in get_exception_chain(exception):
        traceback = chained_exception.__traceback__
        while traceback is not None:
            frame = traceback.tb_frame
            module = frame.f_globals.get("__name__")
            qualified_name = frame.f_code.co_qualname
            if any(module == dropped_module and qualified_name.startswith(prefix) for dropped_module, prefix in SENTRY_FRAME_VARS_DROPPED_FOR):
                return True
            traceback = traceback.tb_next
    return False


def scrub_sentry_event(event: dict, hint: dict | None, mask: str) -> dict:
    # Request bodies are masked whole: the Django integration attaches them
    # even with send_default_pii off, and a ContactPage POST carries whatever
    # fields the editor defined.
    request = event.get("request")
    if isinstance(request, dict) and request.get("data"):
        request["data"] = mask

    exc_info = (hint or {}).get("exc_info")
    if exc_info and exc_info[1] is not None and has_sensitive_traceback(exc_info[1]):
        for value in (event.get("exception") or {}).get("values") or []:
            for frame in (value.get("stacktrace") or {}).get("frames") or []:
                frame.pop("vars", None)
    return event


def before_send(event: dict, hint: dict | None) -> dict | None:
    if hint and "exc_info" in hint:
        exc_type, exc_value, tb = hint["exc_info"]
        if isinstance(exc_value, SENTRY_IGNORE_ERRORS):
            return None

    processor = SpringfieldDesensitizationProcessor(
        with_default_keys=True,
        sensitive_keys=SENSITIVE_FIELDS_TO_MASK_ENTIRELY,
    )
    event = processor.process(event, hint)
    return scrub_sentry_event(event, hint, processor.MASK)


if SENTRY_DSN:
    sentry_sdk.init(
        dsn=SENTRY_DSN,
        release=config("GIT_SHA", default=""),
        server_name=".".join(x for x in [APP_NAME, CLUSTER_NAME] if x),
        integrations=[DjangoIntegration(), RedisIntegration(), RqIntegration()],
        before_send=before_send,
    )

# Frontend uses the same DSN as backend by default, but we'll
# specify a separate one for FE use in Production only
SENTRY_FRONTEND_DSN = config("SENTRY_FRONTEND_DSN", default=SENTRY_DSN)

# Statsd metrics via markus
if DEBUG or config("DISABLE_LOCAL_MARKUS", default="false", parser=bool):
    MARKUS_BACKENDS = [
        {
            "class": "markus.backends.logging.LoggingMetrics",
            "options": {"logger_name": "metrics"},
        },
    ]
else:
    STATSD_HOST = config("STATSD_HOST", default=get_default_gateway_linux())
    STATSD_PORT = config("STATSD_PORT", default="8125", parser=int)
    STATSD_NAMESPACE = config("APP_NAME", default="springfield-local")

    MARKUS_BACKENDS = [
        {
            "class": "markus.backends.datadog.DatadogMetrics",
            "options": {
                "statsd_host": STATSD_HOST,
                "statsd_port": STATSD_PORT,
                "statsd_namespace": STATSD_NAMESPACE,
            },
        },
    ]

markus.configure(backends=MARKUS_BACKENDS)

# Django-CSP settings are in settings/__init__.py, where they are
# set according to site mode

# Countries that need to see cookie banner
# See https://www.gov.uk/eu-eea

DATA_CONSENT_COUNTRIES = [
    "AT",  # Austria
    "BE",  # Belgium
    "BG",  # Bulgaria
    "HR",  # Croatia
    "CY",  # Republic of Cyprus
    "CZ",  # Czech Republic
    "DK",  # Denmark
    "EE",  # Estonia
    "FI",  # Finland
    "FR",  # France
    "DE",  # Germany
    "GR",  # Greece
    "HU",  # Hungary
    "IE",  # Ireland
    "IS",  # Iceland
    "IT",  # Italy
    "LV",  # Latvia
    "LI",  # Liechtenstein
    "LT",  # Lithuania
    "LU",  # Luxembourg
    "MT",  # Malta
    "NL",  # Netherlands
    "NO",  # Norway
    "PL",  # Poland
    "PT",  # Portugal
    "RO",  # Romania
    "SK",  # Slovakia
    "SI",  # Slovenia
    "ES",  # Spain
    "SE",  # Sweden
    "CH",  # Switzerland
    "GB",  # United Kingdom
]

# Extra countries (beyond DATA_CONSENT_COUNTRIES) where the Plausible
# analytics script should load. This is intentionally env-driven so we can
# turn a country on or off per environment (dev/stage/prod) without a code
# change or deploy, and so it can be reverted instantly if needed. Additionally,
# this is likely a temporary measurement addition.
# Set the PLAUSIBLE_EXTRA_COUNTRIES env var to a comma-separated list of
# ISO country codes, e.g.: PLAUSIBLE_EXTRA_COUNTRIES=BR,CA
# Empty by default (no extra countries). The `if c.strip()` guard drops empty
# tokens (e.g. a trailing comma) so the set never contains a blank string that
# could match an empty country code.
PLAUSIBLE_EXTRA_COUNTRIES = {c.strip() for c in config("PLAUSIBLE_EXTRA_COUNTRIES", default="").split(",") if c.strip()}


# RELAY =========================================================================================

RELAY_PRODUCT_URL = config(
    "RELAY_PRODUCT_URL",
    default=("https://stage.fxprivaterelay.nonprod.cloudops.mozgcp.net/" if DEV else "https://relay.firefox.com/"),
)


# Authentication with Mozilla OpenID Connect / Auth0 ============================================

LOGIN_ERROR_URL = "/cms-admin/"
LOGIN_REDIRECT_URL_FAILURE = "/cms-admin/"
LOGIN_REDIRECT_URL = "/cms-admin/"
LOGOUT_REDIRECT_URL = "/cms-admin/"

OIDC_RP_SIGN_ALGO = "RS256"

# How frequently do we check with the provider that the user still exists and is authorised?
OIDC_RENEW_ID_TOKEN_EXPIRY_SECONDS = config(
    "OIDC_RENEW_ID_TOKEN_EXPIRY_SECONDS",
    default="64800",  # 18 hours
    parser=int,
)

OIDC_CREATE_USER = False  # We don't want drive-by signups

OIDC_RP_CLIENT_ID = config("OIDC_RP_CLIENT_ID", default="")
OIDC_RP_CLIENT_SECRET = config("OIDC_RP_CLIENT_SECRET", default="")

OIDC_OP_AUTHORIZATION_ENDPOINT = "https://auth.mozilla.auth0.com/authorize"
OIDC_OP_TOKEN_ENDPOINT = "https://auth.mozilla.auth0.com/oauth/token"
OIDC_OP_USER_ENDPOINT = "https://auth.mozilla.auth0.com/userinfo"
OIDC_OP_DOMAIN = "auth.mozilla.auth0.com"
OIDC_OP_JWKS_ENDPOINT = "https://auth.mozilla.auth0.com/.well-known/jwks.json"

# If True (which should only be for local work in your .env), then show
# username and password fields when signing up, not the SSO button
USE_SSO_AUTH = config("USE_SSO_AUTH", default="true", parser=bool)

if USE_SSO_AUTH:
    AUTHENTICATION_BACKENDS = (
        # Deliberately OIDC only, else no entry by any other means
        "mozilla_django_oidc.auth.OIDCAuthenticationBackend",
    )
else:
    AUTHENTICATION_BACKENDS = (
        # Regular username + password auth
        "django.contrib.auth.backends.ModelBackend",
    )

# Note that AUTHENTICATION_BACKENDS is overridden in tests, so take care
# to check/amend those if you add additional auth backends

# Extra Wagtail config to disable password usage (SSO should be the only route)
# https://docs.wagtail.org/en/v4.2.4/reference/settings.html#wagtail-password-management-enabled
# Don't let users change or reset their password
if USE_SSO_AUTH:
    WAGTAIL_PASSWORD_MANAGEMENT_ENABLED = False
    WAGTAIL_PASSWORD_RESET_ENABLED = False

    # Don't require a password when creating a user,
    # and blank password means cannot log in unless via SSO
    WAGTAILUSERS_PASSWORD_ENABLED = False

# Custom CSRF failure view to show custom CSRF messaging, which is
# more likely to appear with SSO auth enabled, when sessions expire
CSRF_FAILURE_VIEW = "springfield.base.views.csrf_failure"

# WAGTAIL =======================================================================================

WAGTAIL_SITE_NAME = config("WAGTAIL_SITE_NAME", default="Firefox.com")

# Disable use of Gravatar URLs.
# Important: if this is enabled in the future, make sure you redact the
# `wagtailusers_profile.avatar` column when exporting the DB to sqlite
WAGTAIL_GRAVATAR_PROVIDER_URL = None

WAGTAILADMIN_BASE_URL = config("WAGTAILADMIN_BASE_URL", default="")

# Disable Wagtail autosave - doesn't play well with our infra, resulting in false notifications of stale pages
# https://docs.wagtail.org/en/stable/reference/settings.html#wagtail-autosave-interval
WAGTAIL_AUTOSAVE_INTERVAL = 0

# Wagtail upgrades are planned work, so don't show editors the dashboard notice about new releases
WAGTAIL_ENABLE_UPDATE_CHECK = False

# Custom setting (not a Wagtail core one) that we use to plug in/unplug the admin UI entirely
WAGTAIL_ENABLE_ADMIN = config("WAGTAIL_ENABLE_ADMIN", default="false", parser=bool)
# The production domain for the CMS admin interface
CMS_HOSTNAME = config("CMS_HOSTNAME", default="")

if WAGTAIL_ENABLE_ADMIN:
    # Enable Middleware essential for admin

    INSTALLED_APPS += [
        # django.contrib.admin needs SessionMiddleware and AuthenticationMiddleware to be specced, and fails
        # hard if it's in INSTALLED_APPS when they are not, so we have to defer adding it till here
        "django.contrib.admin",
        # wagtail_localize_smartling > 0.10 needs django.contrib.humanize
        "django.contrib.humanize",
        # Wagtail's v3 API and its "API tokens" admin screen; the API itself is served only while the `WAGTAIL_API_ENABLED` switch is on
        "wagtail.api.v3",
    ]

    for midddleware_spec in [
        "mozilla_django_oidc.middleware.SessionRefresh",  # In case someone has their Auth0 revoked while logged in, revalidate it
        "django.middleware.csrf.CsrfViewMiddleware",
        "django.contrib.auth.middleware.AuthenticationMiddleware",
        "django.contrib.sessions.middleware.SessionMiddleware",
    ]:
        MIDDLEWARE.insert(3, midddleware_spec)

    SUPPORTED_NONLOCALES.extend(
        [
            "cms-admin",
            "django-admin",
            "django-rq",
            "oidc",
            "_internal_draft_preview",
            "intentional-blanks",  # wagtail-localize-intentional-blanks
            "api",  # Wagtail v3 API
        ]
    )

    # The v3 API's /docs/ and /openapi.json pages are public, so they stay off unless asked for
    WAGTAILAPI_DOCS_ENABLED = config("WAGTAILAPI_DOCS_ENABLED", default="false", parser=bool)

    # Increase the number of form fields allowed to be submitted in one GET/POST,
    # but only for deployments where the CMS is enabled. This is needed to support
    # complex pages with lots of (small, but) nested fields.
    # Resolves https://mozilla.sentry.io/issues/5800147294
    DATA_UPLOAD_MAX_NUMBER_FIELDS = 10_000


def lazy_wagtail_langs():
    enabled_wagtail_langs = [
        # Notes:
        # 1) The labels are only used internally so can be in English
        # 2) These are the springfield-side lang codes. They are mapped to
        # Smartling-specific ones in the WAGTAIL_LOCALIZE_SMARTLING settings, below
        ("en-US", "English (US)"),
        ("en-GB", "English (Great Britain)"),
        ("en-CA", "English (Canada)"),
        ("de", "German"),
        ("fr", "French"),
        ("es-AR", "Spanish (Argentina)"),
        ("es-CL", "Spanish (Chile)"),
        ("es-ES", "Spanish (Spain)"),
        ("es-MX", "Spanish (México)"),
        ("it", "Italian"),
        ("ja", "Japanese"),
        ("nl", "Dutch (Netherlands)"),
        ("pl", "Polish"),
        ("pt-BR", "Portuguese (Brazil)"),
        ("pt-PT", "Portuguese (Portugal)"),
        ("ru", "Russian"),
        ("zh-CN", "Chinese (China-Simplified)"),
        ("id", "Indonesian"),
        ("tr", "Turkish"),
        ("cy", "Welsh"),
    ]
    enabled_language_codes = [x[0] for x in LANGUAGES]
    retval = [wagtail_lang for wagtail_lang in enabled_wagtail_langs if wagtail_lang[0] in enabled_language_codes]
    return retval


WAGTAIL_I18N_ENABLED = True
WAGTAIL_CONTENT_LANGUAGES = lazy(lazy_wagtail_langs, list)()


# The handful of 'core' languages that most pages will be translated into.
def lazy_wagtail_core_langs():
    # Languages from the lazy_wagtail_langs() definition above.
    enabled_wagtail_core_langs = [
        ("en-US", "English (US)"),
        ("de", "German"),
        ("fr", "French"),
        ("es-ES", "Spanish (Spain)"),
        ("it", "Italian"),
    ]
    enabled_language_codes = [x[0] for x in LANGUAGES]
    retval = [wagtail_lang for wagtail_lang in enabled_wagtail_core_langs if wagtail_lang[0] in enabled_language_codes]
    return retval


# Don't automatically make a page for a non-default locale availble in the default locale
WAGTAILLOCALIZE_SYNC_LIVE_STATUS_ON_TRANSLATE = False  # note that WAGTAILLOCALIZE is correct without the _

# Settings for https://github.com/mozilla/wagtail-localize-smartling
WAGTAIL_LOCALIZE_SMARTLING = {
    # Required settings (get these from "Account settings" > "API" in the Smartling dashboard)
    "PROJECT_ID": config("WAGTAIL_LOCALIZE_SMARTLING_PROJECT_ID", default="setme"),
    "USER_IDENTIFIER": config("WAGTAIL_LOCALIZE_SMARTLING_USER_IDENTIFIER", default="setme"),
    "USER_SECRET": config("WAGTAIL_LOCALIZE_SMARTLING_USER_SECRET", default="setme"),
    # Optional settings and their default values
    "REQUIRED": config(
        "WAGTAIL_LOCALIZE_SMARTLING_ALWAYS_SEND",
        default="false",
        parser=bool,
    ),  # Set this to True to always send translations to Smartling
    "ENVIRONMENT": config(
        "WAGTAIL_LOCALIZE_SMARTLING_ENVIRONMENT",
        default="production",
        parser=ChoiceOf(str, ["production", "staging"]),
    ),  # Set this to "staging" to use Smartling's staging API
    "API_TIMEOUT_SECONDS": config(
        "WAGTAIL_LOCALIZE_SMARTLING_API_TIMEOUT_SECONDS",
        default="5",
        parser=float,
    ),  # Timeout in seconds for requests to the Smartling API
    "LOCALE_TO_SMARTLING_LOCALE": {
        "de": "de-DE",
        "fr": "fr-FR",
        "id": "id-ID",
        "it": "it-IT",
        "ja": "ja-JP",
        "nl": "nl-NL",
        "pl": "pl-PL",
        "ru": "ru-RU",
        "tr": "tr-TR",
    },
    "JOB_NAME_PREFIX": config(
        "WAGTAIL_LOCALIZE_JOB_NAME_PREFIX",
        default="www.firefox.com",
    ),
    "REFORMAT_LANGUAGE_CODES": False,  # don't force language codes into Django's all-lowercase pattern
    "VISUAL_CONTEXT_CALLBACK": "springfield.cms.wagtail_localize_smartling.callbacks.visual_context",
    "EXCLUDE_LOCALES": SMARTLING_EXCLUDED_LOCALES,
    "SEND_TO_SMARTLING_BY_DEFAULT": False,  # override a potential regression in w-l-s 0.13
}

WAGTAILDRAFTSHARING = {
    "ADMIN_MENU_POSITION": 9000,
    # MAX_TTL: 14 * 24 * 60 * 60
    # VERBOSE_NAME: "Internal Share"
    # VERBOSE_NAME_PLURAL: "Internal Shares"
    # MENU_ITEM_LABEL: "Create internal sharing link"
}


# Custom settings, not a core Wagtail ones, to scope out RichText options
WAGTAIL_RICHTEXT_FEATURES_FULL = [
    # https://docs.wagtail.org/en/stable/advanced_topics/customisation/page_editing_interface.html#limiting-features-in-a-rich-text-field
    # Order here is the order used in the editor UI
    "h2",
    "h3",
    "h4",
    "h5",
    "hr",
    "bold",
    "italic",
    "superscript",
    "subscript",
    "strikethrough",
    "code",
    "blockquote",
    "link",
    "document-link",
    "ol",
    "ul",
    "image",
    "fxa",
    "fx-logo",
]

WAGTAILIMAGES_IMAGE_MODEL = "cms.SpringfieldImage"

WAGTAILIMAGES_IMAGE_FORM_BASE = "springfield.cms.images.forms.SpringfieldImageForm"

WAGTAILIMAGES_EXTENSIONS = [
    "gif",
    "jpg",
    "jpeg",
    "png",
    "webp",
    "svg",
]

# Larger originals run a Prod pod out of memory while building renditions. Wagtail counts
# width × height × frames, so this also limits animated GIFs.
WAGTAILIMAGES_MAX_IMAGE_PIXELS = 20_000_000
# Building renditions costs ~31 bytes per pixel for a PNG, ~25 for a JPEG and ~52 for a still WebP
# (Pillow decodes WebP with extra buffers), so these caps peak no higher than a 20 MP PNG.
MAX_IMAGE_PIXELS_BY_FORMAT = {"jpeg": 25_000_000, "webp": 12_000_000}

WAGTAILIMAGES_FORMAT_CONVERSIONS = {
    "png": "webp",
    "jpg": "webp",
    "jpeg": "webp",
    "webp": "webp",
}

# The media library holds the videos that editors upload for the Video and Animation blocks.
WAGTAILMEDIA = {
    "MEDIA_FORM_BASE": "springfield.cms.media.forms.SpringfieldMediaForm",
    "VIDEO_EXTENSIONS": ["webm"],
}
WEBM_MAX_UPLOAD_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB


def _localize_dashboard_column_filter_options():
    alias_codes = sorted(FALLBACK_LOCALES.keys())
    non_alias_codes = sorted(code for code, _label in lazy_wagtail_langs() if code not in FALLBACK_LOCALES)
    return [
        ("alias", "Alias locales", alias_codes),
        ("non_alias", "Non-alias locales", non_alias_codes),
    ]


# Settings for wagtail-localize-dashboard
WAGTAIL_LOCALIZE_DASHBOARD_COLUMN_FILTER_OPTIONS = lazy(_localize_dashboard_column_filter_options, list)()
WAGTAIL_LOCALIZE_DASHBOARD_CORE_LANGUAGES = lazy(lazy_wagtail_core_langs, list)()
WAGTAIL_LOCALIZE_DASHBOARD_TRACKED_SNIPPETS = ["cms.PretranslatedPhrase"]

# Custom code in springfield.cms.models.base.AbstractSpringfieldCMSPage limits what page
# models can be added as a child page.
#
# This means we can control when a page is available for use in the CMS, versus
# simply being in the codebase. Also, note that removing a particular page class
# from this allowlist will not break existing pages that are of that class, but
# will stop anyone adding a _new_ one.
#
# NB: EVERY TIME you add a new Wagtail Page subclass to the CMS, you must enable
# it here if you want it to be selectable as a new child page in Production

_allowed_page_models = [
    "cms.SimpleRichTextPage",
    "cms.StructuralPage",
    "cms.FreeFormPage2026",
    "cms.WhatsNewIndexPage",
    "cms.WhatsNewPage2026",
    "cms.SmartWindowPage",
    "cms.SmartWindowExplainerPage",
    "cms.ArticleIndexPage",
    "cms.ArticleDetailPage",
    "cms.ArticleThemePage",
    "cms.HomePage",
    "cms.DownloadIndexPage",
    "cms.DownloadPage",
    "cms.ThanksPage",
    "blog.BlogIndexPage",
    "blog.BlogArticlePage",
    "blog.BlogTopicPage",
    "cms.RoadmapPage",
    "cms.ContactPage",
    "cms.ReferralHubPage",
    "cms.ReferralGetFirefoxPage",
    "cms.ShareFirefoxPage",
    "cms.SmartLinkIndexPage",
    "cms.SmartLinkPage",
]

if DEV is True:
    CMS_ALLOWED_PAGE_MODELS = ["__all__"]
else:
    CMS_ALLOWED_PAGE_MODELS = _allowed_page_models


# Our use of django-waffle relies on the following 2 settings to be set this way so that if a switch
# doesn't exist, we get `None` back from `switch_is_active`.
WAFFLE_SWITCH_DEFAULT = None
WAFFLE_CREATE_MISSING_SWITCHES = False

if config("ENABLE_WAGTAIL_STYLEGUIDE", parser=bool, default="False"):
    # Useful when customising the Wagtail admin
    # when enabled, will be visible on cms-admin/styleguide
    INSTALLED_APPS.append("wagtail.contrib.styleguide")

if config("ENABLE_DJANGO_PATTERN_LIBRARY", parser=bool, default="False"):
    INSTALLED_APPS.append("pattern_library")
    X_FRAME_OPTIONS = "SAMEORIGIN"  # for django-pattern-library

# Django-silk for performance profiling
if ENABLE_DJANGO_SILK := config("ENABLE_DJANGO_SILK", default="False", parser=bool):
    print("Django-Silk profiling enabled - go to http://localhost:8000/silk/ to view metrics")
    INSTALLED_APPS.append("silk")
    MIDDLEWARE.insert(0, "silk.middleware.SilkyMiddleware")
    SUPPORTED_NONLOCALES.append("silk")
    SILKY_PYTHON_PROFILER = config("SILKY_PYTHON_PROFILER", default="False", parser=bool)

# Contact Page
# On PROD, only certain paths are allowed to send POST requests
# This needs to be in sync with Fastly WAF configuration
CONTACT_PAGE_ALLOWED_PATHS = [
    r"/enterprise/contact/$",
    r"/enterprise/contact/[a-zA-Z0-9\-]+/$",
    r"/landing/[a-zA-Z0-9\-]+/contact/$",
]
