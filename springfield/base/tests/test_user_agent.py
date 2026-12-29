# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Tests for reading the platform and browser from a User-Agent header."""

import pytest

from springfield.base.user_agent import get_platform, is_firefox
from springfield.cms.routing.signals import registry

USER_AGENTS = {
    "firefox_windows": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:142.0) Gecko/20100101 Firefox/142.0",
    "firefox_mac": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:142.0) Gecko/20100101 Firefox/142.0",
    "firefox_linux": "Mozilla/5.0 (X11; Linux x86_64; rv:142.0) Gecko/20100101 Firefox/142.0",
    "firefox_chromeos": "Mozilla/5.0 (X11; CrOS x86_64 14541.0.0; rv:142.0) Gecko/20100101 Firefox/142.0",
    "firefox_freebsd": "Mozilla/5.0 (X11; FreeBSD amd64; rv:142.0) Gecko/20100101 Firefox/142.0",
    "firefox_android": "Mozilla/5.0 (Android 14; Mobile; rv:142.0) Gecko/142.0 Firefox/142.0",
    "firefox_ios": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) FxiOS/127.0 Mobile/15E148 Safari/605.1.15"
    ),
    "chrome_windows": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36",
    "chrome_android": ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Mobile Safari/537.36"),
    "safari_ios": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
    ),
    "seamonkey": "Mozilla/5.0 (Windows NT 10.0; WOW64; rv:60.0) Gecko/20100101 Firefox/60.0 SeaMonkey/2.53.1",
    "missing": "",
}


@pytest.mark.parametrize(
    ("browser", "platform"),
    (
        ("firefox_windows", "windows"),
        ("firefox_mac", "osx"),
        ("firefox_linux", "linux"),
        ("firefox_chromeos", "linux"),
        ("firefox_freebsd", "other"),
        ("firefox_android", "android"),
        ("firefox_ios", "ios"),
        ("chrome_windows", "windows"),
        ("chrome_android", "android"),
        ("safari_ios", "ios"),
        ("missing", "other"),
    ),
)
def test_get_platform(browser, platform):
    assert get_platform(USER_AGENTS[browser]) == platform


def test_every_platform_the_registry_declares_is_detected_and_nothing_else():
    registered = {enum_value.value for enum_value in registry.get("platform").enum_values}
    detected = {get_platform(user_agent) for user_agent in USER_AGENTS.values()}
    assert detected == registered


@pytest.mark.parametrize(
    ("browser", "firefox"),
    (
        ("firefox_windows", True),
        ("firefox_android", True),
        ("firefox_ios", True),
        ("chrome_windows", False),
        ("safari_ios", False),
        ("seamonkey", False),
        ("missing", False),
    ),
)
def test_is_firefox(browser, firefox):
    assert is_firefox(USER_AGENTS[browser]) is firefox
