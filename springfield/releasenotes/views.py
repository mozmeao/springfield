# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
import re
from copy import copy
from operator import attrgetter

from django.conf import settings
from django.db.models import IntegerField, Value
from django.db.models.functions import Cast, Replace
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.urls import NoReverseMatch
from django.views.decorators.http import require_safe

from lib import l10n_utils
from springfield.base.urlresolvers import reverse
from springfield.firefox.firefox_details import firefox_desktop
from springfield.firefox.templatetags.helpers import android_builds, ios_builds
from springfield.releasenotes.models import (
    LONG_RN_CACHE_TIMEOUT,
    ProductRelease,
    get_latest_release,
    get_latest_release_or_404,
    get_release,
    get_release_or_404,
    get_releases_or_404,
)
from springfield.releasenotes.utils import memoize

SUPPORT_URLS = {
    "Firefox for Android": "https://support.mozilla.org/products/mobile",
    "Firefox for iOS": "https://support.mozilla.org/products/ios",
    "Firefox": "https://support.mozilla.org/products/firefox",
}


def release_notes_template(channel, product, version=None):
    channel = channel or "release"
    version = version or 0

    if product == "Firefox" and channel == "Aurora" and version >= 35:
        return "firefox/releases/dev-browser-notes.html"

    dir = "firefox"

    return f"{dir}/releases/{channel.lower()}-notes.html"


def equivalent_release_url(release):
    equivalent_release = release.equivalent_android_release() or release.equivalent_desktop_release()
    if equivalent_release:
        return equivalent_release.get_absolute_url()


def get_download_url(release):
    if release.product == "Firefox for Android":
        return android_builds(release.channel)[0]["download_link"]
    elif release.product == "Firefox for iOS":
        return ios_builds(release.channel)[0]["download_link"]
    else:
        if release.channel == "Aurora":
            return reverse("firefox.channel.desktop", fragment="developer")
        elif release.channel == "Beta":
            return reverse("firefox.channel.desktop", fragment="beta")
        else:
            return reverse("firefox")


def show_android_sys_req(version):
    if version:
        match = re.match(r"\d{1,3}", version)
        if match:
            num_version = int(match.group(0))
            return num_version >= 46

    return False


def check_url(product, version):
    if product == "Firefox for Android":
        # System requirement pages for Android releases exist from 46.0 and upward.
        if show_android_sys_req(version):
            return reverse("firefox.android.system_requirements", args=[version])
        else:
            return settings.FIREFOX_MOBILE_SYSREQ_URL
    elif product == "Firefox for iOS":
        return reverse("firefox.ios.system_requirements", args=[version])
    elif product == "Firefox Enterprise":
        return reverse("firefox.enterprise.system_requirements", args=[version])
    else:
        return reverse("firefox.system_requirements", args=[version])


def get_adjacent_major_releases(release):
    """
    Get previous and next major release URLs for pagination.
    Only shown on X.0 major releases within the same product.
    Only applies to Release and ESR channels.
    iOS releases are excluded from pagination.

    For ESR: queries DB since versions skip (e.g., 115→128).
    For Release: uses arithmetic (current_major ± 1).
    """

    # Only show pagination for Release and ESR channels
    if release.channel not in ("Release", "ESR"):
        return {"previous": None, "next": None}

    # Don't show pagination for iOS releases
    if release.product == "Firefox for iOS":
        return {"previous": None, "next": None}

    # Only show pagination for major releases (X.0 or X.0esr), not minor versions
    is_major = release.version.endswith(".0") or release.version.endswith(".0esr")
    if not is_major:
        return {"previous": None, "next": None}

    current_major = release.major_version_int
    product = release.product
    channel = release.channel

    result = {"previous": None, "next": None}

    if channel == "ESR":
        # ESR versions skip (e.g., 115, 128), so query DB for adjacent majors
        # Annotate with major version integer for efficient DB-level filtering/ordering
        base_qs = (
            ProductRelease.objects.filter(
                product=product,
                channel="ESR",
                version__regex=r"^\d+\.0esr$",
                is_public=True,
            )
            .annotate(major_int=Cast(Replace("version", Value(".0esr"), Value("")), IntegerField()))
            .only("version", "product", "channel")
        )

        # Get previous release (largest major version less than current)
        prev_release = base_qs.filter(major_int__lt=current_major).order_by("-major_int").first()
        if prev_release:
            result["previous"] = {
                "url": prev_release.get_absolute_url(),
                "version": prev_release.version,
            }

        # Get next release (smallest major version greater than current)
        next_release = base_qs.filter(major_int__gt=current_major).order_by("major_int").first()
        if next_release:
            result["next"] = {
                "url": next_release.get_absolute_url(),
                "version": next_release.version,
            }
    else:
        # Release channel: use simple arithmetic
        if current_major > 1:
            prev_version = f"{current_major - 1}.0"
            prev_release = get_release(product, prev_version, channel)
            if prev_release:
                result["previous"] = {
                    "url": prev_release.get_absolute_url(),
                    "version": prev_release.version,
                }

        next_version = f"{current_major + 1}.0"
        next_release = get_release(product, next_version, channel)
        if next_release:
            result["next"] = {
                "url": next_release.get_absolute_url(),
                "version": next_release.version,
            }

    return result


def has_enterprise_notes():
    """Whether at least one Firefox Enterprise release is live.

    The Enterprise sub-navigation link points at the latest Enterprise release,
    which 404s until one is published, so the link is only shown once this is true.
    Firefox Enterprise ships on the Release channel only.
    """
    return get_latest_release("Firefox Enterprise", "release") is not None


@require_safe
def release_notes(request, version, product="Firefox"):
    if not version:
        raise Http404

    # Show a "coming soon" page for any unpublished Firefox releases
    include_drafts = product in ["Firefox", "Firefox Enterprise", "Firefox for Android", "Firefox for iOS"]

    try:
        release = get_release_or_404(version, product, include_drafts)
    except Http404:
        release = get_release_or_404(version + "beta", product, include_drafts)
        return HttpResponseRedirect(release.get_absolute_url())

    # add MDN link to all non-iOS (bug 1553566) and non-Enterprise releases
    # avoid adding duplicate notes
    release_notes = copy(release.get_notes())
    if release.product not in ("Firefox for iOS", "Firefox Enterprise"):
        release_notes.insert(
            0,
            {
                "id": "mdn",
                "is_public": True,
                "tag": "Developer",
                "sort_num": 1,
                "note": f'<a class="mdn-icon" rel="external" '
                f'href="https://developer.mozilla.org/docs/Mozilla/Firefox/Releases/'
                f'{release.major_version}">Developer Information</a>',
            },
        )

    pagination = get_adjacent_major_releases(release)

    return l10n_utils.render(
        request,
        release_notes_template(release.channel, product, int(release.major_version)),
        {
            "version": version,
            "download_url": get_download_url(release),
            "support_url": SUPPORT_URLS.get(product, "https://support.mozilla.org/"),
            "check_url": check_url(product, version),
            "release": release,
            "release_notes": release_notes,
            "equivalent_release_url": equivalent_release_url(release),
            "pagination": pagination,
            "has_enterprise_notes": has_enterprise_notes(),
        },
    )


@require_safe
def system_requirements(request, version, product="Firefox"):
    release = get_release_or_404(version, product)
    dir = "firefox"
    return l10n_utils.render(request, f"{dir}/releases/system_requirements.html", {"release": release, "version": version})


def latest_release(product="firefox", platform=None, channel=None):
    if not platform:
        platform = "desktop"
    elif platform == "android":
        product = "firefox for android"
    elif platform == "ios":
        product = "firefox for ios"

    if not channel:
        channel = "release"
    elif channel in ["developer", "earlybird"]:
        channel = "beta"
    elif channel == "organizations":
        channel = "esr"

    return get_latest_release_or_404(product, channel)


@require_safe
def latest_notes(request, product="firefox", platform=None, channel=None):
    release = latest_release(product, platform, channel)
    url = release.get_absolute_url()
    if request.META.get("QUERY_STRING"):
        url = f"{url}?{request.META['QUERY_STRING']}"
    return HttpResponseRedirect(url)


@require_safe
def latest_sysreq(request, product="firefox", platform=None, channel=None):
    release = latest_release(product, platform, channel)
    url = release.get_sysreq_url()
    if request.META.get("QUERY_STRING"):
        url = f"{url}?{request.META['QUERY_STRING']}"
    return HttpResponseRedirect(url)


@memoize(LONG_RN_CACHE_TIMEOUT)
def get_esr_release_versions() -> set[str]:
    """Return public Firefox ESR versions reachable through the notes URL."""
    # The notes view looks up a version across channels, including drafts.
    # An earlier match takes the URL even if a public ESR record exists.
    earlier_channels = ProductRelease.CHANNELS[: ProductRelease.CHANNELS.index("ESR")]
    earlier_versions = (
        ProductRelease.objects.get_queryset(include_drafts=True).filter(product="Firefox", channel__in=earlier_channels).values("version")
    )
    return set(
        ProductRelease.objects.filter(product="Firefox", channel="ESR", is_public=True)
        .exclude(version__in=earlier_versions)
        .values_list("version", flat=True)
    )


@memoize(LONG_RN_CACHE_TIMEOUT)
def get_release_channel_versions():
    """Return the set of all historical Firefox Release-channel versions.

    Needed alongside get_esr_release_versions() to tell a genuine
    channel collision (the same version string shipped separately on both
    Release and ESR) apart from an ordinary ESR-only release:
    firefox_history_stability_releases mixes Release and ESR point releases
    together with no channel marker, so membership there alone can't
    distinguish the two.
    """
    return set(
        ProductRelease.objects.filter(product="Firefox", channel="Release", is_public=True).values_list("version", flat=True),
    )


def normalize_esr_version(version: str) -> str:
    """Return a comparison key for matching ESR notes to stability releases."""
    number = version.removesuffix("esr")
    # The 115.1esr and 115.1.0 records share the same notes and creation time.
    return "115.1.0" if number == "115.1" else number


def has_valid_version_shape(version: str) -> bool:
    """Skip malformed notes such as 128.8..1 before sorting the release index."""
    return re.fullmatch(r"\d+(?:\.\d+){1,3}(?:esr)?", version) is not None


def get_version_sort_key(version: str) -> tuple[tuple[int, ...], str]:
    return tuple(int(segment) for segment in version.removesuffix("esr").split(".")), version


@require_safe
def releases_index(request: HttpRequest, product: str) -> HttpResponse:
    releases = {}
    major_releases = {}
    minor_releases = {}
    release_versions = set()
    esr_versions = {}

    if product == "Firefox":
        major_releases = firefox_desktop.firefox_history_major_releases
        minor_releases = firefox_desktop.firefox_history_stability_releases
        release_versions = get_release_channel_versions()

        # Keep the actual notes version for the URL. A shared URL resolves to
        # Release first, so prefer a separate ESR URL whenever one exists.
        for version in sorted(get_esr_release_versions(), key=lambda version: (version in release_versions, version.endswith("esr"), version)):
            if version not in major_releases and has_valid_version_shape(version):
                esr_versions.setdefault(normalize_esr_version(version), version)

    release_points = [
        version
        for version in minor_releases
        if version not in major_releases
        and has_valid_version_shape(version)
        and (version in release_versions or normalize_esr_version(version) not in esr_versions)
    ]

    for release in major_releases:
        major_version = float(re.findall(r"^\d+\.\d+", release)[0])
        # The version numbering scheme of Firefox changes sometimes. The second
        # number has not been used since Firefox 4, then reintroduced with
        # Firefox ESR 24 (Bug 870540). On this index page, 24.1.x should be
        # fallen under 24.0. This pattern is a tricky part.
        # The outlier is 33.1 which is in major_releases for some reason.
        prefix = f"{major_version:.0f}." if major_version > 4 and release not in ["33.0", "33.1"] else f"{major_version:.1f}."
        releases[major_version] = {
            "major": release,
            "minor": sorted((version for version in release_points if version.lstrip("0").startswith(prefix)), key=get_version_sort_key),
            "minor_esr": sorted((version for version in esr_versions.values() if version.lstrip("0").startswith(prefix)), key=get_version_sort_key),
        }

    return l10n_utils.render(request, f"{product.lower()}/releases/index.html", {"releases": sorted(releases.items(), reverse=True)})


@require_safe
def nightly_feed(request):
    """Serve an Atom feed with the latest changes in Firefox Nightly"""
    notes = {}
    releases = get_releases_or_404("firefox", "nightly", 5)

    for release in releases:
        try:
            link = reverse("firefox.desktop.releasenotes", args=(release.version, "release"))
        except NoReverseMatch:
            continue

        for note in release.get_notes():
            if note.id in notes:
                continue

            if note.is_public and note.tag:
                note.link = f"{link}#note-{note.id}"
                note.version = release.version
                notes[note.id] = note

    # Sort by date in descending order
    notes = sorted(notes.values(), key=attrgetter("modified"), reverse=True)

    return l10n_utils.render(request, "firefox/releases/nightly-feed.xml", {"notes": notes}, content_type="application/atom+xml")
