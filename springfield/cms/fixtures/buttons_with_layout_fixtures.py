# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from springfield.cms.fixtures.base_fixtures import get_flare_blocks_docs_page, get_or_create_page, with_fresh_ids
from springfield.cms.fixtures.block_factories import section
from springfield.cms.fixtures.button_fixtures import get_button_variants
from springfield.cms.models import FreeFormPage2026


def get_buttons_with_layout_blocks() -> list[dict]:
    buttons = get_button_variants()
    return [
        section(
            heading_text="Single Button (center, no spacing)",
            subheading_text="Default settings: one button, centered, no top spacing.",
            section_id="btnrow01-0000-0000-0000-000000000000",
            content_blocks=[
                {
                    "type": "button_row",
                    "id": "btnrow01-0000-0000-0000-000000000001",
                    "value": {
                        "spacing": "",
                        "alignment": "",
                        "buttons": [dict(buttons["primary"], id="btnrow01-0000-0000-0000-000000000002")],
                        "supporting_text": "",
                        "auto_width_buttons": False,
                    },
                }
            ],
        ),
        section(
            heading_text="Two Buttons (start alignment, small spacing)",
            subheading_text="Two buttons aligned to the start of the row with small top spacing.",
            section_id="btnrow02-0000-0000-0000-000000000000",
            content_blocks=[
                {
                    "type": "button_row",
                    "id": "btnrow02-0000-0000-0000-000000000001",
                    "value": {
                        "spacing": "small",
                        "alignment": "start",
                        "buttons": [
                            dict(buttons["primary"], id="btnrow02-0000-0000-0000-000000000002"),
                            dict(buttons["secondary"], id="btnrow02-0000-0000-0000-000000000003"),
                        ],
                        "supporting_text": "",
                        "auto_width_buttons": False,
                    },
                }
            ],
        ),
        section(
            heading_text="Three Buttons (end alignment, large spacing)",
            subheading_text="Maximum of three buttons, right-aligned with large top spacing.",
            section_id="btnrow03-0000-0000-0000-000000000000",
            content_blocks=[
                {
                    "type": "button_row",
                    "id": "btnrow03-0000-0000-0000-000000000001",
                    "value": {
                        "spacing": "large",
                        "alignment": "end",
                        "buttons": [
                            dict(buttons["primary"], id="btnrow03-0000-0000-0000-000000000002"),
                            dict(buttons["secondary"], id="btnrow03-0000-0000-0000-000000000003"),
                            dict(buttons["link"], id="btnrow03-0000-0000-0000-000000000004"),
                        ],
                        "supporting_text": "",
                        "auto_width_buttons": False,
                    },
                }
            ],
        ),
        section(
            heading_text="With Help Text",
            subheading_text="Optional supporting text renders below the buttons.",
            section_id="btnrow04-0000-0000-0000-000000000000",
            content_blocks=[
                {
                    "type": "button_row",
                    "id": "btnrow04-0000-0000-0000-000000000001",
                    "value": {
                        "spacing": "small",
                        "alignment": "",
                        "buttons": [dict(buttons["primary"], id="btnrow04-0000-0000-0000-000000000002")],
                        "supporting_text": '<p data-block-key="btnrow04">Optional supporting text can appear below the buttons.</p>',
                        "auto_width_buttons": False,
                    },
                }
            ],
        ),
        section(
            heading_text="Stacked, Auto-width Buttons",
            subheading_text="When stacked, auto-width buttons shrink to fit their content instead of stretching full width.",
            section_id="btnrow05-0000-0000-0000-000000000000",
            content_blocks=[
                {
                    "type": "button_row",
                    "id": "btnrow05-0000-0000-0000-000000000001",
                    "value": {
                        "orientation": "stacked",
                        "spacing": "",
                        "alignment": "",
                        "buttons": [
                            dict(buttons["primary"], id="btnrow05-0000-0000-0000-000000000002"),
                            dict(buttons["secondary"], id="btnrow05-0000-0000-0000-000000000003"),
                        ],
                        "supporting_text": "",
                        "auto_width_buttons": True,
                    },
                }
            ],
        ),
    ]


def get_buttons_with_layout_test_page() -> FreeFormPage2026:
    index_page = get_flare_blocks_docs_page()

    slug = "test-buttons-with-layout"
    page = get_or_create_page(
        FreeFormPage2026,
        slug=slug,
        parent=index_page,
        defaults={
            "title": "Buttons with Layout",
        },
    )

    blocks = get_buttons_with_layout_blocks()
    page.upper_content = with_fresh_ids(blocks)
    page.content = with_fresh_ids(blocks)
    page.docs = (
        "<p>The Buttons with Layout block groups 1–3 buttons in a horizontal row. "
        "Use <b>spacing</b> to add vertical margin above the row (small or large). "
        "Use <b>alignment</b> to left-align (start), right-align (end), or center (default) the buttons. "
        "Optional <b>supporting text</b> renders below the buttons. "
        "When <b>orientation</b> is stacked, enable <b>auto-width buttons</b> to shrink buttons to fit "
        "their content instead of stretching full width.</p>"
    )
    page.save_revision().publish()
    return page
