# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""POC: a block holding versions of content for different audiences, and preview modes per audience.

Throwaway spike for the conditional blocks refactor. Audiences only know platform (include or
exclude) and Firefox / not Firefox, so the whole visitor space is 5 platforms x 2 browsers.
"""

from django.core.exceptions import ValidationError
from django.forms import CheckboxSelectMultiple

from wagtail import blocks

PLATFORMS = [("windows", "Windows"), ("osx", "macOS"), ("linux", "Linux"), ("android", "Android"), ("ios", "iOS")]
BROWSERS = [("is-firefox", "Firefox"), ("not-firefox", "Not Firefox")]
LABELS = dict(PLATFORMS + BROWSERS)
VISITORS = [(platform, browser) for platform, _ in PLATFORMS for browser, _ in BROWSERS]
MODE_PREFIX = "aud:"


class AudienceValue(blocks.StructValue):
    def matches(self, visitor) -> bool:
        platform, browser = visitor
        platforms = self.get("platforms") or []
        if platforms and (platform in platforms) == (self.get("platform_mode") == "exclude"):
            return False
        return not self.get("browser") or self.get("browser") == browser

    def describe(self) -> str:
        parts = []
        if platforms := self.get("platforms"):
            names = ", ".join(LABELS[platform] for platform in platforms)
            parts.append(f"Not {names}" if self.get("platform_mode") == "exclude" else names)
        if self.get("browser"):
            parts.append(LABELS[self.get("browser")])
        return " · ".join(parts) or "Everyone"

    @property
    def condition_settings(self) -> dict:
        """The audience in the shape the conditional-display component reads, for the live page."""
        platforms = list(self.get("platforms") or [])
        if platforms and self.get("platform_mode") == "exclude":
            platforms = [platform for platform, _ in PLATFORMS if platform not in platforms]
        return {"platforms": platforms, "firefox": self.get("browser")}


class AudienceBlock(blocks.StructBlock):
    platform_mode = blocks.ChoiceBlock(
        choices=[("include", "Only these platforms"), ("exclude", "Every platform except these")],
        default="include",
        label="Platforms",
    )
    platforms = blocks.MultipleChoiceBlock(choices=PLATFORMS, required=False, label="", widget=CheckboxSelectMultiple)
    browser = blocks.ChoiceBlock(choices=[("", "Any browser"), *BROWSERS], default="", required=False, label="Browser")

    class Meta:
        value_class = AudienceValue
        form_classname = "compact-form struct-block"


class AudienceVersionsValue(blocks.StructValue):
    def version_for(self, visitor):
        """The first version whose audience matches the visitor, or None."""
        return next((version for version in self["versions"] if version["audience"].matches(visitor)), None)

    def index_for(self, visitor):
        version = self.version_for(visitor)
        return None if version is None else list(self["versions"]).index(version)

    @property
    def has_heading(self) -> bool:
        return any(getattr(block.value, "has_heading", False) for version in self["versions"] for block in version["content"])

    @property
    def has_display_conditions(self) -> bool:
        return True

    @property
    def can_start_page(self) -> bool:
        return True


class AudienceVersionsBlock(blocks.StructBlock):
    """Versions of one block for different audiences. A visitor sees the first version that matches."""

    def __init__(self, local_blocks=None, child_blocks=None, **kwargs):
        if child_blocks is not None:
            version = blocks.StructBlock(
                [
                    ("audience", AudienceBlock()),
                    ("content", blocks.StreamBlock(child_blocks, min_num=1, max_num=1)),
                ],
                label="Version",
            )
            local_blocks = [("versions", blocks.ListBlock(version, min_num=1, label="", form_classname="audience-versions-list"))]
        super().__init__(local_blocks, **kwargs)

    def clean(self, value):
        """Reject a version that shares visitors with an earlier one: the live page would show both."""
        value = super().clean(value)
        versions = list(value["versions"])
        errors = {}
        for index, version in enumerate(versions):
            for earlier_index, earlier in enumerate(versions[:index]):
                shared = [visitor for visitor in VISITORS if version["audience"].matches(visitor) and earlier["audience"].matches(visitor)]
                if shared:
                    message = (
                        f"Overlaps version {earlier_index + 1} ({earlier['audience'].describe()}): "
                        f"{_describe_visitors(shared)} would see both versions."
                    )
                    errors[index] = blocks.StructBlockValidationError(block_errors={"audience": ValidationError(message)})
                    break
        if errors:
            raise blocks.StructBlockValidationError(block_errors={"versions": blocks.list_block.ListBlockValidationError(block_errors=errors)})
        return value

    class Meta:
        label = "Audience versions"
        icon = "group"
        template = "cms/blocks/audience-versions.html"
        value_class = AudienceVersionsValue


def _describe_visitors(visitors) -> str:
    by_browser = [[platform for platform, visitor_browser in visitors if visitor_browser == browser] for browser, _ in BROWSERS]
    if by_browser[0] == by_browser[1] and len(visitors) < len(VISITORS):
        return ", ".join(LABELS[platform] for platform in by_browser[0]) + " (any browser)"
    parts = []
    for (browser, browser_label), platforms in zip(BROWSERS, by_browser, strict=True):
        if platforms:
            names = "all platforms" if len(platforms) == len(PLATFORMS) else ", ".join(LABELS[platform] for platform in platforms)
            parts.append(f"{browser_label} on {names}")
    return "Everyone" if len(visitors) == len(VISITORS) else "; ".join(parts)


def audience_preview_modes(groups) -> list[tuple[str, str]]:
    """One preview mode per distinct outcome: visitors who see the same version of every group share a mode.

    The mode name lists every visitor in the outcome, so the editor JS can find the mode for a version.
    """
    outcomes = {}
    for visitor in VISITORS:
        outcomes.setdefault(tuple(group.index_for(visitor) for group in groups), []).append(visitor)
    return [
        (MODE_PREFIX + ",".join(f"{platform}|{browser}" for platform, browser in visitors), _describe_visitors(visitors))
        for visitors in outcomes.values()
    ]


def visitor_from_mode(mode_name: str):
    if not mode_name.startswith(MODE_PREFIX):
        return None
    platform, browser = mode_name.removeprefix(MODE_PREFIX).split(",")[0].split("|")
    return platform, browser
