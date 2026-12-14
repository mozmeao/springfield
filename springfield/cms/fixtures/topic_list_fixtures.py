# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from springfield.cms.fixtures.base_fixtures import get_flare_blocks_docs_page, get_or_create_page, get_placeholder_images
from springfield.cms.fixtures.block_factories import intro
from springfield.cms.fixtures.button_fixtures import get_button_variants
from springfield.cms.models import FreeFormPage2026


def _get_topics(anchor_prefix):
    placeholder_images = get_placeholder_images()
    buttons = get_button_variants()
    return [
        {
            "type": "item",
            "value": {
                "short_title": "Privacy Online",
                "anchor_id": f"{anchor_prefix}privacy-online",
                "image": placeholder_images.image.id,
                "image_alt": "A numbered grid, standing in for a real image",
                "heading": {
                    "superheading_text": "",
                    "heading_text": '<p data-block-key="tp01">Privacy Online</p>',
                    "subheading_text": "",
                },
                "content": '<p data-block-key="tp02">Firefox gives you more control over your online privacy. '
                "From tracking protection to enhanced private browsing, we keep your data yours.</p>",
                "buttons": [buttons["primary"], buttons["secondary"]],
            },
            "id": f"topic-{anchor_prefix}-0001",
        },
        {
            "type": "item",
            "value": {
                "short_title": "Speed & Performance",
                "anchor_id": f"{anchor_prefix}speed-performance",
                "image": placeholder_images.image.id,
                "image_alt": "A numbered grid, standing in for a real image",
                "heading": {
                    "superheading_text": "",
                    "heading_text": '<p data-block-key="tp03">Speed & Performance</p>',
                    "subheading_text": "",
                },
                "content": '<p data-block-key="tp04">Firefox is built to be fast where it matters most. '
                "A leaner memory footprint means your other programs can keep running smoothly.</p>",
                "buttons": [buttons["tertiary"]],
            },
            "id": f"topic-{anchor_prefix}-0002",
        },
        {
            "type": "item",
            "value": {
                "short_title": "Customization",
                "anchor_id": f"{anchor_prefix}customization",
                "image": placeholder_images.image.id,
                "image_alt": "A numbered grid, standing in for a real image",
                "heading": {
                    "superheading_text": "",
                    "heading_text": '<p data-block-key="tp05">Customization</p>',
                    "subheading_text": "",
                },
                "content": '<p data-block-key="tp06">Make Firefox your own. '
                "Choose from thousands of extensions and themes to add features and change the look of your browser.</p>",
                "buttons": [],
            },
            "id": f"topic-{anchor_prefix}-0003",
        },
    ]


def get_topic_list_upper_variants():
    return [
        {
            "type": "topic_list",
            "value": {
                "topics": _get_topics("upper-"),
            },
            "id": "topic-list-upper-0001",
        },
    ]


def get_topic_list_lower_variants():
    return [
        {
            "type": "topic_list",
            "value": {
                "topics": _get_topics("lower-"),
            },
            "id": "topic-list-lower-0001",
        },
    ]


def get_topic_list_test_page() -> FreeFormPage2026:
    get_placeholder_images()
    index_page = get_flare_blocks_docs_page()

    page = get_or_create_page(
        FreeFormPage2026,
        slug="test-topic-list-page",
        parent=index_page,
        defaults={
            "title": "Topic List",
        },
    )

    # Topic titles sit a level below the block, so an intro gives the page its h1.
    page.upper_content = [
        intro(
            "topic-list-intro-0001",
            heading_text="Topic List",
            subheading_text="",
            content_blocks=[],
            media=[],
            layout="vertical",
        ),
        *get_topic_list_upper_variants(),
    ]
    page.content = get_topic_list_lower_variants()
    page.docs = (
        "<p>The Topic List block presents multiple topics with a navigable list of anchored sections. "
        "Use the Topic List on long pages where readers benefit from jumping to a section. "
        "Keep topic labels short and parallel in grammatical structure so the list scans cleanly.</p>"
    )
    page.save_revision().publish()
    return page
