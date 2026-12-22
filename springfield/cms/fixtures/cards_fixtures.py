# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

# Sample pages demonstrating different ways to use the Card block.
# These are not separate card types — they are all built on top of CardBlock
# with different variant/content configurations. Use them as reference for
# how to configure filled (pictogram), illustration, outlined, and step cards.

from springfield.cms.fixtures.base_fixtures import (
    get_flare_blocks_docs_page,
    get_image_variants,
    get_or_create_page,
    get_placeholder_images,
    with_fresh_ids,
)
from springfield.cms.fixtures.block_factories import card, card_settings, cards_list, section
from springfield.cms.fixtures.button_fixtures import get_button_variants
from springfield.cms.fixtures.video_fixtures import get_video_variants
from springfield.cms.models import FreeFormPage2026

# ---------------------------------------------------------------------------
# Pictogram Cards 2026
# ---------------------------------------------------------------------------


def get_pictogram_card_variants() -> list[dict]:
    image_variants = get_image_variants()
    buttons = get_button_variants()
    return [
        card(
            block_id="2026sc01-0000-0000-0000-000000000001",
            settings=card_settings(variant="filled", align="center"),
            content=[
                {
                    "type": "heading",
                    "value": {
                        "superheading_text": "",
                        "heading_text": '<p data-block-key="2026sc1h">Pictogram Card</p>',
                        "subheading_text": "",
                    },
                    "id": "2026sc01-0001-0000-0000-000000000001",
                },
                {
                    "type": "pictogram",
                    "value": image_variants,
                    "id": "2026sc01-0001-0000-0000-000000000002",
                },
                {
                    "type": "content",
                    "value": '<p data-block-key="2026sc1c">Filled variant, centered, with a pictogram and a primary button.'
                    " Switch to Dark Mode to see the alternative image.</p>",
                    "id": "2026sc01-0001-0000-0000-000000000003",
                },
                {
                    "type": "buttons",
                    "value": {"spacing": "", "buttons": [buttons["primary"]], "supporting_text": ""},
                    "id": "2026sc01-0001-0000-0000-000000000004",
                },
            ],
        ),
        card(
            block_id="2026sc01-0000-0000-0000-000000000002",
            settings=card_settings(variant="filled", align="center"),
            content=[
                {
                    "type": "heading",
                    "value": {
                        "superheading_text": '<p data-block-key="2026sc2s">Firefox 2026</p>',
                        "heading_text": '<p data-block-key="2026sc2h">Pictogram Card with Superheading</p>',
                        "subheading_text": "",
                    },
                    "id": "2026sc01-0002-0000-0000-000000000001",
                },
                {
                    "type": "pictogram",
                    "value": image_variants,
                    "id": "2026sc01-0002-0000-0000-000000000002",
                },
                {
                    "type": "content",
                    "value": '<p data-block-key="2026sc2c">With superheading and secondary button.</p>',
                    "id": "2026sc01-0002-0000-0000-000000000003",
                },
                {
                    "type": "buttons",
                    "value": {"spacing": "", "buttons": [buttons["secondary"]], "supporting_text": ""},
                    "id": "2026sc01-0002-0000-0000-000000000004",
                },
            ],
        ),
        card(
            block_id="2026sc01-0000-0000-0000-000000000003",
            settings=card_settings(variant="filled", align="center", expand_link=True),
            content=[
                {
                    "type": "heading",
                    "value": {
                        "superheading_text": "",
                        "heading_text": '<p data-block-key="2026sc3h">Clickable Pictogram Card</p>',
                        "subheading_text": "",
                    },
                    "id": "2026sc01-0003-0000-0000-000000000001",
                },
                {
                    "type": "pictogram",
                    "value": image_variants,
                    "id": "2026sc01-0003-0000-0000-000000000002",
                },
                {
                    "type": "content",
                    "value": '<p data-block-key="2026sc3c">With expand link enabled - the entire card is clickable.</p>',
                    "id": "2026sc01-0003-0000-0000-000000000003",
                },
                {
                    "type": "buttons",
                    "value": {"spacing": "", "buttons": [buttons["ghost"]], "supporting_text": ""},
                    "id": "2026sc01-0003-0000-0000-000000000004",
                },
            ],
        ),
        card(
            block_id="2026sc01-0000-0000-0000-000000000004",
            settings=card_settings(variant="filled", align="center", expand_link=True),
            content=[
                {
                    "type": "heading",
                    "value": {
                        "superheading_text": '<p data-block-key="2026sc4s">Privacy</p>',
                        "heading_text": '<p data-block-key="2026sc4h">All Pictogram Card Fields</p>',
                        "subheading_text": "",
                    },
                    "id": "2026sc01-0004-0000-0000-000000000001",
                },
                {
                    "type": "pictogram",
                    "value": image_variants,
                    "id": "2026sc01-0004-0000-0000-000000000002",
                },
                {
                    "type": "content",
                    "value": '<p data-block-key="2026sc4c">With all fields filled, expand link enabled, and link button.</p>',
                    "id": "2026sc01-0004-0000-0000-000000000003",
                },
                {
                    "type": "buttons",
                    "value": {"spacing": "", "buttons": [buttons["link"]], "supporting_text": ""},
                    "id": "2026sc01-0004-0000-0000-000000000004",
                },
            ],
        ),
    ]


def get_pictogram_cards_sections() -> list[dict]:
    cards = get_pictogram_card_variants()
    return [
        section(
            heading_text="Pictogram Cards - Default",
            subheading_text="Default layout, auto column count based on number of cards.",
            content_blocks=[
                cards_list(cards=cards[:3], block_id="2026scs1-0000-0000-0000-000000000001"),
            ],
            section_id="2026ss01-0000-0000-0000-000000000001",
        ),
        section(
            heading_text="Pictogram Cards - 4 Cards",
            subheading_text="When 4 cards are present the grid switches to 4 columns.",
            content_blocks=[
                cards_list(cards=cards, block_id="2026scs1-0000-0000-0000-000000000002"),
            ],
            section_id="2026ss01-0000-0000-0000-000000000002",
        ),
        section(
            heading_text="Pictogram Cards - Narrow container, 2 columns",
            subheading_text="Narrow container (725px) with 2 columns forced.",
            content_blocks=[
                cards_list(cards=cards[:2], container_width="narrow", cards_per_row="2", block_id="2026scs1-0000-0000-0000-000000000003"),
            ],
            section_id="2026ss01-0000-0000-0000-000000000003",
        ),
        section(
            heading_text="Pictogram Cards - Wide container, 3 columns",
            subheading_text="Wide container (1170px) with 3 columns forced.",
            content_blocks=[
                cards_list(cards=cards[:3], container_width="wide", cards_per_row="3", block_id="2026scs1-0000-0000-0000-000000000004"),
            ],
            section_id="2026ss01-0000-0000-0000-000000000004",
        ),
        section(
            heading_text="Pictogram Cards - Fill container, 2 wide on mobile",
            subheading_text="Fill container (no max-width) with 2-wide on mobile.",
            content_blocks=[
                cards_list(cards=cards[:4], container_width="fill", two_wide_xs=True, block_id="2026scs1-0000-0000-0000-000000000005"),
            ],
            section_id="2026ss01-0000-0000-0000-000000000005",
        ),
        section(
            heading_text="Pictogram Cards - Scroll",
            subheading_text="Horizontally scrollable card row.",
            content_blocks=[
                cards_list(cards=cards * 2, container_width="scroll", block_id="2026scs1-0000-0000-0000-000000000006"),
            ],
            section_id="2026ss01-0000-0000-0000-000000000006",
        ),
    ]


def get_pictogram_cards_test_page() -> FreeFormPage2026:
    get_placeholder_images()
    index_page = get_flare_blocks_docs_page()

    slug = "test-pictogram-cards"
    page = get_or_create_page(
        FreeFormPage2026,
        slug=slug,
        parent=index_page,
        defaults={
            "title": "Card - Pictogram (filled)",
        },
    )

    sections = get_pictogram_cards_sections()
    page.upper_content = with_fresh_ids(sections)
    page.content = with_fresh_ids(sections)
    page.docs = (
        "<p>Sample of the <strong>Card block</strong> configured as a filled pictogram card. "
        "Use <code>variant=filled</code>, <code>align=center</code>, and a <em>Pictogram</em> content block inside the card.</p>"
        "<p>Pictogram Cards display a compact image with a short caption. They work well for thumbnail-style "
        "listings (e.g. quick links, theme galleries) where the image is the primary content.</p>"
        "<p>Keep captions short (a few words). The image should be the focal point &mdash; use bright, distinctive imagery rather "
        "than text-heavy graphics.</p>"
    )
    page.save_revision().publish()
    return page


# ---------------------------------------------------------------------------
# Illustration Cards 2026
# ---------------------------------------------------------------------------


def get_illustration_card_variants() -> list[dict]:
    image_variants = get_image_variants()
    buttons = get_button_variants()
    videos = get_video_variants()
    return [
        card(
            block_id="2026ic01-0000-0000-0000-000000000001",
            settings=card_settings(),
            content=[
                {
                    "type": "heading",
                    "value": {
                        "superheading_text": "",
                        "heading_text": '<p data-block-key="2026ic1h">Illustration Card</p>',
                        "subheading_text": "",
                    },
                    "id": "2026ic01-0001-0000-0000-000000000003",
                },
                {
                    "type": "content",
                    "value": '<p data-block-key="2026ic1c">Default variant with the image on top, a headline, and a link button.'
                    " Switch to Dark Mode to see the alternative image.</p>",
                    "id": "2026ic01-0001-0000-0000-000000000004",
                },
                {
                    "type": "buttons",
                    "value": {"spacing": "", "buttons": [buttons["link"]], "supporting_text": ""},
                    "id": "2026ic01-0001-0000-0000-000000000005",
                },
            ],
            media=[
                {
                    "type": "media",
                    "value": [{"type": "image", "value": image_variants, "id": "2026ic01-0001-0000-0000-000000000001"}],
                    "id": "2026ic01-0001-0000-0000-000000000002",
                }
            ],
        ),
        card(
            block_id="2026ic01-0000-0000-0000-000000000002",
            settings=card_settings(),
            content=[
                {
                    "type": "heading",
                    "value": {
                        "superheading_text": '<p data-block-key="2026ic2e">Privacy</p>',
                        "heading_text": '<p data-block-key="2026ic2h">Illustration Card with Eyebrow</p>',
                        "subheading_text": "",
                    },
                    "id": "2026ic01-0002-0000-0000-000000000003",
                },
                {
                    "type": "content",
                    "value": '<p data-block-key="2026ic2c">With eyebrow and link button.</p>',
                    "id": "2026ic01-0002-0000-0000-000000000004",
                },
                {
                    "type": "buttons",
                    "value": {"spacing": "", "buttons": [buttons["link"]], "supporting_text": ""},
                    "id": "2026ic01-0002-0000-0000-000000000005",
                },
            ],
            media=[
                {
                    "type": "media",
                    "value": [{"type": "image", "value": image_variants, "id": "2026ic01-0002-0000-0000-000000000001"}],
                    "id": "2026ic01-0002-0000-0000-000000000002",
                }
            ],
        ),
        card(
            block_id="2026ic01-0000-0000-0000-000000000003",
            settings=card_settings(),
            content=[
                {
                    "type": "heading",
                    "value": {
                        "superheading_text": '<p data-block-key="2026ic3e">Video</p>',
                        "heading_text": '<p data-block-key="2026ic3h">Illustration Card with Video</p>',
                        "subheading_text": "",
                    },
                    "id": "2026ic01-0003-0000-0000-000000000002",
                },
                {
                    "type": "content",
                    "value": '<p data-block-key="2026ic3c">With a YouTube video instead of an image.</p>',
                    "id": "2026ic01-0003-0000-0000-000000000003",
                },
                {
                    "type": "buttons",
                    "value": {"spacing": "", "buttons": [buttons["link"]], "supporting_text": ""},
                    "id": "2026ic01-0003-0000-0000-000000000004",
                },
            ],
            media=[
                {
                    "type": "media",
                    "value": [videos["youtube"]],
                    "id": "2026ic01-0003-0000-0000-000000000001",
                }
            ],
        ),
        card(
            block_id="2026ic01-0000-0000-0000-000000000004",
            settings=card_settings(),
            content=[
                {
                    "type": "heading",
                    "value": {
                        "superheading_text": '<p data-block-key="2026ic4e">Animation</p>',
                        "heading_text": '<p data-block-key="2026ic4h">Illustration Card with Animation</p>',
                        "subheading_text": "",
                    },
                    "id": "2026ic01-0004-0000-0000-000000000002",
                },
                {
                    "type": "content",
                    "value": '<p data-block-key="2026ic4c">With an autoplay looping animation.</p>',
                    "id": "2026ic01-0004-0000-0000-000000000003",
                },
                {
                    "type": "buttons",
                    "value": {"spacing": "", "buttons": [buttons["link"]], "supporting_text": ""},
                    "id": "2026ic01-0004-0000-0000-000000000004",
                },
            ],
            media=[
                {
                    "type": "media",
                    "value": [videos["animation"]],
                    "id": "2026ic01-0004-0000-0000-000000000001",
                }
            ],
        ),
    ]


def get_illustration_cards_sections() -> list[dict]:
    cards = get_illustration_card_variants()
    return [
        section(
            heading_text="Illustration Cards - 3 Columns",
            subheading_text="Default 3-column grid layout.",
            content_blocks=[
                cards_list(cards=cards[:3], block_id="2026ics1-0000-0000-0000-000000000001"),
            ],
            section_id="2026is01-0000-0000-0000-000000000001",
        ),
        section(
            heading_text="Illustration Cards - All Media Types",
            subheading_text="All illustration card variants including image, video, and animation.",
            content_blocks=[
                cards_list(cards=cards, block_id="2026ics1-0000-0000-0000-000000000002"),
            ],
            section_id="2026is01-0000-0000-0000-000000000002",
        ),
        section(
            heading_text="Illustration Cards - Smallest Image Alignment",
            subheading_text="Taller media are cropped to match the smallest one.",
            content_blocks=[
                cards_list(cards=cards, image_alignment="smallest", block_id="2026ics1-0000-0000-0000-000000000005"),
            ],
            section_id="2026is01-0000-0000-0000-000000000005",
        ),
        section(
            heading_text="Illustration Cards - Narrow Container, 2 Columns",
            subheading_text="Narrow container (725px) with 2 columns forced.",
            content_blocks=[
                cards_list(cards=cards[:2], container_width="narrow", cards_per_row="2", block_id="2026ics1-0000-0000-0000-000000000003"),
            ],
            section_id="2026is01-0000-0000-0000-000000000003",
        ),
        section(
            heading_text="Illustration Cards - Scroll",
            subheading_text="Horizontally scrollable card row.",
            content_blocks=[
                cards_list(cards=cards * 2, container_width="scroll", block_id="2026ics1-0000-0000-0000-000000000004"),
            ],
            section_id="2026is01-0000-0000-0000-000000000004",
        ),
    ]


def get_illustration_cards_test_page() -> FreeFormPage2026:
    get_placeholder_images()
    index_page = get_flare_blocks_docs_page()

    slug = "test-illustration-cards"
    page = get_or_create_page(
        FreeFormPage2026,
        slug=slug,
        parent=index_page,
        defaults={
            "title": "Card - Illustration",
        },
    )

    sections = get_illustration_cards_sections()
    page.upper_content = with_fresh_ids(sections)
    page.content = with_fresh_ids(sections)
    page.docs = (
        "<p>Sample of the <strong>Card block</strong> configured as an illustration card (default variant, image at top). "
        "Use a <em>Media</em> content block as the first item inside the card to produce this layout.</p>"
        "<p>Illustration Cards combine a generous illustration with a headline, description, and one or more buttons. They&rsquo;re "
        "the workhorse card for product and feature roundups where each item needs equal visual prominence.</p>"
        "<p>Aim for illustrations with consistent styles and color treatment across a set.</p>"
    )
    page.save_revision().publish()
    return page


# ---------------------------------------------------------------------------
# Step Cards 2026
# ---------------------------------------------------------------------------


def get_step_card_variants() -> list[dict]:
    image_variants = get_image_variants()
    buttons = get_button_variants()
    return [
        {
            "type": "item",
            "value": {
                "settings": {"expand_link": False},
                "image": image_variants,
                "eyebrow": "",
                "headline": '<p data-block-key="2026st1h">Step Card</p>',
                "content": '<p data-block-key="2026st1c">Steps are auto-numbered. Shows an image, a headline, and a link button.'
                " Switch to Dark Mode to see the alternative image.</p>",
                "buttons": [buttons["link"]],
            },
            "id": "2026st01-0000-0000-0000-000000000001",
        },
        {
            "type": "item",
            "value": {
                "settings": {"expand_link": False},
                "image": image_variants,
                "eyebrow": '<p data-block-key="2026st2e">Download</p>',
                "headline": '<p data-block-key="2026st2h">Step Card with Eyebrow</p>',
                "content": '<p data-block-key="2026st2c">With an eyebrow above the headline and a link button.</p>',
                "buttons": [buttons["link"]],
            },
            "id": "2026st01-0000-0000-0000-000000000002",
        },
        {
            "type": "item",
            "value": {
                "settings": {"expand_link": True},
                "image": image_variants,
                "eyebrow": "",
                "headline": '<p data-block-key="2026st3h">Clickable Step Card</p>',
                "content": "",
                "buttons": [buttons["link"]],
            },
            "id": "2026st01-0000-0000-0000-000000000003",
        },
        {
            "type": "item",
            "value": {
                "settings": {"expand_link": True},
                "image": image_variants,
                "eyebrow": '<p data-block-key="2026st4e">Import</p>',
                "headline": '<p data-block-key="2026st4h">All Step Card Fields</p>',
                "content": '<p data-block-key="2026st4c">With all fields filled, expand link enabled, and link button.</p>',
                "buttons": [buttons["link"]],
            },
            "id": "2026st01-0000-0000-0000-000000000004",
        },
    ]


def get_step_cards_sections() -> list[dict]:
    cards = get_step_card_variants()
    return [
        section(
            heading_text="Step Cards - 3 Columns",
            subheading_text="Default 3-column grid layout.",
            content_blocks=[
                {
                    "type": "step_cards",
                    "value": {"cards": cards[:3]},
                    "id": "2026stcs-0000-0000-0000-000000000001",
                }
            ],
            section_id="2026sts1-0000-0000-0000-000000000001",
        ),
        section(
            heading_text="Step Cards - 4 Columns",
            subheading_text="When 4 step cards are present the grid switches to 4 columns.",
            content_blocks=[
                {
                    "type": "step_cards",
                    "value": {"cards": cards},
                    "id": "2026stcs-0000-0000-0000-000000000002",
                }
            ],
            section_id="2026sts1-0000-0000-0000-000000000002",
        ),
    ]


def get_step_cards_test_page() -> FreeFormPage2026:
    get_placeholder_images()
    index_page = get_flare_blocks_docs_page()

    slug = "test-step-cards"
    page = get_or_create_page(
        FreeFormPage2026,
        slug=slug,
        parent=index_page,
        defaults={
            "title": "Step Cards",
        },
    )

    sections = get_step_cards_sections()
    page.upper_content = sections
    page.content = sections
    page.docs = (
        "<p>Step Cards visualize a sequential process &mdash; a how-to, a setup walkthrough &mdash; by numbering each card and laying "
        "them out left-to-right.</p>"
        "<p>Limit the sequence to 3&ndash;4 steps so the flow stays scannable. Each step&rsquo;s content should be short and "
        "action-oriented (a verb in the headline, a single supporting sentence).</p>"
    )
    page.save_revision().publish()
    return page


# ---------------------------------------------------------------------------
# Outlined Cards 2026
# ---------------------------------------------------------------------------


def get_outlined_card_variants() -> list[dict]:
    image_variants = get_image_variants()
    buttons = get_button_variants()
    return [
        card(
            block_id="2026oc01-0000-0000-0000-000000000001",
            settings=card_settings(variant="outline"),
            content=[
                {
                    "type": "heading",
                    "value": {
                        "superheading_text": "",
                        "heading_text": '<p data-block-key="2026oc1h">Outlined Card</p>',
                        "subheading_text": "",
                    },
                    "id": "2026oc01-0001-0000-0000-000000000001",
                },
                {
                    "type": "content",
                    "value": '<p data-block-key="2026oc1c">Outline variant with a headline and a primary button, no pictogram.</p>',
                    "id": "2026oc01-0001-0000-0000-000000000002",
                },
                {
                    "type": "buttons",
                    "value": {"spacing": "", "buttons": [buttons["primary"]], "supporting_text": ""},
                    "id": "2026oc01-0001-0000-0000-000000000003",
                },
            ],
        ),
        card(
            block_id="2026oc01-0000-0000-0000-000000000002",
            settings=card_settings(variant="outline"),
            content=[
                {
                    "type": "pictogram",
                    "value": image_variants,
                    "id": "2026oc01-0002-0000-0000-000000000001",
                },
                {
                    "type": "heading",
                    "value": {
                        "superheading_text": "",
                        "heading_text": '<p data-block-key="2026oc2h">Outlined Card with Pictogram</p>',
                        "subheading_text": "",
                    },
                    "id": "2026oc01-0002-0000-0000-000000000002",
                },
                {
                    "type": "content",
                    "value": '<p data-block-key="2026oc2c">With pictogram and secondary button.'
                    " Switch to Dark Mode to see the alternative image.</p>",
                    "id": "2026oc01-0002-0000-0000-000000000003",
                },
                {
                    "type": "buttons",
                    "value": {"spacing": "", "buttons": [buttons["secondary"]], "supporting_text": ""},
                    "id": "2026oc01-0002-0000-0000-000000000004",
                },
            ],
        ),
        card(
            block_id="2026oc01-0000-0000-0000-000000000003",
            settings=card_settings(variant="outline", expand_link=True),
            content=[
                {
                    "type": "heading",
                    "value": {
                        "superheading_text": "",
                        "heading_text": '<p data-block-key="2026oc3h">Clickable Outlined Card</p>',
                        "subheading_text": "",
                    },
                    "id": "2026oc01-0003-0000-0000-000000000001",
                },
                {
                    "type": "content",
                    "value": '<p data-block-key="2026oc3c">With expand link enabled - the entire card is clickable.</p>',
                    "id": "2026oc01-0003-0000-0000-000000000002",
                },
                {
                    "type": "buttons",
                    "value": {"spacing": "", "buttons": [buttons["ghost"]], "supporting_text": ""},
                    "id": "2026oc01-0003-0000-0000-000000000003",
                },
            ],
        ),
        card(
            block_id="2026oc01-0000-0000-0000-000000000004",
            settings=card_settings(variant="outline", expand_link=True),
            content=[
                {
                    "type": "pictogram",
                    "value": image_variants,
                    "id": "2026oc01-0004-0000-0000-000000000001",
                },
                {
                    "type": "heading",
                    "value": {
                        "superheading_text": "",
                        "heading_text": '<p data-block-key="2026oc4h">All Outlined Card Fields</p>',
                        "subheading_text": "",
                    },
                    "id": "2026oc01-0004-0000-0000-000000000002",
                },
                {
                    "type": "content",
                    "value": '<p data-block-key="2026oc4c">With pictogram, expand link enabled, and link button.</p>',
                    "id": "2026oc01-0004-0000-0000-000000000003",
                },
                {
                    "type": "buttons",
                    "value": {"spacing": "", "buttons": [buttons["link"]], "supporting_text": ""},
                    "id": "2026oc01-0004-0000-0000-000000000004",
                },
            ],
        ),
    ]


def get_outlined_cards_sections() -> list[dict]:
    cards = get_outlined_card_variants()
    return [
        section(
            heading_text="Outlined Cards - 3 Columns",
            subheading_text="Default 3-column grid layout.",
            content_blocks=[
                cards_list(cards=cards[:3], block_id="2026ocs1-0000-0000-0000-000000000001"),
            ],
            section_id="2026os01-0000-0000-0000-000000000001",
        ),
        section(
            heading_text="Outlined Cards - 4 Columns",
            subheading_text="When 4 cards are present the grid switches to 4 columns.",
            content_blocks=[
                cards_list(cards=cards, block_id="2026ocs1-0000-0000-0000-000000000002"),
            ],
            section_id="2026os01-0000-0000-0000-000000000002",
        ),
        section(
            heading_text="Outlined Cards - Wide Container, 3 Columns",
            subheading_text="Wide container (1170px) with 3 columns forced.",
            content_blocks=[
                cards_list(cards=cards[:3], container_width="wide", cards_per_row="3", block_id="2026ocs1-0000-0000-0000-000000000003"),
            ],
            section_id="2026os01-0000-0000-0000-000000000003",
        ),
        section(
            heading_text="Outlined Cards - Scroll",
            subheading_text="Horizontally scrollable card row.",
            content_blocks=[
                cards_list(cards=cards * 2, container_width="scroll", block_id="2026ocs1-0000-0000-0000-000000000004"),
            ],
            section_id="2026os01-0000-0000-0000-000000000004",
        ),
    ]


def get_outlined_cards_test_page() -> FreeFormPage2026:
    get_placeholder_images()
    index_page = get_flare_blocks_docs_page()

    slug = "test-outlined-cards"
    page = get_or_create_page(
        FreeFormPage2026,
        slug=slug,
        parent=index_page,
        defaults={
            "title": "Card - Outlined",
        },
    )

    sections = get_outlined_cards_sections()
    page.upper_content = with_fresh_ids(sections)
    page.content = with_fresh_ids(sections)
    page.docs = (
        "<p>Sample of the <strong>Card block</strong> configured as an outlined card (<code>variant=outline</code>). "
        "Use a <em>Heading</em> and <em>Rich Text</em> content inside the card to produce this layout.</p>"
        "<p>Outlined Cards present small content within a bordered container, usually pointing the user somewhere else to get more info. "
        "Always use more than one (ideally 3 or 4), since banners are more appropriate when you only have one thing to highlight.</p>"
    )
    page.save_revision().publish()
    return page
