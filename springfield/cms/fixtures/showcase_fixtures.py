# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from springfield.cms.fixtures.base_fixtures import get_flare_blocks_docs_page, get_image_variants, get_or_create_page, get_placeholder_images
from springfield.cms.fixtures.button_fixtures import get_button_variants
from springfield.cms.models import FreeFormPage2026


def get_image_media() -> list[dict]:
    return [{"type": "image", "value": get_image_variants(), "id": "2026shm1-0000-0000-0000-000000000001"}]


def get_showcase_variants() -> list[dict]:
    image_media = get_image_media()
    buttons = get_button_variants()
    return [
        {
            "type": "showcase",
            "value": {
                "settings": {"layout": "default"},
                "headline": '<p data-block-key="2026sh1h">Showcase - Default Layout</p>',
                "description": '<p data-block-key="2026sh1x">The description sits under the headline. The default layout '
                "shows the image and caption side by side.</p>",
                "media": image_media,
                "caption_title": '<p data-block-key="2026sh1t">A caption can include a bold title</p>',
                "caption_description": '<p data-block-key="2026sh1d">The default layout places the image on one side '
                "with caption text beside it.</p>",
            },
            "id": "2026sh01-0000-0000-0000-000000000001",
        },
        {
            "type": "showcase",
            "value": {
                "settings": {"layout": "expanded"},
                "headline": '<p data-block-key="2026sh2h">Showcase - Expanded Layout</p>',
                "description": "",
                "media": image_media,
                "caption_title": "",
                "caption_description": '<p data-block-key="2026sh2d">The expanded layout gives more space to the image. '
                "No caption title in this variant.</p>",
            },
            "id": "2026sh01-0000-0000-0000-000000000002",
        },
        {
            "type": "showcase",
            "value": {
                "settings": {"layout": "full"},
                "headline": '<p data-block-key="2026sh3h">Showcase - Full Width Layout</p>',
                "description": '<p data-block-key="2026sh3x">The full-width layout lets the description and image span the whole container.</p>',
                "media": image_media,
                "caption_title": '<p data-block-key="2026sh3t">The caption title spans the full width too</p>',
                "caption_description": '<p data-block-key="2026sh3d">The full layout spans the entire width of the container.</p>',
            },
            "id": "2026sh01-0000-0000-0000-000000000003",
        },
        {
            "type": "showcase",
            "value": {
                "settings": {"layout": "default"},
                "headline": '<p data-block-key="2026sh4h">Showcase - With CTA</p>',
                "description": "",
                "media": image_media,
                "caption_title": "",
                "caption_description": "",
                "buttons": [dict(buttons["primary"], id="2026sh04-0000-0000-0000-000000000001")],
            },
            "id": "2026sh01-0000-0000-0000-000000000004",
        },
    ]


def get_showcase_test_page() -> FreeFormPage2026:
    get_placeholder_images()
    index_page = get_flare_blocks_docs_page()

    slug = "test-showcase"
    page = get_or_create_page(
        FreeFormPage2026,
        slug=slug,
        parent=index_page,
        defaults={
            "title": "Showcase",
        },
    )

    variants = get_showcase_variants()
    page.upper_content = variants
    page.content = variants
    page.docs = (
        "<p>The Showcase block highlights a single feature or product with a large media surface, an optional heading, and supporting copy.</p>"
    )
    page.save_revision().publish()
    return page
