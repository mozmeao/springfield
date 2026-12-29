# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Tests for matching rules on the server."""

from unittest.mock import patch

from django.test import RequestFactory, override_settings

import pytest
from wagtail.models import PageViewRestriction

from springfield.base.tests.test_user_agent import USER_AGENTS
from springfield.cms.routing import server_match
from springfield.cms.routing.models import RoutingCondition, RoutingRule
from springfield.cms.routing.server_match import (
    CDN_CACHEABLE_SERVER_SIGNALS,
    SERVER_SIGNALS,
    condition_matches,
    get_allowed_server_signals,
    matched_target,
)
from springfield.cms.tests.factories import WhatsNewPage2026Factory

rf = RequestFactory()


def build_routing_condition(signal, operator, expected_value):
    return RoutingCondition(signal=signal, operator=operator, expected_value=expected_value)


def country_condition(operator, expected_value):
    return build_routing_condition("country", operator, expected_value)


# ---------------------------------------------------------------------------
# One condition against one value. Unknown (None) never matches, negated operators included.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("operator", "expected_value", "value", "matches"),
    (
        ("is", "CN", "CN", True),
        ("is", "CN", "US", False),
        ("is", "CN", None, False),
        ("is_not", "CN", "US", True),
        ("is_not", "CN", "CN", False),
        ("is_not", "CN", None, False),
        ("in", "CN, HK\nMO", "HK", True),
        ("in", "CN, HK\nMO", "MO", True),
        ("in", "CN, HK\nMO", "TW", False),
        ("in", "CN, HK\nMO", None, False),
        ("not_in", "CN", "US", True),
        ("not_in", "CN", "CN", False),
        ("not_in", "CN", None, False),
    ),
)
def test_condition_matches(operator, expected_value, value, matches):
    assert condition_matches(country_condition(operator, expected_value), value) is matches


def test_matching_is_exact_case_included():
    assert condition_matches(country_condition("is", "CN"), "cn") is False


def test_an_unknown_operator_never_matches():
    assert condition_matches(country_condition("nonsense", "CN"), "CN") is False


def test_an_ordered_operator_never_matches():
    """Ordering needs a version or a number, and the server reads neither."""
    assert condition_matches(country_condition("gt", "CN"), "CN") is False


# ---------------------------------------------------------------------------
# Value types beyond strings: booleans.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("operator", "expected_value", "value", "matches"),
    (
        ("is", "true", True, True),
        ("is", "true", False, False),
        ("is", "1", True, True),
        ("is", "false", False, True),
        ("is_not", "true", False, True),
        ("is_not", "true", True, False),
    ),
)
def test_a_boolean_condition(operator, expected_value, value, matches):
    assert condition_matches(build_routing_condition("is_firefox", operator, expected_value), value) is matches


# ---------------------------------------------------------------------------
# Which signals the server can read, and which a surface may use.
# ---------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("signal", "browser", "value"),
    (
        ("platform", "firefox_android", "android"),
        ("platform", "missing", "other"),
        ("is_firefox", "firefox_windows", True),
        ("is_firefox", "chrome_windows", False),
    ),
)
def test_a_user_agent_signal_is_read_from_the_request(signal, browser, value):
    request = rf.get("/", HTTP_USER_AGENT=USER_AGENTS[browser])
    assert SERVER_SIGNALS[signal](request) == value


def test_a_cdn_cached_surface_may_only_match_the_country():
    assert CDN_CACHEABLE_SERVER_SIGNALS == {"country"}
    assert CDN_CACHEABLE_SERVER_SIGNALS < set(SERVER_SIGNALS)


def test_the_cdn_cacheable_set_cannot_be_widened_in_place():
    """Every surface that doesn't override shares this object, so a surface extending it
    with .add() would let CDN-cached pages match signals the cache key doesn't carry.
    """
    with pytest.raises(AttributeError):
        CDN_CACHEABLE_SERVER_SIGNALS.add("platform")


def test_a_surface_that_declares_no_signals_gets_the_cdn_cacheable_set():
    assert get_allowed_server_signals(object()) == CDN_CACHEABLE_SERVER_SIGNALS


def test_a_surface_may_declare_a_wider_set():
    class NeverCachedPage:
        @classmethod
        def get_routing_server_signals(cls):
            return set(SERVER_SIGNALS)

    assert get_allowed_server_signals(NeverCachedPage) == set(SERVER_SIGNALS)


def test_a_declared_signal_the_server_cannot_read_is_left_out():
    """Otherwise reading it would raise, 500-ing every request to that page."""

    class WidenedTooFarPage:
        @classmethod
        def get_routing_server_signals(cls):
            return {"country", "locale"}

    assert get_allowed_server_signals(WidenedTooFarPage) == {"country"}


@pytest.mark.django_db
@override_settings(DEV=False)
def test_a_country_header_the_cdn_could_not_resolve_is_unknown():
    request = rf.get("/", HTTP_CF_IPCOUNTRY="**")
    value = SERVER_SIGNALS["country"](request)
    assert value is None
    assert condition_matches(country_condition("is_not", "CN"), value) is False


# ---------------------------------------------------------------------------
# Rules on a page, in order. The page's trigger plays no part here.
# ---------------------------------------------------------------------------


def create_country_rule(page, target, operator, expected_value, sort_order):
    rule = RoutingRule.objects.create(page=page, target=target, sort_order=sort_order)
    RoutingCondition.objects.create(rule=rule, signal="country", operator=operator, expected_value=expected_value)
    return rule


def request_from(country):
    return rf.get("/", HTTP_CF_IPCOUNTRY=country)


@pytest.fixture
def country_rules(translated_wnp):
    """Two country rules after the fixture's platform rule, which the server cannot read."""
    wnp = translated_wnp
    second = WhatsNewPage2026Factory(parent=wnp.canonical, slug="145-c", version="145", live=True)
    create_country_rule(wnp.canonical, wnp.variant, "in", "CN, HK", sort_order=1)
    create_country_rule(wnp.canonical, second, "is", "CN", sort_order=2)
    wnp.second = second
    return wnp


def refetched(page):
    return type(page).objects.get(pk=page.pk)


def test_the_first_matching_rule_wins(country_rules):
    assert matched_target(refetched(country_rules.canonical), request_from("CN")).pk == country_rules.variant.pk


@override_settings(DEV=False)
def test_no_rule_matches(country_rules):
    assert matched_target(refetched(country_rules.canonical), request_from("US")) is None
    assert matched_target(refetched(country_rules.canonical), rf.get("/")) is None


def test_a_rule_on_a_signal_this_surface_may_not_match_is_skipped(translated_wnp):
    # The fixture's only rule checks platform, which a CDN-cached surface may not match.
    RoutingCondition.objects.create(rule=translated_wnp.rule, signal="country", operator="is", expected_value="CN", sort_order=1)
    assert matched_target(refetched(translated_wnp.canonical), request_from("CN")) is None


def test_a_rule_on_a_signal_this_surface_may_match_is_used(translated_wnp):
    page = refetched(translated_wnp.canonical)
    request = rf.get("/", HTTP_USER_AGENT=USER_AGENTS["firefox_windows"])
    with patch.object(type(page), "get_routing_server_signals", classmethod(lambda cls: set(SERVER_SIGNALS))):
        assert matched_target(page, request).pk == translated_wnp.variant.pk


def test_a_match_all_rule_is_skipped(translated_wnp):
    RoutingRule.objects.create(page=translated_wnp.canonical, target=translated_wnp.variant, match_all=True)
    assert matched_target(refetched(translated_wnp.canonical), request_from("CN")) is None


def test_a_rule_with_an_unpublished_target_is_never_matched(country_rules):
    country_rules.variant.unpublish()
    assert matched_target(refetched(country_rules.canonical), request_from("CN")).pk == country_rules.second.pk


def test_a_rule_whose_target_has_no_version_in_this_language_is_never_matched(country_rules):
    # The second target exists only in English; the first resolves to its German version.
    create_country_rule(country_rules.de_canonical, country_rules.second, "is", "CN", sort_order=1)
    assert matched_target(refetched(country_rules.de_canonical), request_from("CN")) is None
    create_country_rule(country_rules.de_canonical, country_rules.variant, "is", "CN", sort_order=2)
    assert matched_target(refetched(country_rules.de_canonical), request_from("CN")).pk == country_rules.de_variant.pk


def test_each_signal_is_read_once_per_request(country_rules):
    reads = []

    def reader(request):
        reads.append(request)
        return "US"

    with patch.dict(server_match.SERVER_SIGNALS, {"country": reader}):
        assert matched_target(refetched(country_rules.canonical), request_from("US")) is None
    assert len(reads) == 1


def test_a_rule_with_a_restricted_target_is_never_matched(country_rules):
    PageViewRestriction.objects.create(page=country_rules.variant, restriction_type=PageViewRestriction.LOGIN)
    assert matched_target(refetched(country_rules.canonical), request_from("CN")).pk == country_rules.second.pk


def test_a_restricted_canonical_never_matches(country_rules):
    # Its variants inherit the restriction, so a cacheable redirect can't skip the never-cache serve.
    PageViewRestriction.objects.create(page=country_rules.canonical, restriction_type=PageViewRestriction.LOGIN)
    assert matched_target(refetched(country_rules.canonical), request_from("CN")) is None
