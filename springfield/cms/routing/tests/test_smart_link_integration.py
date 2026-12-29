# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Serve integration for SmartLinkPage, which resolves a click to a destination."""

from types import SimpleNamespace

from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.test import Client
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

import pytest
from bs4 import BeautifulSoup
from waffle.testutils import override_switch
from wagtail.models import Site

from springfield.base.tests.test_user_agent import USER_AGENTS
from springfield.cms.fixtures.base_fixtures import SHOW_TO_ALL, get_flare_docs_index_page
from springfield.cms.fixtures.block_factories import button, heading_value, show_to_value
from springfield.cms.fixtures.smart_link_fixtures import get_passwords_smart_link
from springfield.cms.models import SmartLinkPage
from springfield.cms.routing import destinations
from springfield.cms.routing.arming import OrganicArmingCondition
from springfield.cms.routing.destinations import UITourDestination
from springfield.cms.routing.dispatch import USER_ROUTING_SWITCH
from springfield.cms.routing.models import RoutingCondition, RoutingConfig, RoutingRule
from springfield.cms.routing.server_match import SERVER_SIGNALS
from springfield.cms.tests.factories import SmartLinkIndexPageFactory, SmartLinkPageFactory

pytestmark = [pytest.mark.django_db]

DESKTOP_DESTINATION = "passwords-desktop"
DESKTOP_ACTION = "openPreferences"
DESKTOP_ARGUMENT = "privacy"


@pytest.fixture
def smart_link(monkeypatch):
    """A published smart link with one outcome, for desktop Firefox.

    Everyone the rule misses falls through to the smart link itself, which is the bridge.
    """
    destination = UITourDestination(slug=DESKTOP_DESTINATION, label=_("Saved passwords"), action=DESKTOP_ACTION, argument=DESKTOP_ARGUMENT)
    monkeypatch.setattr(destinations, "DESTINATIONS", {destination.slug: destination})

    site = Site.objects.get(is_default_site=True)
    index = SmartLinkIndexPageFactory(parent=site.root_page, slug="go")
    link = SmartLinkPageFactory(parent=index, slug="passwords")
    desktop = SmartLinkPageFactory(parent=link, slug="desktop", destination=DESKTOP_DESTINATION)
    bridge = SmartLinkPageFactory(parent=link, slug="other-browser")

    create_rule(link, desktop, [("platform", "in", "windows, osx, linux"), ("is_firefox", "is", "true")], sort_order=0)
    return SimpleNamespace(index=index, link=link, desktop=desktop, bridge=bridge)


def create_rule(page: SmartLinkPage, target: SmartLinkPage, conditions: list[tuple[str, str, str]], sort_order: int = 0) -> RoutingRule:
    rule = RoutingRule.objects.create(page=page, target=target, sort_order=sort_order)
    for position, (signal, operator, expected_value) in enumerate(conditions):
        RoutingCondition.objects.create(rule=rule, signal=signal, operator=operator, expected_value=expected_value, sort_order=position)
    return rule


def get_link(client: Client, page: SmartLinkPage, browser: str) -> HttpResponse:
    return client.get(page.get_url(), HTTP_USER_AGENT=USER_AGENTS[browser])


# ---------------------------------------------------------------------------
# Adoption surface.
# ---------------------------------------------------------------------------


def test_a_smart_link_matches_on_the_server():
    assert isinstance(SmartLinkPage.get_routing_trigger(), OrganicArmingCondition)
    assert SmartLinkPage.routing_matches_on_server() is True


def test_a_smart_link_may_match_everything_the_server_can_read():
    assert SmartLinkPage.get_routing_server_signals() == set(SERVER_SIGNALS)


def test_every_shipped_destination_calls_a_uitour_function_that_exists():
    """A call Firefox does not offer is a dead end the visitor cannot see coming."""
    uitour_lib = (settings.ROOT_PATH / "media" / "js" / "base" / "uitour-lib.js").read_text()
    for destination in destinations.DESTINATIONS.values():
        assert f"Mozilla.UITour.{destination.action} = function" in uitour_lib, (
            f"{destination.slug!r} calls {destination.action!r}, which uitour-lib.js does not define"
        )


def test_only_a_smart_link_under_the_index_hosts_rules(smart_link):
    assert smart_link.link.is_routing_canonical() is True
    assert smart_link.desktop.is_routing_canonical() is False
    assert smart_link.desktop.is_routing_variant() is True


def test_no_smart_link_is_indexed_or_listed_in_the_sitemap(smart_link):
    assert smart_link.link.noindex is True
    assert smart_link.link.get_sitemap_urls() == []
    assert smart_link.desktop.get_sitemap_urls() == []
    assert smart_link.index.get_sitemap_urls() == []


# ---------------------------------------------------------------------------
# Resolving a click.
# ---------------------------------------------------------------------------


@override_switch(USER_ROUTING_SWITCH, active=True)
@pytest.mark.parametrize("browser", ("firefox_windows", "firefox_mac", "firefox_linux"))
def test_a_matched_visitor_is_sent_to_the_outcome_page(client, smart_link, browser):
    """No about: page is reachable by redirect, so desktop lands on the page that calls UITour."""
    response = get_link(client, smart_link.link, browser)
    assert response.status_code == 302
    assert response["Location"] == smart_link.desktop.get_url()


@override_switch(USER_ROUTING_SWITCH, active=True)
def test_an_outcome_page_carries_the_call_it_stands_for(client, smart_link):
    response = client.get(smart_link.desktop.get_url(), HTTP_USER_AGENT=USER_AGENTS["firefox_windows"])
    assert response.status_code == 200
    instruction = BeautifulSoup(response.content, "html.parser").select_one(".qa-smart-link-uitour")
    assert instruction["data-uitour-action"] == DESKTOP_ACTION
    assert instruction["data-uitour-argument"] == DESKTOP_ARGUMENT


@override_switch(USER_ROUTING_SWITCH, active=True)
def test_an_outcome_with_no_destination_carries_no_uitour_call(client, smart_link):
    response = client.get(smart_link.bridge.get_url(), HTTP_USER_AGENT=USER_AGENTS["firefox_windows"])
    assert response.status_code == 200
    assert BeautifulSoup(response.content, "html.parser").select_one(".qa-smart-link-uitour") is None


@override_switch(USER_ROUTING_SWITCH, active=True)
def test_the_smart_link_itself_carries_no_uitour_call_even_with_a_destination(client, smart_link):
    """The smart link itself is what an unmatched or paused visitor gets: it opens nothing."""
    smart_link.link.destination = DESKTOP_DESTINATION
    smart_link.link.save_revision().publish()
    response = get_link(client, smart_link.link, "chrome_windows")
    assert response.status_code == 200
    assert BeautifulSoup(response.content, "html.parser").select_one(".qa-smart-link-uitour") is None


@override_switch(USER_ROUTING_SWITCH, active=True)
@pytest.mark.parametrize("browser", ("chrome_windows", "safari_ios", "firefox_android", "firefox_ios", "missing"))
def test_a_visitor_no_rule_matches_gets_the_bridge(client, smart_link, browser):
    response = get_link(client, smart_link.link, browser)
    assert response.status_code == 200


@override_switch(USER_ROUTING_SWITCH, active=True)
def test_an_outcome_with_no_destination_is_served_as_a_page(client, smart_link):
    create_rule(smart_link.link, smart_link.bridge, [("platform", "is", "ios")], sort_order=1)
    response = get_link(client, smart_link.link, "safari_ios")
    assert response.status_code == 302
    assert response["Location"] == smart_link.bridge.get_url()


@override_switch(USER_ROUTING_SWITCH, active=True)
def test_a_withdrawn_destination_still_sends_the_visitor_to_the_outcome_page(client, smart_link, monkeypatch):
    monkeypatch.delitem(destinations.DESTINATIONS, DESKTOP_DESTINATION)
    response = get_link(client, smart_link.link, "firefox_windows")
    assert response.status_code == 302
    assert response["Location"] == smart_link.desktop.get_url()


# ---------------------------------------------------------------------------
# Caching, and the controls that stop a link routing.
# ---------------------------------------------------------------------------


@override_switch(USER_ROUTING_SWITCH, active=True)
@pytest.mark.parametrize("browser", ("firefox_windows", "chrome_windows"))
def test_no_response_may_be_cached(client, smart_link, browser):
    response = get_link(client, smart_link.link, browser)
    assert "no-store" in response["Cache-Control"]
    assert "private" in response["Cache-Control"]


@override_switch(USER_ROUTING_SWITCH, active=False)
def test_a_dark_switch_serves_the_bridge(client, smart_link):
    assert get_link(client, smart_link.link, "firefox_windows").status_code == 200


@override_switch(USER_ROUTING_SWITCH, active=True)
def test_a_paused_link_serves_the_bridge(client, smart_link):
    RoutingConfig.objects.create(page=smart_link.link, routing_paused=True)
    assert get_link(client, smart_link.link, "firefox_windows").status_code == 200


@override_switch(USER_ROUTING_SWITCH, active=True)
def test_an_unpublished_link_is_not_served(client, smart_link):
    url = smart_link.link.get_url()
    smart_link.link.unpublish()
    assert client.get(url, HTTP_USER_AGENT=USER_AGENTS["firefox_windows"]).status_code == 404


def test_the_index_itself_sends_a_visitor_to_the_home_page(client, smart_link, rf):
    response = client.get(smart_link.index.get_url())
    assert response.status_code == 302
    assert response["Location"] == reverse("firefox")

    # An editor previewing the index from the CMS goes the same way, rather than meeting
    # a page that has nothing to show.
    preview = smart_link.index.serve_preview(rf.get("/"))
    assert preview.status_code == 302
    assert preview["Location"] == reverse("firefox")


# ---------------------------------------------------------------------------
# Authoring.
# ---------------------------------------------------------------------------


def test_a_destination_that_is_no_longer_offered_is_rejected_on_save(smart_link, monkeypatch):
    """The field's own choices do this: Django re-reads a callable ``choices`` each time."""
    monkeypatch.delitem(destinations.DESTINATIONS, DESKTOP_DESTINATION)
    with pytest.raises(ValidationError):
        smart_link.desktop.full_clean()


def conditional_section(block_id: str, heading_text: str, show_to: dict, buttons: list | None = None) -> dict:
    return {
        "type": "section",
        "value": {
            "settings": {"show_to": show_to, "anchor_id": ""},
            "heading": heading_value(block_id, heading_text),
            "content": [],
            "buttons": buttons or [],
        },
        "id": block_id,
    }


@override_switch(USER_ROUTING_SWITCH, active=True)
def test_each_of_the_leading_mutually_exclusive_sections_opens_with_an_h1(client, smart_link):
    """Whichever of the leading conditional sections a visitor is shown is their first heading.

    An unconditional section ends that run, so it and everything after it sit below.
    """
    smart_link.bridge.content = [
        conditional_section("sec1aaaa-0000-0000-0000-000000000001", "On desktop", show_to_value(platforms=["windows", "osx", "linux"])),
        conditional_section("sec2aaaa-0000-0000-0000-000000000002", "On a phone", show_to_value(platforms=["android", "ios"])),
        conditional_section("sec3aaaa-0000-0000-0000-000000000003", "Wherever you are", SHOW_TO_ALL),
        conditional_section("sec4aaaa-0000-0000-0000-000000000004", "One more thing", SHOW_TO_ALL),
    ]
    smart_link.bridge.save_revision().publish()

    response = client.get(smart_link.bridge.get_url(), HTTP_USER_AGENT=USER_AGENTS["firefox_windows"])
    # Scoped to the page's own area, since the site header brings headings of its own.
    main = BeautifulSoup(response.content, "html.parser").select_one(".fl-main")

    assert [heading.get_text(strip=True) for heading in main.select("h1")] == ["On desktop", "On a phone"]
    assert [heading.get_text(strip=True) for heading in main.select("h2")] == ["Wherever you are", "One more thing"]


@override_switch(USER_ROUTING_SWITCH, active=True)
def test_a_button_is_attributed_to_the_section_it_sits_in(client, smart_link):
    """Without a top-level block_position every section's buttons report the same place."""
    smart_link.bridge.content = [
        conditional_section(
            "sec1bbbb-0000-0000-0000-000000000001",
            "First",
            SHOW_TO_ALL,
            buttons=[
                button("btn1bbbb-0000-0000-0000-000000000001", "First button", "btn1bbbb-0000-0000-0000-000000000001", url="https://example.com/1")
            ],
        ),
        conditional_section(
            "sec2bbbb-0000-0000-0000-000000000002",
            "Second",
            SHOW_TO_ALL,
            buttons=[
                button("btn2bbbb-0000-0000-0000-000000000002", "Second button", "btn2bbbb-0000-0000-0000-000000000002", url="https://example.com/2")
            ],
        ),
    ]
    smart_link.bridge.save_revision().publish()

    response = client.get(smart_link.bridge.get_url(), HTTP_USER_AGENT=USER_AGENTS["firefox_windows"])
    # Scoped to the page's own area, since the site header's nav carries positions of its own.
    main = BeautifulSoup(response.content, "html.parser").select_one(".fl-main")

    positions = [element["data-cta-position"] for element in main.select("[data-cta-position]")]
    assert len(positions) == 2
    assert len(set(positions)) == 2
    assert positions[0].startswith("block-1-section")
    assert positions[1].startswith("block-2-section")


def test_the_worked_example_keeps_its_rules_through_an_edit():
    """Rules are child objects, so the CMS edit form reads them from the latest revision.

    Saved before the rules existed, that revision opens the routing tab empty and the next
    publish, the kill switch included, drops the live rule.
    """
    get_flare_docs_index_page()
    page = get_passwords_smart_link()

    from_revision = page.get_latest_revision_as_object()
    assert [rule.target_id for rule in from_revision.routing_rules.all()] == [rule.target_id for rule in page.routing_rules.all()]
    assert from_revision.routing_rules.count() == 1


@override_switch(USER_ROUTING_SWITCH, active=True)
def test_the_worked_example_renders_the_instructions_it_falls_back_on(client):
    """A block type the section does not accept is dropped in silence, taking the prose with it."""
    get_flare_docs_index_page()
    page = get_passwords_smart_link()
    outcome = page.get_children().specific().get(slug="desktop")

    for smart_link_page in (page, outcome):
        main = BeautifulSoup(client.get(smart_link_page.get_url()).content, "html.parser").select_one(".fl-main")
        assert "Passwords" in main.get_text()
        assert main.select("p")
