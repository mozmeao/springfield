# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from springfield.cms.fixtures.base_fixtures import get_flare_pages_docs_page, get_or_create_page
from springfield.cms.fixtures.block_factories import media_content, rich_text, section
from springfield.cms.models import SmartLinkIndexPage, SmartLinkPage
from springfield.cms.routing.models import RoutingCondition, RoutingRule

DESKTOP_PLATFORMS = "windows, osx, linux"

# One rule: where to send a visitor, and the conditions they must meet to go there. Each
# condition is (signal, operator, expected value).
RuleSpec = tuple[SmartLinkPage, list[tuple[str, str, str]]]


def get_smart_link_index_page() -> SmartLinkIndexPage:
    page = get_or_create_page(
        SmartLinkIndexPage,
        slug="test-smart-link-index-page",
        parent=get_flare_pages_docs_page(),
        defaults={"title": "Smart Link Index"},
    )
    page.save_revision().publish()
    return page


def get_outcome_page(parent: SmartLinkPage, slug: str, title: str, destination: str = "", content: list | None = None) -> SmartLinkPage:
    page = get_or_create_page(SmartLinkPage, slug=slug, parent=parent, defaults={"title": title})
    page.destination = destination
    page.content = content or []
    page.save_revision().publish()
    return page


def set_rules(page: SmartLinkPage, rules: list[RuleSpec]) -> None:
    """Replace ``page``'s rules with ``rules``, so re-running the fixture does not stack them up.

    ``rules`` is in priority order.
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


def get_instructions_section(block_id: str, heading_text: str, subheading_text: str, instructions_html: str) -> dict:
    """A section whose body is one paragraph.

    ``SectionBlock`` takes prose only through ``media_content``, which is used here with no
    media.
    """
    return section(
        block_id,
        heading_text,
        subheading_text=subheading_text,
        content_blocks=[
            media_content(
                f"{block_id[:-1]}2",
                heading_text="",
                subheading_text="",
                body_blocks=[rich_text(f"{block_id[:-1]}3", instructions_html)],
                media=[],
            )
        ],
    )


def get_fallback_content() -> list:
    return [
        get_instructions_section(
            "smartlink-fallback-0000-0000-000000000001",
            "Your saved passwords",
            "Firefox keeps the passwords you save in one place, on your device and behind your device's own lock.",
            "<p>In Firefox for desktop, open the application menu and choose <b>Passwords</b>. "
            "In Firefox for Android and iOS, open the menu, then <b>Settings</b>, then <b>Passwords</b>.</p>",
        )
    ]


def get_desktop_outcome_content() -> list:
    return [
        get_instructions_section(
            "smartlink-desktop-00000-0000-000000000001",
            "Opening your password settings",
            "Firefox is opening Privacy & Security settings, where your saved passwords live.",
            "<p>If nothing opens, you can get there yourself: open the application menu and choose <b>Passwords</b>.</p>",
        )
    ]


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
    page.content = get_fallback_content()
    page.save_revision().publish()

    desktop = get_outcome_page(
        page,
        "desktop",
        "Saved passwords on desktop",
        destination="passwords-desktop",
        content=get_desktop_outcome_content(),
    )

    set_rules(page, [(desktop, [("platform", "in", DESKTOP_PLATFORMS), ("is_firefox", "is", "true")])])

    # The rules reach an editor only through a revision saved after they exist. Reload first:
    # set_rules() wrote past this instance's cluster, so a revision saved from it would be empty.
    page = SmartLinkPage.objects.get(pk=page.pk)
    page.save_revision().publish()
    return page


def get_smart_link_pages() -> dict:
    return {"passwords": get_passwords_smart_link()}
