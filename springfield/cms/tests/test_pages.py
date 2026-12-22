# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import json
from unittest import mock

from django.conf import settings
from django.contrib import messages
from django.contrib.messages import get_messages
from django.contrib.messages.middleware import MessageMiddleware
from django.contrib.sessions.middleware import SessionMiddleware
from django.core.exceptions import ValidationError
from django.urls import reverse

import pytest
from bs4 import BeautifulSoup
from wagtail import hooks
from wagtail.models import Site

from springfield.cms.block_helpers import page_start_errors
from springfield.cms.blocks import UI_TOUR_CLASSES, UITOUR_BUTTON_SMART_WINDOW
from springfield.cms.fixtures.base_fixtures import get_article_index_test_page
from springfield.cms.fixtures.block_factories import notification_block, show_to_value
from springfield.cms.fixtures.browser_comparison_table_fixtures import get_browser_comparison_table_variants
from springfield.cms.fixtures.button_fixtures import get_buttons_test_page
from springfield.cms.fixtures.homepage_fixtures import get_home_test_page
from springfield.cms.fixtures.smart_window_page_fixtures import (
    get_smart_window_illustration_cards,
    get_smart_window_line_cards,
    get_smart_window_sliding_carousel,
    get_smart_window_test_page,
    get_smart_window_testimonial_cards,
)
from springfield.cms.fixtures.snippet_fixtures import get_banner_snippet
from springfield.cms.fixtures.thanks_page_fixtures import get_download_support
from springfield.cms.middleware import CurrentRequestMiddleware
from springfield.cms.models import (
    ArticleDetailPage,
    ArticleIndexPage,
    FreeFormPage2026,
    ReferralHubPage,
    SmartWindowExplainerPage,
    SmartWindowPage,
    ThanksPage,
)
from springfield.cms.models.base import MarketingAttributionMode
from springfield.cms.tests.factories import WhatsNewIndexPageFactory, WhatsNewPage2026Factory
from springfield.cms.wagtail_hooks import warn_about_leading_conditional_blocks


@pytest.fixture
def smart_window_page(index_page, placeholder_images) -> SmartWindowPage:
    return get_smart_window_test_page()


@pytest.fixture
def article_detail_page_with_body_image(minimal_site, placeholder_images) -> ArticleDetailPage:
    """An ArticleDetailPage with two image groups (featured_image and image)."""
    image, *_ = placeholder_images
    page = ArticleDetailPage(
        slug="test-article-detail-page",
        title="Test Article Detail Page",
        featured_image=image,
        featured_image_alt="A numbered grid, standing in for a real image",
        image=image,
        image_alt="A numbered grid, standing in for a real image",
    )
    minimal_site.root_page.add_child(instance=page)
    page.save_revision().publish()
    return page


@pytest.fixture
def article_in_illustration_card_index(minimal_site, placeholder_images) -> tuple[ArticleIndexPage, ArticleDetailPage]:
    """A non-featured ArticleDetailPage inside an illustration-card ArticleIndexPage.
    The illustration card is the only place where featured_image is rendered."""
    image, *_ = placeholder_images
    index_page = get_article_index_test_page()
    index_page.index_card_type = ArticleIndexPage.INDEX_CARD_ILLUSTRATION
    index_page.save_revision().publish()

    article = ArticleDetailPage(
        slug="test-illustration-article",
        title="Test Illustration Article",
        featured=False,
        featured_image=image,
        featured_image_alt="A numbered grid, standing in for a real image",
        image=image,
        image_alt="A numbered grid, standing in for a real image",
    )
    index_page.add_child(instance=article)
    article.save_revision().publish()
    return index_page, article


@pytest.fixture
def free_form_page(minimal_site) -> FreeFormPage2026:
    root_page = minimal_site.root_page
    page = FreeFormPage2026(slug="test-stub-attribution", title="Test Stub Attribution Page")
    root_page.add_child(instance=page)
    page.save_revision().publish()
    return page


# FreeFormPage2026 Navigation Options


@pytest.mark.django_db
@pytest.mark.parametrize("show_navigation", [True, False])
def test_show_navigation(free_form_page: FreeFormPage2026, rf, show_navigation):
    page = free_form_page
    page.show_navigation = show_navigation

    response = page.serve(rf.get(page.get_full_url()))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")
    header = soup.find("header", class_="fl-header")
    assert header

    assert ("fl-header-no-menu" in header.get("class", [])) == (not show_navigation)
    assert bool(soup.find("nav", class_="fl-nav")) == show_navigation


@pytest.mark.django_db
@pytest.mark.parametrize("show_nav_cta", [True, False])
def test_show_nav_cta(free_form_page: FreeFormPage2026, rf, show_nav_cta):
    page = free_form_page
    page.show_nav_cta = show_nav_cta

    response = page.serve(rf.get(page.get_full_url()))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")
    nav_cta_wraps = soup.find_all("div", class_="nav-cta-wrap")
    assert nav_cta_wraps

    for nav_cta_wrap in nav_cta_wraps:
        assert ("hide-cta-on-desktop" in nav_cta_wrap.get("class", [])) == (not show_nav_cta)


# Page theme


@pytest.mark.django_db
def test_page_theme_sets_theme_to_body_class(free_form_page: FreeFormPage2026, rf):
    page = free_form_page
    page.theme = "enterprise"
    response = page.serve(rf.get(page.get_full_url()))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")
    body_el = soup.find("body")
    assert body_el
    assert "fl-theme-enterprise" in body_el.get("class", [])


@pytest.mark.django_db
def test_page_theme_adds_theme_css_bundle(free_form_page: FreeFormPage2026, rf):
    page = free_form_page
    page.theme = "enterprise"
    response = page.serve(rf.get(page.get_full_url()))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")
    head_el = soup.find("head")
    assert head_el
    links = head_el.find_all("link", rel="stylesheet")
    assert any(link.get("href", "").endswith("/media/css/flare-theme-enterprise.css") for link in links)


@pytest.mark.django_db
def test_empty_page_theme_does_not_set_body_class(free_form_page: FreeFormPage2026, rf):
    page = free_form_page
    response = page.serve(rf.get(page.get_full_url()))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")
    body_el = soup.find("body")
    assert body_el
    assert "fl-theme-" not in " ".join(body_el.get("class", []))


@pytest.mark.django_db
def test_page_theme_does_not_add_theme_css_bundle(free_form_page: FreeFormPage2026, rf):
    page = free_form_page
    response = page.serve(rf.get(page.get_full_url()))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")
    head_el = soup.find("head")
    assert head_el
    links = head_el.find_all("link", rel="stylesheet")
    assert not any("/media/css/flare-theme-" in link.get("href", "") for link in links)


# Showcase tabs


@pytest.mark.django_db
@pytest.mark.parametrize("field_name", ["upper_content", "content"])
def test_showcase_tab_renders_browser_comparison_table(free_form_page: FreeFormPage2026, rf, placeholder_images, field_name):
    page = free_form_page
    table = get_browser_comparison_table_variants()[0]
    tabs = {"section_id": "compare", "tabs": [{"tab_name": "Firefox vs Brave", "browser_comparison_table": [table]}]}
    showcase = {
        "settings": {"layout": "default"},
        "headline": '<p data-block-key="sctab1">Firefox vs your current browser</p>',
        "media": [{"type": "tabs", "value": tabs, "id": "sctab000-0000-0000-0000-000000000001"}],
    }
    setattr(page, field_name, [{"type": "showcase", "value": showcase, "id": "sctab000-0000-0000-0000-000000000002"}])
    page.save()

    response = page.serve(rf.get(page.get_full_url()))
    soup = BeautifulSoup(response.content, "html.parser")

    tabs_box = soup.select_one(".fl-showcase .fl-media-tabs .fl-tabs")
    assert "fl-force-dark-theme" in tabs_box["class"]

    tab_panel = tabs_box.select_one(".fl-tab")
    assert tab_panel
    assert tab_panel.find("div", class_="fl-browser-comparison-table-wrapper")


@pytest.mark.parametrize(
    "page_class, field_name, offers_referral_blocks",
    [
        (FreeFormPage2026, "upper_content", False),
        (FreeFormPage2026, "content", False),
        (ReferralHubPage, "upper_content", True),
    ],
)
def test_showcase_tab_referral_blocks(page_class, field_name, offers_referral_blocks):
    stream_block = page_class._meta.get_field(field_name).stream_block
    tab_block = stream_block.child_blocks["showcase"].child_blocks["media"].child_blocks["tabs"].child_blocks["tabs"].child_block

    assert ("referral_controls" in tab_block.child_blocks) is offers_referral_blocks
    assert ("impact_dash" in tab_block.child_blocks) is offers_referral_blocks
    assert "browser_comparison_table" in tab_block.child_blocks


# Stub Attribution Campaign


@pytest.mark.django_db
@pytest.mark.parametrize(
    "mode,value,expected_attr",
    [
        ("default", "my-campaign", "data-stub-attribution-campaign"),
        ("override", "my-campaign", "data-stub-attribution-campaign-override"),
        ("force", "my-campaign", "data-stub-attribution-campaign-force"),
    ],
)
def test_stub_attribution_html_attribute(free_form_page: FreeFormPage2026, rf, mode, value, expected_attr):
    """Each mode renders exactly one data-stub-attribution-* attribute on <html>."""
    page = free_form_page
    page.stub_attr_utm_campaign_mode = mode
    page.stub_attr_utm_campaign_value = value

    response = page.serve(rf.get(page.get_full_url()))
    assert response.status_code == 200

    html_el = BeautifulSoup(response.content, "html.parser").find("html")
    all_attrs = {
        "data-stub-attribution-campaign",
        "data-stub-attribution-campaign-override",
        "data-stub-attribution-campaign-force",
    }
    assert html_el.get(expected_attr) == value
    for other in all_attrs - {expected_attr}:
        assert html_el.get(other) is None


@pytest.mark.django_db
@pytest.mark.parametrize(
    "mode,value",
    [
        ("override", ""),  # value missing
        ("", "my-campaign"),  # mode missing
        ("", ""),  # neither set
    ],
)
def test_stub_attribution_not_rendered_when_incomplete(free_form_page: FreeFormPage2026, rf, mode, value):
    """No stub-attribution attribute is added unless both mode and value are present."""
    page = free_form_page
    page.stub_attr_utm_campaign_mode = mode
    page.stub_attr_utm_campaign_value = value

    response = page.serve(rf.get(page.get_full_url()))
    html_el = BeautifulSoup(response.content, "html.parser").find("html")
    assert html_el.get("data-stub-attribution-campaign") is None
    assert html_el.get("data-stub-attribution-campaign-override") is None
    assert html_el.get("data-stub-attribution-campaign-force") is None


@pytest.mark.django_db
def test_stub_attribution_rate_omitted_on_whats_new_page(minimal_site, rf, settings):
    """An in-product page renders no sampling rate, which the attribution JS reads as 0."""
    settings.STUB_ATTRIBUTION_RATE = 1
    index = WhatsNewIndexPageFactory(parent=minimal_site.root_page)
    page = WhatsNewPage2026Factory(parent=index)

    response = page.serve(rf.get(page.get_full_url()))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")
    assert soup.find("html").get("data-stub-attribution-rate") is None
    assert any("mobile-attribution" in script["src"] for script in soup.find_all("script", src=True))


@pytest.mark.django_db
def test_stub_attribution_rate_rendered_on_free_form_page(free_form_page: FreeFormPage2026, rf, settings):
    settings.STUB_ATTRIBUTION_RATE = 1

    response = free_form_page.serve(rf.get(free_form_page.get_full_url()))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")
    assert soup.find("html").get("data-stub-attribution-rate") == "1"


@pytest.mark.django_db
def test_get_utm_campaign_uses_stub_value(free_form_page: FreeFormPage2026):
    page = free_form_page
    page.stub_attr_utm_campaign_mode = "override"
    page.stub_attr_utm_campaign_value = "my-campaign"
    assert page.get_utm_campaign() == "my-campaign"


@pytest.mark.django_db
def test_get_utm_campaign_falls_back_to_slug(free_form_page: FreeFormPage2026):
    page = free_form_page
    assert page.get_utm_campaign() == page.slug


# Experiment Sample Rate


@pytest.mark.django_db
def test_experiment_sample_rate_html_attributes_and_bundle(free_form_page: FreeFormPage2026, rf):
    """A page with a sample rate gets the data attributes on <html> and loads the
    sample-rate JS bundle in the head."""
    page = free_form_page
    page.content = [notification_block(block_id="samp0001", message="Sample rate test", show_to=show_to_value(sample_rate=10))]

    response = page.serve(rf.get(page.get_full_url()))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")
    html_el = soup.find("html")
    assert html_el.get("data-experiment-sample-rate") == "10"
    assert html_el.get("data-experiment-id") == page.slug
    assert soup.find("script", src=lambda src: src and "flare-sample-rate" in src)


@pytest.mark.django_db
def test_experiment_sample_rate_not_rendered_without_a_rate(free_form_page: FreeFormPage2026, rf):
    page = free_form_page

    response = page.serve(rf.get(page.get_full_url()))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")
    html_el = soup.find("html")
    assert html_el.get("data-experiment-sample-rate") is None
    assert html_el.get("data-experiment-id") is None
    assert not soup.find("script", src=lambda src: src and "flare-sample-rate" in src)


# Smart Window Page


@pytest.mark.django_db
def test_smart_window_page_not_firefox_in_supported_geo(smart_window_page: SmartWindowPage, rf):
    """Not-Firefox branch (in supported geo): shows download button, copy link, and post-download instructions."""
    page = smart_window_page
    page.show_smart_window_button = "all"
    request = rf.get(page.get_full_url())
    response = page.serve(request)
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")

    # Hero: heading and featured image
    assert soup.find("h1", class_="fl-heading")
    assert soup.find("div", class_="fl-smart-window-intro-featured-image")

    # Intro Download Firefox button
    download_btn = soup.find("a", {"data-cta-position": "intro-download"})
    assert download_btn
    assert download_btn.get_text(strip=True) == page.download_button_label
    assert download_btn["data-cta-uid"] == str(page.intro_download_button_uid)
    assert download_btn["data-cta-text"] == page.download_button_label

    # Nav Download Firefox button
    download_btn = soup.find("a", {"data-cta-position": "nav"})
    assert download_btn
    assert download_btn.get_text(strip=True) == page.download_button_label
    assert download_btn["data-cta-uid"] == str(page.nav_download_button_uid)
    assert download_btn["data-cta-text"] == page.download_button_label

    # Copy-to-clipboard button
    copy_btns = soup.find_all("button", {"data-js": "fl-copy-to-clipboard"})
    assert len(copy_btns) >= 1
    copy_btn = copy_btns[0]
    assert copy_btn.find("span", class_="fl-copy-to-clipboard-label").get_text(strip=True) == page.copy_to_clipboard_label
    assert copy_btn["data-label-success"] == page.copy_success_label
    assert copy_btn["data-copy-value"] == page.get_full_url()

    # Post-download instructions
    post_download_els = soup.find_all("p", class_="fl-post-download-instructions")
    assert len(post_download_els) >= 1
    post_download_text = BeautifulSoup(page.post_download_instructions, "html.parser").get_text()
    assert post_download_text in post_download_els[0].get_text()


@pytest.mark.django_db
def test_smart_window_page_not_firefox_in_unsupported_geo(smart_window_page: SmartWindowPage, rf):
    """Not-Firefox branch (in unsupported geo): shows waitlist form."""
    page = smart_window_page
    page.show_smart_window_button = "never"
    request = rf.get(page.get_full_url())
    response = page.serve(request)
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")

    # Hero: heading and featured image
    assert soup.find("h1", class_="fl-heading")
    assert soup.find("div", class_="fl-smart-window-intro-featured-image")

    # Download Firefox button
    download_btn = soup.find("a", {"data-cta-position": "intro-download"})
    assert not download_btn

    # Copy-to-clipboard button
    copy_btns = soup.find_all("button", {"data-js": "fl-copy-to-clipboard"})
    assert not copy_btns

    # Post-download instructions
    post_download_els = soup.find_all("p", class_="fl-post-download-instructions")
    assert not post_download_els

    # Waitlist form
    form = soup.find("form", {"data-testid": "newsletter-form"})
    assert form
    assert form["action"] == settings.BASKET_SUBSCRIBE_URL
    newsletter_checkbox = form.find("input", {"name": "newsletters", "type": "checkbox"})
    assert newsletter_checkbox
    assert newsletter_checkbox["value"] == "smart-window-waitlist"


@pytest.mark.django_db
def test_smart_window_page_firefox_old(smart_window_page: SmartWindowPage, rf):
    """Firefox <= 149 branch: shows update instructions, update button, copy link, and post-download instructions."""
    page = smart_window_page
    page.show_smart_window_button = "all"
    request = rf.get(page.get_full_url())
    response = page.serve(request)
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")

    # Update container: rendered by <include:conditional-display max_version="149">
    # which produces a div.conditional-display.condition-fx-version with data-max-version
    update_container = soup.find("div", attrs={"data-max-version": True})
    assert update_container

    # Update instructions text
    update_instructions_el = update_container.find("p", class_="fl-update-instructions")
    assert update_instructions_el
    update_instructions_text = BeautifulSoup(page.update_instructions, "html.parser").get_text()
    assert update_instructions_text in update_instructions_el.get_text()

    # Update button
    update_btn = update_container.find("a", {"data-cta-position": "intro-update"})
    assert update_btn
    assert update_btn.get_text(strip=True) == page.update_button_label
    assert update_btn["href"] == page.update_link

    # Copy-to-clipboard in update branch
    update_copy_btn = update_container.find("button", {"data-js": "fl-copy-to-clipboard"})
    assert update_copy_btn
    assert update_copy_btn.find("span", class_="fl-copy-to-clipboard-label").get_text(strip=True) == page.copy_to_clipboard_label
    assert update_copy_btn["data-label-success"] == page.copy_success_label

    # Post-download instructions in update branch
    update_post_instructions_el = update_container.find("p", class_="fl-post-download-instructions")
    assert update_post_instructions_el
    post_download_text = BeautifulSoup(page.post_download_instructions, "html.parser").get_text()
    assert post_download_text in update_post_instructions_el.get_text()


@pytest.mark.django_db
def test_smart_window_page_firefox_new(smart_window_page: SmartWindowPage, rf):
    """Firefox >= 150 branch: shows UITour buttons (nav + intro), no form."""
    page = smart_window_page
    page.show_smart_window_button = "all"
    request = rf.get(page.get_full_url())
    response = page.serve(request)
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")

    # No newsletter form in this state
    assert not soup.find("form", {"data-testid": "newsletter-form"})

    uitour_buttons = soup.find_all("button", class_=UI_TOUR_CLASSES[UITOUR_BUTTON_SMART_WINDOW])
    uitour_by_ids = {btn["data-cta-uid"]: btn for btn in uitour_buttons}

    # Nav UITour button
    nav_btn = uitour_by_ids.get(str(page.nav_button_uid))
    assert nav_btn
    assert nav_btn["data-cta-position"] == "nav"
    assert nav_btn.get_text(strip=True) == page.smart_window_button_label

    # Intro UITour button
    intro_btn = uitour_by_ids.get(str(page.intro_button_uid))
    assert intro_btn
    assert intro_btn["data-cta-position"] == "intro-smart-window"
    assert intro_btn.get_text(strip=True) == page.smart_window_button_label


@pytest.mark.django_db
def test_smart_window_page_waitlist_form(smart_window_page: SmartWindowPage, rf):
    """Waitlist form branch (show_smart_window_button="never"): form fields and feedback elements."""
    page = smart_window_page
    page.show_smart_window_button = "never"
    request = rf.get(page.get_full_url())
    response = page.serve(request)
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")

    form = soup.find("form", {"data-testid": "newsletter-form"})
    assert form
    assert form["id"] == "newsletter-form"
    assert settings.BASKET_SUBSCRIBE_URL in form["action"]

    # Newsletter id hidden checkbox
    newsletter_checkbox = form.find("input", {"name": "newsletters", "type": "checkbox"})
    assert newsletter_checkbox
    assert newsletter_checkbox["value"] == "smart-window-waitlist"

    # Language hidden input
    lang_input = form.find("input", {"id": "id_lang", "name": "lang"})
    assert lang_input
    assert lang_input["value"] == "en"

    # Email input
    email_input = form.find("input", {"data-testid": "newsletter-email-input"})
    assert email_input
    assert email_input["name"] == "email"
    assert email_input["type"] == "email"

    # Thanks message (hidden by default)
    thanks = soup.find(attrs={"data-testid": "newsletter-thanks-message"})
    assert thanks
    assert "hidden" in thanks.get("class", [])

    # Error message (hidden by default)
    error = soup.find(attrs={"data-testid": "newsletter-error-message"})
    assert error
    assert "hidden" in error.get("class", [])


@pytest.mark.django_db
def test_smart_window_page_content_blocks(smart_window_page: SmartWindowPage, rf):
    """Page content blocks: sliding carousel, line cards, illustration cards, testimonial cards."""
    carousel_fixture = get_smart_window_sliding_carousel()
    line_cards_fixture = get_smart_window_line_cards()
    illustration_cards_fixture = get_smart_window_illustration_cards()
    testimonial_cards_fixture = get_smart_window_testimonial_cards()
    page = smart_window_page
    page.show_smart_window_button = "never"
    request = rf.get(page.get_full_url())
    response = page.serve(request)

    soup = BeautifulSoup(response.content, "html.parser")
    content_region = soup.find("div", class_="fl-split-page-lower")
    assert content_region

    # Sliding carousel: 5 slides
    carousel_el = content_region.find("div", class_="fl-sliding-carousel")
    assert carousel_el
    slides_data = carousel_fixture["value"]["slides"]
    controls = carousel_el.find_all("li", class_="fl-sliding-carousel-control")
    slide_panels = carousel_el.find_all("div", class_="fl-sliding-carousel-slide")
    assert len(controls) == len(slides_data) == 5
    assert len(slide_panels) == 5

    for i, slide in enumerate(slides_data):
        heading_text = BeautifulSoup(slide["value"]["heading"]["heading_text"], "html.parser").get_text()
        heading_el = controls[i].find(class_="fl-sliding-carousel-heading-text")
        assert heading_el and heading_text in heading_el.get_text()
        assert heading_el.name == "h2"

    # Line cards: 2 cards, no buttons
    article_list = content_region.find("div", class_="fl-stacked-article-list")
    assert article_list
    card_els = article_list.find_all("article", class_="fl-article-item")
    line_cards_data = line_cards_fixture["value"]["cards"]
    assert len(card_els) == len(line_cards_data) == 2

    for i, card in enumerate(line_cards_data):
        headline_text = BeautifulSoup(card["value"]["headline"], "html.parser").get_text()
        assert headline_text in card_els[i].get_text()
        assert not card_els[i].find("a", class_="fl-button")

    # Illustration and testimonial cards render in fl-card-grid
    card_grids = content_region.find_all("div", class_="fl-card-grid")
    assert len(card_grids) == 2

    illustration_cards_data = illustration_cards_fixture["value"]["cards"]
    illustration_grid = card_grids[0]
    illustration_card_els = illustration_grid.find_all("article")
    assert len(illustration_card_els) == len(illustration_cards_data) == 3

    for i, card in enumerate(illustration_cards_data):
        heading_block = next(b for b in card["value"]["content"] if b["type"] == "heading")
        headline_text = BeautifulSoup(heading_block["value"]["heading_text"], "html.parser").get_text()
        assert headline_text in illustration_card_els[i].get_text()

    testimonial_cards_data = testimonial_cards_fixture["value"]["cards"]
    testimonial_grid = card_grids[1]
    assert "fl-card-grid-scroll" in testimonial_grid.get("class", [])
    testimonial_card_els = testimonial_grid.find_all("article", class_="fl-card")
    assert len(testimonial_card_els) == len(testimonial_cards_data) == 6

    for i, card in enumerate(testimonial_cards_data):
        testimonial_block = next(b for b in card["value"]["content"] if b["type"] == "testimonial")
        attribution_text = BeautifulSoup(testimonial_block["value"]["attribution"], "html.parser").get_text()
        assert attribution_text in testimonial_card_els[i].get_text()


@pytest.mark.django_db
def test_smart_window_v_product_redirects_to_start(smart_window_page: SmartWindowPage, rf):
    """Visiting /smart-window/?v=product returns a 302 to /smart-window/start/."""
    page = smart_window_page
    explainer_page = SmartWindowExplainerPage(slug="start", title="Start")
    page.add_child(instance=explainer_page)
    explainer_page.save_revision().publish()
    request = rf.get(page.get_full_url(), {"v": "product"})
    response = page.serve(request)
    assert response.status_code == 302
    assert response["Location"] == explainer_page.get_url()


@pytest.mark.django_db
def test_smart_window_without_v_product_serves_normally(smart_window_page: SmartWindowPage, rf):
    """Visiting /smart-window/ without ?v=product serves the page normally."""
    page = smart_window_page
    request = rf.get(page.get_full_url())
    response = page.serve(request)
    assert response.status_code == 200
    request = rf.get(page.get_full_url() + "?v=other")
    response = page.serve(request)
    assert response.status_code == 200


@pytest.mark.django_db
@pytest.mark.parametrize(
    "show_button,country,expected",
    [
        ("all", "US", True),
        ("all", "DE", True),
        ("all", None, True),
        ("allowed_territories", "US", True),
        ("allowed_territories", "CA", True),
        ("allowed_territories", "FR", True),
        ("allowed_territories", "GB", True),
        ("allowed_territories", "DE", False),
        ("allowed_territories", None, False),
        ("never", "US", False),
        ("never", None, False),
    ],
)
def test_smart_window_show_try_smart_window(smart_window_page: SmartWindowPage, rf, show_button, country, expected):
    page = smart_window_page
    page.show_smart_window_button = show_button

    with mock.patch("springfield.cms.models.pages.get_country_from_request", return_value=country):
        request = rf.get(page.get_full_url())
        response = page.serve(request)

    soup = BeautifulSoup(response.content, "html.parser")

    form = soup.find("form", {"data-testid": "newsletter-form"})
    nav_button = soup.find("button", {"data-cta-uid": str(page.nav_button_uid)})
    intro_button = soup.find("button", {"data-cta-uid": str(page.intro_button_uid)})

    if expected:
        assert nav_button, f"Expected nav UITour button for show_button={show_button!r}, country={country!r}"
        assert intro_button, f"Expected intro UITour button for show_button={show_button!r}, country={country!r}"
        assert not form, f"Expected no form for show_button={show_button!r}, country={country!r}"
    else:
        assert form, f"Expected form for show_button={show_button!r}, country={country!r}"
        assert not nav_button, f"Expected no nav UITour button for show_button={show_button!r}, country={country!r}"
        assert not intro_button, f"Expected no intro UITour button for show_button={show_button!r}, country={country!r}"


# Smart Window Page marketing attribution


@pytest.mark.django_db
def test_smart_window_marketing_attribution_off_by_default(smart_window_page: SmartWindowPage, rf):
    """With the flag off the page is unchanged: no promoted-page markup, no opt-out checkbox."""
    page = smart_window_page
    page.show_smart_window_button = "all"

    response = page.serve(rf.get(page.get_full_url()))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")

    assert soup.find("html").get("data-promoted-page", "").lower() != "true"
    assert not soup.find("meta", {"name": "robots"})
    assert not soup.find_all("label", class_="marketing-opt-out-checkbox-label")


# ThanksPage notification field


@pytest.mark.django_db
def test_thanks_page_renders_notification_field_above_content(minimal_site, rf):
    """The notification field renders between the auto-download notification and
    content, and its headline doesn't consume the page's first heading level."""
    page = ThanksPage(
        slug="test-thanks-notification",
        title="Test Thanks Notification",
        notification=[
            notification_block(block_id="thnot001", message="Your download should begin shortly.", show_to=show_to_value(), headline="Thanks!")
        ],
        content=[
            {
                "type": "section",
                "value": {
                    "settings": {"show_to": show_to_value()},
                    "heading": {"heading_text": "<p>Set up Firefox</p>"},
                    "content": [],
                    "buttons": [],
                },
            },
            get_download_support(),
        ],
    )
    minimal_site.root_page.add_child(instance=page)
    page.save_revision().publish()

    response = page.serve(rf.get(page.get_full_url()))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")
    main = soup.find("div", class_="fl-main")

    # ThanksPage always renders its own hardcoded auto-download notification above the
    # notification field, so this looks for the one built from the notification field.
    notifications = main.find_all("div", class_="fl-notification")
    notification = next((div for div in notifications if "Your download should begin shortly." in div.get_text()), None)
    assert notification, "Notification field should render on ThanksPage"
    assert "Thanks!" in notification.get_text()

    heading = main.find("h1")
    assert heading and heading.get_text(strip=True) == "Set up Firefox", "Notification's headline must not take the h1 slot"

    rendered_main = str(main)
    assert rendered_main.index("Your download should begin shortly.") < rendered_main.index("Set up Firefox")


@pytest.mark.django_db
def test_thanks_page_allows_at_most_two_notifications():
    """ThanksPage.notification is capped at two blocks by the field's max_num."""
    notification_field = ThanksPage.get_edit_handler().get_form_class().base_fields["notification"]

    def notifications(count):
        page = ThanksPage()
        page.notification = [
            notification_block(block_id=f"cap{index:04d}", message=f"Notice {index}.", show_to=show_to_value()) for index in range(count)
        ]
        return page.notification

    notification_field.clean(notifications(0))
    notification_field.clean(notifications(1))
    notification_field.clean(notifications(2))

    with pytest.raises(ValidationError):
        notification_field.clean(notifications(3))


@pytest.mark.django_db
def test_smart_window_marketing_attribution_renders_promoted_markup(smart_window_page: SmartWindowPage, rf):
    page = smart_window_page
    page.show_smart_window_button = "all"
    page.marketing_attribution_mode = MarketingAttributionMode.ALWAYS

    response = page.serve(rf.get(page.get_full_url()))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")

    assert soup.find("html")["data-promoted-page"].lower() == "true"
    assert soup.find("meta", {"name": "robots"})["content"] == "noindex,follow"

    # One checkbox for the page, a sibling of the intro button row rather than nested in a
    # button, so it can sit centred beneath both buttons.
    labels = soup.find_all("label", class_="marketing-opt-out-checkbox-label")
    assert len(labels) == 1
    label = labels[0]
    # Rendered hidden; the JS decides whether to reveal it.
    assert "hidden" in label.get("class", [])
    assert label.find("input", class_="marketing-opt-out-checkbox-input")

    button_row = soup.find("div", class_="fl-buttons")
    assert label.parent is button_row.parent
    assert label.find_parent("div", {"id": str(page.intro_download_button_uid)}) is None

    # The nav download button never gets one, matching /landing/get.
    nav_button = soup.find("div", {"id": str(page.nav_download_button_uid)})
    assert nav_button
    assert not nav_button.find("label", class_="marketing-opt-out-checkbox-label")


@pytest.mark.django_db
def test_free_form_page_marketing_attribution_renders_checkbox_in_download_button(rf, placeholder_images):
    """FreeFormPage2026 reaches the download button through the block wrapper, which nests
    the checkbox inside the button rather than alongside it."""
    page = get_buttons_test_page()
    page.marketing_attribution_mode = MarketingAttributionMode.ALWAYS

    response = page.serve(rf.get(page.get_full_url()))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")

    labels = soup.find_all("label", class_="marketing-opt-out-checkbox-label")
    assert labels
    for label in labels:
        assert label.find_parent("div", class_="fl-download-firefox-button")
        assert "hidden" in label.get("class", [])
        assert label.find("input", class_="marketing-opt-out-checkbox-input")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "mode, query, expect_promoted, expect_noindex",
    [
        (MarketingAttributionMode.DISABLED, "", False, False),
        (MarketingAttributionMode.DISABLED, "?promoted=1", False, False),
        (MarketingAttributionMode.ALWAYS, "", True, True),
        (MarketingAttributionMode.ALWAYS, "?promoted=1", True, True),
        (MarketingAttributionMode.URL_PARAM, "", False, False),
        (MarketingAttributionMode.URL_PARAM, "?promoted=1", True, False),
        (MarketingAttributionMode.URL_PARAM, "?promoted=true", False, False),
    ],
)
def test_marketing_attribution_mode_controls_promoted_markup(rf, placeholder_images, mode, query, expect_promoted, expect_noindex):
    """A page promoted only with ?promoted=1 renders the promoted markup for that URL alone and stays indexable."""
    page = get_buttons_test_page()
    page.marketing_attribution_mode = mode

    # Served through the middleware so the page can read the request's query string.
    response = CurrentRequestMiddleware(get_response=page.serve)(rf.get(page.get_full_url() + query))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")

    assert soup.find("html").has_attr("data-promoted-page") is expect_promoted
    assert bool(soup.find_all("label", class_="marketing-opt-out-checkbox-label")) is expect_promoted
    assert bool([script for script in soup.find_all("script", src=True) if "marketing_opt_out" in script["src"]]) is expect_promoted
    assert bool(soup.find("meta", {"name": "robots"})) is expect_noindex


# Home Page marketing attribution


@pytest.mark.django_db
def test_home_page_defaults_render_the_homepage_unchanged(site_homepage, rf):
    """The site's homepage with no promote settings touched is indexable, unpromoted and
    carries the full site identity graph, as it did before these settings existed."""
    response = site_homepage.serve(rf.get(site_homepage.get_full_url()))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")

    assert not soup.find("html").has_attr("data-promoted-page")
    assert not soup.find("meta", {"name": "robots"})
    assert not soup.find_all("label", class_="marketing-opt-out-checkbox-label")

    json_ld_blocks = [json.loads(script.string) for script in soup.find_all("script", {"type": "application/ld+json"})]
    assert len(json_ld_blocks) == 1
    assert {entity["@type"] for entity in json_ld_blocks[0]["@graph"]} == {"Organization", "Brand", "WebSite", "WebPage", "SoftwareApplication"}


@pytest.mark.django_db
def test_site_homepage_rejects_always_promoted_on_save(site_homepage):
    """Saving the site's homepage as always promoted is refused, while promoted only with
    ?promoted=1 is accepted; a copy of it elsewhere in the tree, such as a landing page,
    accepts both."""
    landing_copy = site_homepage.copy(to=site_homepage.get_parent(), update_attrs={"slug": "landing-copy", "title": "Landing copy"})

    site_homepage.marketing_attribution_mode = MarketingAttributionMode.ALWAYS
    with pytest.raises(ValidationError) as excinfo:
        site_homepage.clean()
    assert "marketing_attribution_mode" in excinfo.value.message_dict

    site_homepage.marketing_attribution_mode = MarketingAttributionMode.URL_PARAM
    site_homepage.clean()

    landing_copy.marketing_attribution_mode = MarketingAttributionMode.ALWAYS
    landing_copy.clean()
    assert landing_copy.marketing_attribution_active is True
    assert landing_copy.noindex is True


@pytest.mark.django_db
@pytest.mark.parametrize(
    "mode, query, expect_promoted",
    [
        (MarketingAttributionMode.DISABLED, "", False),
        (MarketingAttributionMode.DISABLED, "?promoted=1", False),
        (MarketingAttributionMode.ALWAYS, "", False),
        (MarketingAttributionMode.ALWAYS, "?promoted=1", False),
        (MarketingAttributionMode.URL_PARAM, "", False),
        (MarketingAttributionMode.URL_PARAM, "?promoted=1", True),
    ],
)
def test_site_homepage_is_never_hidden_from_search_engines(site_homepage, rf, mode, query, expect_promoted):
    """The site's homepage stays indexable in every mode. It renders promoted only for ?promoted=1
    in that mode; always promoted, which can reach it without an editor's save (a script, a data
    migration, a promoted copy swapped in as the site root), leaves it unpromoted."""
    site_homepage.marketing_attribution_mode = mode

    # Served through the middleware so the page can read the request's query string.
    response = CurrentRequestMiddleware(get_response=site_homepage.serve)(rf.get(site_homepage.get_full_url() + query))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")

    assert not soup.find("meta", {"name": "robots"})
    assert site_homepage.noindex is False
    assert soup.find("html").has_attr("data-promoted-page") is expect_promoted
    assert bool(soup.find_all("label", class_="marketing-opt-out-checkbox-label")) is expect_promoted
    assert bool(soup.find_all("div", class_="has-marketing-opt-out")) is expect_promoted
    assert bool([script for script in soup.find_all("script", src=True) if "marketing_opt_out" in script["src"]]) is expect_promoted


@pytest.mark.django_db
def test_promoted_landing_page_swapped_in_as_site_homepage_renders_unpromoted(rf, placeholder_images):
    """The homepage guard covers every promoted page type, not just HomePage: a promoted
    FreeFormPage2026 made the site root refuses always promoted on save and renders indexable."""
    page = get_buttons_test_page()
    page.marketing_attribution_mode = MarketingAttributionMode.ALWAYS
    site = Site.objects.get(is_default_site=True)
    site.root_page = page
    site.save()

    with pytest.raises(ValidationError) as excinfo:
        page.clean()
    assert "marketing_attribution_mode" in excinfo.value.message_dict
    assert page.noindex is False

    response = page.serve(rf.get(page.get_full_url()))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")

    assert not soup.find("html").has_attr("data-promoted-page")
    assert not soup.find("meta", {"name": "robots"})
    assert not soup.find_all("label", class_="marketing-opt-out-checkbox-label")
    assert not [script for script in soup.find_all("script", src=True) if "marketing_opt_out" in script["src"]]


@pytest.mark.django_db
def test_home_page_marketing_attribution_renders_checkbox_after_download_button_row(rf):
    page = get_home_test_page()
    page.marketing_attribution_mode = MarketingAttributionMode.ALWAYS

    response = page.serve(rf.get(page.get_full_url()))
    assert response.status_code == 200

    soup = BeautifulSoup(response.content, "html.parser")

    assert soup.find("html")["data-promoted-page"].lower() == "true"
    assert soup.find("meta", {"name": "robots"})["content"] == "noindex,follow"
    assert [script for script in soup.find_all("script", src=True) if "marketing_opt_out" in script["src"]]

    labels = soup.find_all("label", class_="marketing-opt-out-checkbox-label")
    assert labels
    for label in labels:
        assert label.find_parent("div", class_="fl-download-firefox-button")
        assert "hidden" in label.get("class", [])
        assert label.find("input", class_="marketing-opt-out-checkbox-input")
        assert label.find("a")["href"] == "https://support.mozilla.org/kb/marketing-data"

    # The privacy notice and the checkbox are placed after the download button row
    download_extras = soup.find("div", class_="fl-download-firefox-button-extras")
    buttons_row = download_extras.parent
    assert "fl-buttons" in buttons_row["class"]
    assert buttons_row.find_all(recursive=False)[-1] is download_extras
    privacy_notice, checkbox_label = download_extras.find_all(recursive=False)[:2]
    assert privacy_notice.find("a")["href"].startswith("https://www.mozilla.org/en-US/privacy/firefox/")
    assert "marketing-opt-out-checkbox-label" in checkbox_label["class"]


# Leading conditional blocks warning


def conditional_intro_block(heading_text, platforms):
    """Intro block carrying only a heading, shown to `platforms` alone."""
    return {
        "type": "intro",
        "value": {
            "settings": {"show_to": {"platforms": platforms}},
            "heading": {"heading_text": f"<p>{heading_text}</p>"},
        },
    }


def build_page_save_request(rf, page):
    """POST request for `page`'s edit view in the CMS admin.

    RequestFactory runs no middleware, so session and message storage are attached by
    hand — without them a hook cannot add a message.
    """
    request = rf.post(reverse("wagtailadmin_pages:edit", args=[page.id]))
    SessionMiddleware(get_response=lambda incoming_request: None).process_request(request)
    MessageMiddleware(get_response=lambda incoming_request: None).process_request(request)
    return request


def save_page_and_collect_warnings(page, content, rf):
    """Publish `content` on `page` the way the admin would, and return the warnings the
    save hook shows the editor."""
    page.content = content
    page.save_revision().publish()

    request = build_page_save_request(rf, page)
    warn_about_leading_conditional_blocks(request, page)
    return [str(message) for message in get_messages(request) if message.level == messages.WARNING]


@pytest.mark.django_db
def test_editor_is_warned_when_a_page_leads_with_conditional_blocks(free_form_page: FreeFormPage2026, rf):
    assert warn_about_leading_conditional_blocks in hooks.get_hooks("after_edit_page")

    warnings = save_page_and_collect_warnings(
        free_form_page,
        [
            conditional_intro_block("Firefox for Windows", ["windows"]),
            conditional_intro_block("Firefox for macOS", ["osx"]),
        ],
        rf,
    )

    assert len(warnings) == 1
    assert "leads with 2 conditional blocks" in warnings[0]
    assert "h1" in warnings[0]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "leading_block",
    [
        pytest.param(
            {"type": "notification", "value": {"headline": "", "message": "<p>Firefox has been updated.</p>"}},
            id="notification_message_only",
        ),
        pytest.param(
            {
                "type": "notification",
                "value": {"headline": "<p>Your Firefox is up to date.</p>", "message": "<p>Firefox has been updated.</p>"},
            },
            id="notification_with_headline",
        ),
        pytest.param({"type": "rich_text", "value": "<p>Firefox has been updated.</p>"}, id="rich_text"),
    ],
)
def test_editor_is_warned_when_a_block_without_a_heading_precedes_the_conditional_blocks(free_form_page: FreeFormPage2026, leading_block, rf):
    warnings = save_page_and_collect_warnings(
        free_form_page,
        [
            leading_block,
            conditional_intro_block("Firefox for Windows", ["windows"]),
            conditional_intro_block("Firefox for macOS", ["osx"]),
        ],
        rf,
    )

    assert len(warnings) == 1
    assert "leads with 2 conditional blocks" in warnings[0]


@pytest.mark.django_db
def test_editor_is_warned_when_a_block_without_settings_leads_with_conditions(free_form_page: FreeFormPage2026, rf):
    """Form + Content keeps its show_to beside its other fields rather than in a settings group."""
    conditional_form_content = {
        "type": "form_content",
        "value": {"show_to": {"platforms": ["osx"]}, "heading": {"heading_text": "<p>Talk to us on macOS</p>"}},
    }

    warnings = save_page_and_collect_warnings(
        free_form_page,
        [
            conditional_intro_block("Firefox for Windows", ["windows"]),
            conditional_form_content,
        ],
        rf,
    )

    assert len(warnings) == 1
    assert "leads with 2 conditional blocks" in warnings[0]


@pytest.mark.django_db
def test_editor_is_not_warned_when_the_page_leads_with_an_unconditional_block(free_form_page: FreeFormPage2026, rf):
    unconditional_intro = {
        "type": "intro",
        "value": {"heading": {"heading_text": "<p>Firefox for everyone</p>"}},
    }

    warnings = save_page_and_collect_warnings(
        free_form_page,
        [
            unconditional_intro,
            conditional_intro_block("Firefox for Windows", ["windows"]),
        ],
        rf,
    )

    assert warnings == []


@pytest.mark.django_db
def test_article_detail_page_requires_alt_for_a_non_decorative_featured_image(article_detail_page_with_body_image):
    article_detail_page_with_body_image.featured_image_alt = ""
    with pytest.raises(ValidationError) as excinfo:
        article_detail_page_with_body_image.clean()
    assert "featured_image_alt" in excinfo.value.error_dict


@pytest.mark.django_db
def test_article_detail_page_accepts_a_blank_alt_for_a_decorative_featured_image(article_detail_page_with_body_image):
    article_detail_page_with_body_image.featured_image.is_decorative = True
    article_detail_page_with_body_image.featured_image.save()
    article_detail_page_with_body_image.featured_image_alt = ""
    article_detail_page_with_body_image.clean()


@pytest.mark.django_db
def test_article_detail_page_renders_its_image_alt(client, article_detail_page_with_body_image):
    article_detail_page_with_body_image.image_alt = "Firefox on a laptop"
    article_detail_page_with_body_image.save_revision().publish()

    soup = BeautifulSoup(client.get(article_detail_page_with_body_image.url).content, "html.parser")
    assert soup.find("img", alt="Firefox on a laptop")


@pytest.mark.django_db
def test_article_index_page_renders_the_featured_image_alt(client, article_in_illustration_card_index):
    index_page, article = article_in_illustration_card_index
    article.featured_image_alt = "Firefox on a laptop"
    article.save_revision().publish()

    soup = BeautifulSoup(client.get(index_page.url).content, "html.parser")
    assert soup.find("img", alt="Firefox on a laptop")


HEADING_BLOCK = {"type": "intro", "value": {"heading": {"heading_text": "<p>Page heading</p>"}}}
NOTIFICATION_BLOCK = {"type": "notification", "value": {"message": "<p>Notice</p>"}}
BLANK_HEADING_BLOCK = {"type": "intro", "value": {"heading": {"heading_text": ""}}}


@pytest.mark.django_db
@pytest.mark.parametrize(
    "first_block",
    [
        {"type": "sliding_carousel", "value": {}},
        {"type": "cards_list", "value": {}},
        {"type": "topic_list", "value": {}},
        {"type": "line_cards", "value": {}},
        {"type": "resources", "value": {}},
        {"type": "rich_text", "value": "<h2>Rich text heading</h2>"},
        BLANK_HEADING_BLOCK,
    ],
    ids=lambda first_block: first_block["type"],
)
@pytest.mark.parametrize("starting_field", ["upper_content", "content"])
def test_page_start_errors_refuse_a_block_above_the_main_heading(free_form_page, first_block, starting_field):
    if starting_field == "upper_content":
        free_form_page.upper_content = [first_block]
        free_form_page.content = [HEADING_BLOCK]
    else:
        free_form_page.content = [first_block, HEADING_BLOCK]

    errors = page_start_errors(free_form_page.upper_content, free_form_page.content)

    assert list(errors) == [starting_field]
    assert list(errors[starting_field]) == [0]


@pytest.mark.django_db
def test_page_start_errors_refuse_a_banner_snippet_above_the_main_heading(free_form_page):
    free_form_page.content = [{"type": "banner_snippet", "value": get_banner_snippet().pk}, HEADING_BLOCK]

    errors = page_start_errors(free_form_page.upper_content, free_form_page.content)

    assert list(errors["content"]) == [0]


@pytest.mark.django_db
def test_page_start_errors_refuse_a_block_after_a_notification(free_form_page):
    free_form_page.content = [NOTIFICATION_BLOCK, {"type": "cards_list", "value": {}}, HEADING_BLOCK]

    errors = page_start_errors(free_form_page.upper_content, free_form_page.content)

    assert list(errors["content"]) == [1]


@pytest.mark.django_db
def test_page_start_errors_carry_on_from_the_upper_content_to_the_content(free_form_page):
    free_form_page.upper_content = [NOTIFICATION_BLOCK]
    free_form_page.content = [{"type": "cards_list", "value": {}}, HEADING_BLOCK]

    errors = page_start_errors(free_form_page.upper_content, free_form_page.content)

    assert list(errors) == ["content"]
    assert list(errors["content"]) == [0]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "leading_blocks",
    [
        [HEADING_BLOCK],
        [NOTIFICATION_BLOCK, HEADING_BLOCK],
        [{"type": "rich_text", "value": "<p>Paragraphs only</p>"}, HEADING_BLOCK],
    ],
    ids=["heading", "notification", "rich_text_without_headings"],
)
def test_page_start_errors_accept_blocks_without_headings_above_the_main_heading(free_form_page, leading_blocks):
    free_form_page.content = [*leading_blocks, {"type": "cards_list", "value": {}}]

    assert page_start_errors(free_form_page.upper_content, free_form_page.content) == {}
