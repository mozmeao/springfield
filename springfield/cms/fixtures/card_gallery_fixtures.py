# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from springfield.cms.fixtures.base_fixtures import get_flare_blocks_docs_page, get_image_variants, get_or_create_page, get_placeholder_images
from springfield.cms.fixtures.block_factories import show_to_value
from springfield.cms.fixtures.button_fixtures import get_button_variants
from springfield.cms.models import FreeFormPage2026


def get_card_gallery_variants() -> list[dict]:
    image_variants = get_image_variants()
    buttons = get_button_variants()
    return [
        {
            "type": "card_gallery",
            "value": {
                "show_to": show_to_value(),
                "heading": {
                    "superheading_text": "",
                    "heading_text": '<p data-block-key="2026cg1h">Card Gallery</p>',
                    "subheading_text": "",
                },
                "main_card": {
                    "icon": "themes",
                    "superheading": "",
                    "headline": '<p data-block-key="2026cg1mh">Main Card</p>',
                    "description": '<ul><li data-block-key="2026cg1md1">The main card takes the largest cell</li>'
                    '<li data-block-key="2026cg1md2">Its description supports rich text, like this list</li>'
                    '<li data-block-key="2026cg1md3">It has an icon, an image, and one button</li></ul>',
                    "buttons": [buttons["primary"]],
                    "image": image_variants,
                },
                "secondary_card": {
                    "icon": "shield",
                    "superheading": "",
                    "headline": '<p data-block-key="2026cg1sh">Secondary Card</p>',
                    "description": '<p data-block-key="2026cg1sd">Sits beside the main card with its own icon, image, and button.</p>',
                    "buttons": [buttons["primary"]],
                    "image": image_variants,
                },
                "callout_card": {
                    "superheading": "",
                    "headline": '<p data-block-key="2026cg1ch">Callout Card</p>',
                    "description": '<p data-block-key="2026cg1cd">The smallest card: a heading and text only, no icon, image, or button.</p>',
                },
                "buttons": [],
            },
            "id": "2026cg01-0000-0000-0000-000000000001",
        },
        {
            "type": "card_gallery",
            "value": {
                "show_to": show_to_value(firefox="is-firefox"),
                "heading": {
                    "superheading_text": '<p data-block-key="2026cg2sp">Firefox 2026</p>',
                    "heading_text": '<p data-block-key="2026cg2h">Card Gallery with Superheadings</p>',
                    "subheading_text": '<p data-block-key="2026cg2sub">All cards have superheadings and there is a CTA button.</p>',
                },
                "main_card": {
                    "icon": "lock",
                    "superheading": '<p data-block-key="2026cg2ms">Privacy</p>',
                    "headline": '<p data-block-key="2026cg2mh">Main Card with Superheading</p>',
                    "description": '<p data-block-key="2026cg2md">Main card with superheading and CTA button.</p>',
                    "buttons": [buttons["secondary"]],
                    "image": image_variants,
                },
                "secondary_card": {
                    "icon": "checkmark-circle-fill",
                    "superheading": '<p data-block-key="2026cg2ss">Security</p>',
                    "headline": '<p data-block-key="2026cg2sh">Secondary Card with Superheading</p>',
                    "description": '<p data-block-key="2026cg2sd">Secondary card with superheading and CTA button.</p>',
                    "buttons": [buttons["secondary"]],
                    "image": image_variants,
                },
                "callout_card": {
                    "superheading": '<p data-block-key="2026cg2cs">Your choice</p>',
                    "headline": '<p data-block-key="2026cg2ch">Callout Card with Superheading</p>',
                    "description": '<p data-block-key="2026cg2cd">Callout card with superheading.</p>',
                },
                "buttons": [buttons["ghost"]],
            },
            "id": "2026cg01-0000-0000-0000-000000000002",
        },
        {
            "type": "card_gallery",
            "value": {
                "show_to": show_to_value(),
                "heading": {
                    "superheading_text": "",
                    "heading_text": '<p data-block-key="2026cg3h">Card Gallery without Buttons</p>',
                    "subheading_text": "",
                },
                "main_card": {
                    "icon": "extension",
                    "superheading": "",
                    "headline": '<p data-block-key="2026cg3mh">Main Card - No Button</p>',
                    "description": '<p data-block-key="2026cg3md">Main card without a CTA button.</p>',
                    "buttons": [],
                    "image": image_variants,
                },
                "secondary_card": {
                    "icon": "bookmark",
                    "superheading": "",
                    "headline": '<p data-block-key="2026cg3sh">Secondary Card - No Button</p>',
                    "description": '<p data-block-key="2026cg3sd">Secondary card without a CTA button.</p>',
                    "buttons": [],
                    "image": image_variants,
                },
                "callout_card": {
                    "superheading": "",
                    "headline": '<p data-block-key="2026cg3ch">Callout Card - No Superheading</p>',
                    "description": '<p data-block-key="2026cg3cd">Callout card without superheading.</p>',
                },
                "buttons": [],
            },
            "id": "2026cg01-0000-0000-0000-000000000003",
        },
    ]


def get_card_gallery_test_page() -> FreeFormPage2026:
    get_placeholder_images()
    index_page = get_flare_blocks_docs_page()

    slug = "test-card-gallery"
    page = get_or_create_page(
        FreeFormPage2026,
        slug=slug,
        parent=index_page,
        defaults={
            "title": "Card Gallery",
        },
    )

    variants = get_card_gallery_variants()
    page.upper_content = variants
    page.content = variants
    page.docs = "<p>The Card Gallery block lays out a grid with two main cards and a smaller callout card.</p>"
    page.save_revision().publish()
    return page
