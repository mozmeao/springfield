# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from springfield.cms.fixtures.base_fixtures import SHOW_TO_ALL, get_flare_pages_docs_page, get_or_create_page, get_placeholder_images, with_fresh_ids
from springfield.cms.fixtures.button_fixtures import get_button_variants
from springfield.cms.fixtures.snippet_fixtures import get_pre_footer_cta_form_snippet
from springfield.cms.models import DownloadIndexPage, DownloadPage


def get_image_media() -> list[dict]:
    placeholder_images = get_placeholder_images()
    return [
        {
            "type": "image",
            "value": {
                "image": placeholder_images.image.id,
                "image_alt": "A numbered grid, standing in for a real image",
                "settings": {
                    "dark_mode_image": placeholder_images.dark_image.id,
                    "mobile_image": None,
                    "dark_mode_mobile_image": None,
                },
            },
            "id": "dlm00001-0000-0000-0000-000000000001",
        }
    ]


def _illustration_card(card_id, eyebrow, headline, content, media, buttons):
    card_content = [
        {
            "type": "heading",
            "value": {"superheading_text": eyebrow, "heading_text": headline, "subheading_text": ""},
            "id": f"{card_id[:8]}-0000-0000-0000-000000000002",
        },
        {"type": "content", "value": content, "id": f"{card_id[:8]}-0000-0000-0000-000000000003"},
    ]
    if buttons:
        card_content.append(
            {
                "type": "buttons",
                "value": {"orientation": "horizontal", "spacing": "", "buttons": buttons, "supporting_text": ""},
                "id": f"{card_id[:8]}-0000-0000-0000-000000000004",
            }
        )
    return {
        "type": "card",
        "value": {
            "settings": {"variant": "", "align": "start", "expand_link": False, "show_to": SHOW_TO_ALL},
            "media": [{"type": "media", "value": media, "id": f"{card_id[:8]}-0000-0000-0000-000000000001"}],
            "content": card_content,
        },
        "id": card_id,
    }


def get_illustration_cards():
    image_media = get_image_media()
    buttons = get_button_variants()
    return [
        _illustration_card(
            card_id="ff4dd11d-fdab-42ec-aab5-0f96984e401a",
            eyebrow='<p data-block-key="4cj6k">AI</p>',
            headline='<p data-block-key="9elvq">Your favorite AI chatbot in your sidebar. </p>',
            content='<p data-block-key="hz26f">Conversations stay between you and your AI. </p>',
            media=image_media,
            buttons=[buttons["link"]],
        ),
        _illustration_card(
            card_id="0d6a3510-a4ff-48b4-8c09-7c9d8bfb649e",
            eyebrow='<p data-block-key="4cj6k">Privacy</p>',
            headline='<p data-block-key="9elvq">Your data stays where it belongs — with you. </p>',
            content='<p data-block-key="hz26f">Firefox doesn\'t exploit your data and is backed by a people-first foundation. </p>',
            media=image_media,
            buttons=[buttons["link"]],
        ),
        _illustration_card(
            card_id="3959911e-e9fa-40d6-a988-29c1b5e9fba8",
            eyebrow='<p data-block-key="4cj6k">Independence</p>',
            headline='<p data-block-key="9elvq">Billionaire-free and open source for over 20 years. </p>',
            content='<p data-block-key="hz26f">Since 2004, Firefox has been the independent choice.</p>',
            media=image_media,
            buttons=[buttons["link"]],
        ),
        _illustration_card(
            card_id="e659f716-d33d-4109-adb4-38dd0ac73257",
            eyebrow='<p data-block-key="4cj6k">Organization</p>',
            headline='<p data-block-key="9elvq">Get organized. Stay organized.</p>',
            content='<p data-block-key="hz26f">Browse smarter with vertical tabs, tab groups, sidebar access, PDF editing, and AI chat.</p>',
            media=image_media,
            buttons=[buttons["link"]],
        ),
    ]


def get_cards_list_section():
    buttons = get_button_variants()
    return {
        "type": "section",
        "value": {
            "settings": {"show_to": SHOW_TO_ALL, "anchor_id": ""},
            "heading": {
                "superheading_text": "",
                "heading_text": '<p data-block-key="7tmxz">Work confidently. </p><p data-block-key="4tohn">Browse privately.</p>',
                "subheading_text": "",
            },
            "content": [
                {
                    "type": "cards_list",
                    "value": {
                        "cards": get_illustration_cards(),
                    },
                    "id": "94800c97-3058-4d91-97fc-e46b068c291c",
                }
            ],
            "buttons": [buttons["ghost"]],
        },
        "id": "f69a5551-fe4c-4c06-be14-ae4f90e65d01",
    }


def get_pre_footer():
    snippet = get_pre_footer_cta_form_snippet()
    return {
        "type": "pre_footer_cta_form_snippet",
        "value": snippet.id,
        "id": "a02a8fd6-8195-43f1-a77d-ed6a652386b0",
    }


def get_download_index_page() -> DownloadIndexPage:
    index_page = get_flare_pages_docs_page()

    slug = "test-download-index-page"
    page = get_or_create_page(
        DownloadIndexPage,
        slug=slug,
        parent=index_page,
        defaults={
            "title": "Download Index",
        },
    )
    page.title = "Download Index"
    page.save_revision().publish()
    return page


def get_download_page(platform) -> DownloadPage:
    index_page = get_download_index_page()

    image, _, _, _ = get_placeholder_images()

    slug = f"test-download-page-{platform}"
    page = get_or_create_page(
        DownloadPage,
        slug=slug,
        parent=index_page,
        defaults={
            "title": f"Download Page Test - {platform.capitalize()}",
        },
    )

    page.platform = platform
    page.subheading = (
        '<p data-block-key="0b474f02">Every other major browser is owned by a company that makes money from your data. Firefox sets you free.</p>'
    )
    page.intro_footer_text = '<p data-block-key="intro-footer-text">A note under the hero — use it for OS requirements or version details.</p>'
    page.featured_image = image
    page.featured_image_alt = "A numbered grid, standing in for a real image"
    page.content = with_fresh_ids([get_cards_list_section()])
    page.pre_footer = [get_pre_footer()]
    page.save_revision().publish()
    return page


def get_huohu_download_page() -> DownloadPage:
    android_page = get_download_page("android")

    page = get_or_create_page(
        DownloadPage,
        slug="huohu",
        parent=android_page,
        defaults={
            "title": "Download 火狐 Firefox for Android",
        },
    )

    page.platform = "android"
    page.show_all_android_download_options = True
    page.title = "Download 火狐 Firefox for Android"
    page.search_description = "Get the official 火狐 Firefox for Android from Google Play, Xiaomi GetApps, Huawei AppGallery or as an APK."
    page.heading = '<p data-block-key="heading">Get the official 火狐 Firefox for Android</p>'
    page.subheading = '<p data-block-key="subheading">Download Firefox from a store you trust to get the latest version.</p>'
    page.content = with_fresh_ids([get_cards_list_section()])
    page.save_revision().publish()
    return page


def get_download_pages() -> dict:
    pages = {}
    for platform, _ in DownloadPage.PLATFORM_CHOICES:
        page = get_download_page(platform)
        pages[platform] = page
    pages["huohu"] = get_huohu_download_page()
    return pages
