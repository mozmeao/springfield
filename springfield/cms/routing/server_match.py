# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Rule matching on the server, for organic pages.

A surface may match a signal only where its response can carry a per-visitor decision:
either the CDN cache key includes that signal, or the response is not cached at all.
Anything else is matched in the browser.
"""

from django.conf import settings
from django.shortcuts import redirect

from springfield.base.geo import get_country_from_request
from springfield.base.user_agent import get_platform, is_firefox
from springfield.cms.routing.resolver import url_in_requested_locale, usable_rules, with_visitor_query
from springfield.cms.routing.signals import OPERATORS, ValueType, registry


def _read_from_user_agent(read):
    """Wrap a User-Agent reader so it takes the request, as every signal reader does."""

    def read_request(request):
        return read(request.headers.get("user-agent", ""))

    return read_request


# What the server can read, with its reader. The admin dropdown and save guard use this too.
SERVER_SIGNALS = {
    "country": get_country_from_request,
    "platform": _read_from_user_agent(get_platform),
    "is_firefox": _read_from_user_agent(is_firefox),
}

# What a surface whose responses are CDN-cached may match on. The cache key carries the
# country and nothing else, so widening this would serve one visitor's decision to another.
CDN_CACHEABLE_SERVER_SIGNALS = frozenset({"country"})

# Operators that order two values rather than compare them for equality. Every signal the
# server reads is a string or a boolean, so a rule using one can never match here. Add
# ordering along with the first ordered signal the server can read, not ahead of one.
_ORDERED_OPERATORS = ("lt", "lte", "gt", "gte")
_TRUE_LITERALS = ("true", "1")


def _as_boolean(value):
    return value if isinstance(value, bool) else str(value).strip().lower() in _TRUE_LITERALS


def _values_equal(value_type, value, expected):
    """Whether the two are equal for this value type.

    A boolean signal reads as a ``bool`` while its expected value is stored as text, so
    the two are compared as booleans rather than as strings.
    """
    if value_type is ValueType.BOOLEAN:
        return _as_boolean(value) == _as_boolean(expected)
    return str(value) == str(expected)


def condition_matches(condition, value):
    """Whether one condition holds for ``value``. An unknown value never matches, negated or not."""
    if value is None:
        return False
    operator = OPERATORS.get(condition.operator)
    if operator is None or operator.value in _ORDERED_OPERATORS:
        return False
    value_type = registry.get(condition.signal).value_type
    matched = any(_values_equal(value_type, value, expected) for expected in condition.expected_values())
    return not matched if operator.negated else matched


def get_allowed_server_signals(page):
    """The signals ``page``'s surface may match on the server.

    Falls back to the CDN-cacheable set, so a surface can only widen it deliberately, and
    intersects with what the server can read, so widening it with a browser-only signal
    skips the rule rather than erroring on it.
    """
    declared = getattr(page, "get_routing_server_signals", None)
    declared = declared() if callable(declared) else CDN_CACHEABLE_SERVER_SIGNALS
    return set(declared) & set(SERVER_SIGNALS)


def matched_target(page, request):
    """The target of the first rule whose conditions all match on the server, else ``None``.

    Match-all rules and rules on a signal this surface can't match are skipped. Saving either
    is blocked on organic pages; this covers the ORM/API path.
    """
    allowed = get_allowed_server_signals(page)
    values = {}

    def read(signal):
        if signal not in values:
            values[signal] = SERVER_SIGNALS[signal](request)
        return values[signal]

    for rule, target in usable_rules(page):
        conditions = rule.conditions.all()
        if rule.match_all or any(condition.signal not in allowed for condition in conditions):
            continue
        if all(condition_matches(condition, read(condition.signal)) for condition in conditions):
            return target
    return None


def redirect_to_target(request, target):
    """A 302 to ``target`` in the requested locale, keeping the visitor's attribution.

    No loop-breaker: the target is never canonical, so it can't route again. The response
    states its own cache lifetime because it freezes the target and the pause state.
    """
    response = redirect(with_visitor_query(url_in_requested_locale(target, request), request))
    response["Cache-Control"] = f"max-age={settings.ROUTING_RESOLVER_CACHE_SECONDS}"
    return response
