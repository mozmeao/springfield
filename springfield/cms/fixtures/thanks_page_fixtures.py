# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from springfield.cms.fixtures.base_fixtures import get_flare_pages_docs_page, get_or_create_page, get_placeholder_images, with_fresh_ids
from springfield.cms.fixtures.block_factories import notification_block, show_to_value
from springfield.cms.fixtures.button_fixtures import get_button_variants
from springfield.cms.fixtures.snippet_fixtures import (
    get_banner_snippet,
    get_floating_qr_code_snippet,
    get_pre_footer_cta_form_snippet,
)
from springfield.cms.models import ThanksPage


def get_step_cards():
    placeholder_images = get_placeholder_images()
    return [
        {
            "type": "item",
            "value": {
                "settings": {"expand_link": False},
                "image": {
                    "image": placeholder_images.image.id,
                    "image_alt": "A numbered grid, standing in for a real image",
                    "settings": {
                        "dark_mode_image": None,
                        "mobile_image": None,
                        "dark_mode_mobile_image": None,
                    },
                },
                "eyebrow": "",
                "headline": '<p data-block-key="p1j6l">Open Firefox.dmg from your Downloads folder. </p>',
                "content": "",
                "buttons": [],
            },
            "id": "08a500f3-b13d-40ed-a212-01920cad2539",
        },
        {
            "type": "item",
            "value": {
                "settings": {"expand_link": False},
                "image": {
                    "image": placeholder_images.image.id,
                    "image_alt": "A numbered grid, standing in for a real image",
                    "settings": {
                        "dark_mode_image": None,
                        "mobile_image": None,
                        "dark_mode_mobile_image": None,
                    },
                },
                "eyebrow": "",
                "headline": '<p data-block-key="p1j6l">Drag the Firefox icon into your Applications folder.</p>',
                "content": "",
                "buttons": [],
            },
            "id": "1521a9ad-8edd-4541-a9ca-af7dcfe63823",
        },
        {
            "type": "item",
            "value": {
                "settings": {"expand_link": False},
                "image": {
                    "image": placeholder_images.image.id,
                    "image_alt": "A numbered grid, standing in for a real image",
                    "settings": {
                        "dark_mode_image": None,
                        "mobile_image": None,
                        "dark_mode_mobile_image": None,
                    },
                },
                "eyebrow": "",
                "headline": '<p data-block-key="p1j6l">Open your Applications folder and drag Firefox to your dock.</p>',
                "content": "",
                "buttons": [],
            },
            "id": "d9bb2e92-34d1-40a2-9b2d-bd4df9e53f49",
        },
    ]


def get_windows_section():
    return {
        "type": "section",
        "value": {
            "settings": {
                "show_to": {
                    "platforms": ["windows"],
                    "firefox": "",
                    "auth_state": "",
                    "default_browser": "",
                },
                "anchor_id": "",
            },
            "heading": {
                "superheading_text": "Windows Users",
                "heading_text": '<p data-block-key="x4k4z">Thank you for downloading Firefox!</p>',
                "subheading_text": '<p data-block-key="hablc">This section will only show to Windows users.</p>',
            },
            "content": [],
            "buttons": [],
        },
        "id": "9304b845-491a-4a12-8be3-42c783504a4d",
    }


def get_linux_section():
    return {
        "type": "section",
        "value": {
            "settings": {
                "show_to": {
                    "platforms": ["linux"],
                    "firefox": "",
                    "auth_state": "",
                    "default_browser": "",
                },
                "anchor_id": "",
            },
            "heading": {
                "superheading_text": "Linux Users",
                "heading_text": '<p data-block-key="x4k4z">Almost there!</p>',
                "subheading_text": '<p data-block-key="hablc">This section will only show to Linux users.</p>',
            },
            "content": [],
            "buttons": [],
        },
        "id": "9304b845-491a-4a12-8be3-42c783504a4d",
    }


def get_unsupported_section():
    return {
        "type": "section",
        "value": {
            "settings": {
                "show_to": {
                    "platforms": ["unsupported"],
                    "firefox": "",
                    "auth_state": "",
                    "default_browser": "",
                },
                "anchor_id": "",
            },
            "heading": {
                "superheading_text": "Unsupported OS Users",
                "heading_text": '<p data-block-key="x4k4z">Your download was interrupted. But all is not lost.</p>',
                "subheading_text": '<p data-block-key="hablc">This section will only show to Unsupported OS users.</p>',
            },
            "content": [],
            "buttons": [],
        },
        "id": "9304b845-491a-4a12-8be3-42c783504a4d",
    }


def get_other_os_section():
    return {
        "type": "section",
        "value": {
            "settings": {
                "show_to": {
                    "platforms": ["other-os", "android", "ios"],
                    "firefox": "",
                    "auth_state": "",
                    "default_browser": "",
                },
                "anchor_id": "",
            },
            "heading": {
                "superheading_text": "Other OS Users",
                "heading_text": '<p data-block-key="x4k4z">Thank you for downloading Firefox!</p>',
                "subheading_text": '<p data-block-key="hablc">This section will only show to Other OS users.</p>',
            },
            "content": [],
            "buttons": [],
        },
        "id": "9304b845-491a-4a12-8be3-42c783504a4d",
    }


def get_mac_section():
    buttons = get_button_variants()

    return {
        "type": "section",
        "value": {
            "settings": {
                "show_to": {
                    "platforms": ["osx"],
                    "firefox": "",
                    "auth_state": "",
                    "default_browser": "",
                },
                "anchor_id": "",
            },
            "heading": {
                "superheading_text": "Mac Users",
                "heading_text": '<p data-block-key="x4k4z">Thank you for downloading Firefox!</p>',
                "subheading_text": '<p data-block-key="hablc">Follow these steps to get Firefox set up. </p>',
            },
            "content": [
                {
                    "type": "step_cards",
                    "value": {
                        "cards": get_step_cards(),
                    },
                    "id": "6c4804d1-4129-43cc-aba9-d9500c8e6b97",
                }
            ],
            "buttons": [buttons["link"]],
        },
        "id": "9304b845-491a-4a12-8be3-42c783504a4d",
    }


def get_banner():
    banner = get_banner_snippet()
    return {
        "type": "banner_snippet",
        "value": banner.id,
        "id": "06205a14-6232-4fa6-bdf6-8899f15b1dbf",
    }


def get_download_support():
    return {"type": "download_support", "value": None, "id": "d3f5e8c4-3f4e-4c2e-9f4a-1c2b5e6d7f8a"}


def get_notification_with_headline():
    return notification_block(block_id="thnksnt1", message="Firefox is free and always will be.", show_to=show_to_value(), headline="Good to know")


def get_notification_without_headline():
    return notification_block(block_id="thnksnt2", message="This page is also available in other languages.", show_to=show_to_value())


def get_thanks_page() -> ThanksPage:
    index_page = get_flare_pages_docs_page()

    image, _, _, _ = get_placeholder_images()

    get_pre_footer_cta_form_snippet()
    get_floating_qr_code_snippet()

    notification = [
        get_notification_with_headline(),
        get_notification_without_headline(),
    ]

    content = [
        get_windows_section(),
        get_mac_section(),
        get_linux_section(),
        get_unsupported_section(),
        get_other_os_section(),
        get_download_support(),
        get_banner(),
    ]

    page = get_or_create_page(
        ThanksPage,
        slug="test-thanks-page",
        parent=index_page,
        defaults={
            "title": "Thanks Page",
            "notification": notification,
            "content": content,
        },
    )

    page.show_floating_qr_code_snippet = True
    page.platform = "linux"
    page.subheading = (
        '<p data-block-key="0b474f02">Every other major browser is owned by a company that makes money from your data. Firefox sets you free.</p>'
    )
    page.intro_footer_text = '<p data-block-key="intro-footer-text">A note under the hero — use it for OS requirements or version details.</p>'
    page.featured_image = image
    page.notification = with_fresh_ids(notification)
    page.content = with_fresh_ids(content)
    page.save_revision().publish()
    return page
