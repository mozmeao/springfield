# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""The screens in Firefox for desktop a routed visitor can be sent to.

An author picks a destination by slug; the call itself lives here, in code. Every action
below is one ``media/js/base/uitour-lib.js`` defines, so a new destination needs a
supported call before it needs a label.

A visitor is never redirected to a destination: they are sent to the outcome page, and
that page makes the call. Desktop only.
"""

from dataclasses import dataclass

from django.utils.translation import gettext_lazy as _


@dataclass(frozen=True)
class UITourDestination:
    """One screen in Firefox for desktop, opened by calling UITour from a loaded page.

    ``argument`` is the single argument the call takes; an action that takes none leaves
    it empty.
    """

    slug: str
    label: object  # gettext_lazy proxy
    action: str
    argument: str = ""


DESTINATIONS = {
    destination.slug: destination
    for destination in (
        # Passwords and import have no call of their own, so each opens the settings pane
        # it lives in.
        UITourDestination(
            slug="passwords-desktop",
            label=_("Desktop: saved passwords (opens Privacy & Security settings)"),
            action="openPreferences",
            argument="privacy",
        ),
        UITourDestination(
            slug="protections-desktop",
            label=_("Desktop: privacy protections dashboard"),
            action="showProtectionReport",
        ),
        UITourDestination(
            slug="import-desktop",
            label=_("Desktop: import from another browser (opens General settings)"),
            action="openPreferences",
            argument="general",
        ),
        # The same call flare-set-as-default.es6.js makes, so the two cannot drift.
        UITourDestination(
            slug="set-default-desktop",
            label=_("Desktop: set Firefox as the default browser"),
            action="setConfiguration",
            argument="defaultBrowser",
        ),
    )
}


def get_destination(slug):
    """The destination for ``slug``, or ``None`` when there is none.

    ``None`` rather than a raise, so a page naming a withdrawn destination stops opening
    one rather than breaking.
    """
    return DESTINATIONS.get(slug)


def destination_choices():
    """Choices for the admin select.

    A callable, so adding one generates no migration and a withdrawn slug is rejected on
    save and on the ORM path alike.
    """
    return [(destination.slug, destination.label) for destination in DESTINATIONS.values()]
