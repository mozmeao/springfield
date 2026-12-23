# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from springfield.cms.fixtures.base_fixtures import get_flare_pages_docs_page, get_or_create_page
from springfield.cms.models import SmartLinkIndexPage, SmartLinkPage
from springfield.cms.routing.models import RoutingCondition, RoutingRule

DESKTOP_PLATFORMS = "windows, osx, linux"


def get_smart_link_index_page() -> SmartLinkIndexPage:
    page = get_or_create_page(
        SmartLinkIndexPage,
        slug="test-smart-link-index-page",
        parent=get_flare_pages_docs_page(),
        defaults={"title": "Smart Link Index"},
    )
    page.save_revision().publish()
    return page


def get_outcome_page(parent, slug, title, destination="") -> SmartLinkPage:
    page = get_or_create_page(SmartLinkPage, slug=slug, parent=parent, defaults={"title": title})
    page.destination = destination
    page.save_revision().publish()
    return page


def set_rules(page, rules):
    """Replace ``page``'s rules with ``rules``, so re-running the fixture does not stack them up.

    Each rule is ``(target, [(signal, operator, expected value), ...])``, in priority order.
    """
    page.routing_rules.all().delete()
    for position, (target, conditions) in enumerate(rules):
        rule = RoutingRule.objects.create(page=page, target=target, sort_order=position)
        for condition_position, (signal, operator, expected_value) in enumerate(conditions):
            RoutingCondition.objects.create(
                rule=rule,
                signal=signal,
                operator=operator,
                expected_value=expected_value,
                sort_order=condition_position,
            )


def get_passwords_smart_link() -> SmartLinkPage:
    """A smart link to saved passwords, with one outcome for desktop Firefox.

    Everyone else, phones included, falls through to the smart link itself, which is the
    bridge.
    """
    index_page = get_smart_link_index_page()
    page = get_or_create_page(
        SmartLinkPage,
        slug="test-smart-link-passwords",
        parent=index_page,
        defaults={"title": "Your saved passwords"},
    )
    page.save_revision().publish()

    desktop = get_outcome_page(page, "desktop", "Saved passwords on desktop", destination="passwords-desktop")

    set_rules(page, [(desktop, [("platform", "in", DESKTOP_PLATFORMS), ("is_firefox", "is", "true")])])
    return page


def get_smart_link_pages() -> dict:
    return {"passwords": get_passwords_smart_link()}
