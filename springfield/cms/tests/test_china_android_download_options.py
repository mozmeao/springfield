# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import pytest
from bs4 import BeautifulSoup
from waffle.testutils import override_switch

from springfield.cms.fixtures.button_fixtures import get_button_variants
from springfield.cms.fixtures.download_page_fixtures import get_cards_list_section
from springfield.cms.fixtures.freeformpage import get_mobile_store_qr_code_test_page
from springfield.cms.fixtures.homepage_fixtures import get_kit_banner
from springfield.cms.models import SimpleRichTextPage
from springfield.cms.tests.factories import DownloadIndexPageFactory, DownloadPageFactory

pytestmark = [pytest.mark.django_db]

ANDROID_DOWNLOAD_OPTIONS_SWITCH = "ANDROID_DOWNLOAD_OPTIONS_CHINA"
XIAOMI_GETAPPS_LINK = "https://global.app.mi.com/details?id=org.mozilla.firefox"
HUAWEI_APPGALLERY_LINK = "https://appgallery.huawei.com/app/C115133357"
APK_LINK = "https://archive.mozilla.org/pub/fenix/firefox.apk"
GOOGLE_PLAY_PREFIX = "https://play.google.com/"


@pytest.fixture
def home_page(site_homepage):
    buttons = get_button_variants()
    kit_banner = get_kit_banner()
    kit_banner["value"]["buttons"] = [buttons["download"], buttons["store_android"]]
    site_homepage.lower_content = [kit_banner]
    site_homepage.save_revision().publish()
    return site_homepage


@pytest.fixture
def android_download_page(minimal_site):
    root_page = SimpleRichTextPage.objects.first()
    download_index = DownloadIndexPageFactory(parent=root_page, slug="download")
    return DownloadPageFactory(parent=download_index, slug="android", platform="android")


@pytest.fixture
def all_options_download_page(android_download_page):
    return DownloadPageFactory(
        parent=android_download_page,
        slug="all-options",
        platform="android",
        show_all_android_download_options=True,
    )


@pytest.fixture
def channel_links(settings):
    settings.MI_STORE_FIREFOX_LINK = XIAOMI_GETAPPS_LINK
    settings.HUAWEI_APPGALLERY_FIREFOX_LINK = HUAWEI_APPGALLERY_LINK
    settings.FIREFOX_ANDROID_APK_LINK = APK_LINK


@pytest.fixture
def no_channel_links(settings):
    settings.MI_STORE_FIREFOX_LINK = ""
    settings.HUAWEI_APPGALLERY_FIREFOX_LINK = ""
    settings.FIREFOX_ANDROID_APK_LINK = ""


def get_soup(client, path, country_code):
    response = client.get(path, HTTP_CF_IPCOUNTRY=country_code)
    assert response.status_code == 200
    return BeautifulSoup(response.content, "html.parser")


def find_official_google_play_badges(soup):
    return soup.select("img[src*='btn-google-play']")


def assert_store_badge(link, href_prefix, logo, cta_text):
    assert "fl-store-badge" in link["class"]
    assert link["href"].startswith(href_prefix)
    assert link["data-cta-text"] == cta_text
    assert link["data-cta-type"] == "firefox_mobile"
    assert "ga-product-download" in link["class"]
    logo_image = link.select_one("img.fl-store-badge-logo")
    assert logo_image["src"].endswith(logo)
    assert logo_image["alt"] == ""
    assert link.select_one(".fl-store-badge-label span") is not None


@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=True)
def test_visitor_in_china_gets_every_android_download_option(home_page, channel_links, client):
    intro = get_soup(client, path=home_page.url, country_code="CN").select_one(".fl-home-intro")

    links = intro.select(".fl-android-download-options a")
    assert len(links) == 4
    assert_store_badge(links[0], href_prefix=GOOGLE_PLAY_PREFIX, logo="logo-google-play.svg", cta_text="Play Store")
    assert links[0]["id"] == "playStoreLink-primary"
    assert "ga-product-download" in links[0]["class"]
    assert "fl-store-button-android" in links[0]["class"]
    assert_store_badge(links[1], href_prefix=XIAOMI_GETAPPS_LINK, logo="logo-xiaomi-getapps.svg", cta_text="Xiaomi GetApps")
    assert_store_badge(links[2], href_prefix=HUAWEI_APPGALLERY_LINK, logo="logo-huawei-appgallery.svg", cta_text="Huawei AppGallery")
    assert links[3]["href"] == APK_LINK
    assert "fl-android-apk-link" in links[3]["class"]
    assert links[3]["data-cta-text"] == "Download the APK"
    assert links[3]["data-cta-uid"] == "android-apk"
    assert links[3]["data-cta-type"] == "firefox_mobile"
    assert "ga-product-download" in links[3]["class"]
    assert links[3]["data-cta-position"]
    assert [link.get("data-cta-position") for link in links] == [links[3]["data-cta-position"]] * 4


@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=True)
@pytest.mark.parametrize(
    "unset_setting, expected_links",
    (
        ("MI_STORE_FIREFOX_LINK", [HUAWEI_APPGALLERY_LINK, APK_LINK]),
        ("HUAWEI_APPGALLERY_FIREFOX_LINK", [XIAOMI_GETAPPS_LINK, APK_LINK]),
        ("FIREFOX_ANDROID_APK_LINK", [XIAOMI_GETAPPS_LINK, HUAWEI_APPGALLERY_LINK]),
    ),
)
def test_visitor_in_china_gets_only_the_channels_whose_links_are_set(home_page, channel_links, settings, client, unset_setting, expected_links):
    setattr(settings, unset_setting, "")

    intro = get_soup(client, path=home_page.url, country_code="CN").select_one(".fl-home-intro")

    hrefs = [link["href"] for link in intro.select(".fl-android-download-options a")]
    assert hrefs[0].startswith(GOOGLE_PLAY_PREFIX)
    assert hrefs[1:] == expected_links


@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=True)
def test_visitor_in_china_gets_only_google_play_when_no_channel_links_are_set(home_page, no_channel_links, client):
    intro = get_soup(client, path=home_page.url, country_code="CN").select_one(".fl-home-intro")

    links = intro.select(".fl-android-download-options a")
    assert len(links) == 1
    assert_store_badge(links[0], href_prefix=GOOGLE_PLAY_PREFIX, logo="logo-google-play.svg", cta_text="Play Store")


@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=True)
def test_visitor_outside_china_gets_official_google_play_badges(home_page, channel_links, client):
    soup = get_soup(client, path=home_page.url, country_code="US")

    assert soup.select(".fl-android-download-options") == []
    assert len(find_official_google_play_badges(soup)) == 3


@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=False)
def test_visitor_in_china_gets_official_google_play_badges_when_the_switch_is_off(home_page, channel_links, client):
    soup = get_soup(client, path=home_page.url, country_code="CN")

    assert soup.select(".fl-android-download-options") == []
    assert len(find_official_google_play_badges(soup)) == 3


@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=True)
def test_visitor_in_china_gets_download_options_for_every_google_play_badge_on_the_home_page(home_page, channel_links, client):
    soup = get_soup(client, path=home_page.url, country_code="CN")

    assert len(soup.select(".fl-android-download-options")) == 3
    assert find_official_google_play_badges(soup) == []


@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=True)
def test_visitor_in_china_gets_download_options_on_the_android_download_page(android_download_page, channel_links, client):
    actions = get_soup(client, path="/en-US/download/android/", country_code="CN").select_one(".download-page-actions")

    links = actions.select(".fl-android-download-options a")
    assert [link["href"] for link in links[1:]] == [XIAOMI_GETAPPS_LINK, HUAWEI_APPGALLERY_LINK, APK_LINK]
    assert links[0]["id"] == "playStoreLink-primary"
    assert links[3]["data-cta-position"] == "download-intro"


@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=True)
def test_visitor_in_china_gets_download_options_on_the_android_download_page_without_a_cms_page(minimal_site, channel_links, client):
    soup = get_soup(client, path="/en-US/download/android/", country_code="CN")

    assert find_official_google_play_badges(soup) == []
    groups = soup.select(".fl-android-download-options")
    assert [group.select_one("a")["id"] for group in groups] == ["playStoreLink-primary", "playStoreLink-footer"]


@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=True)
def test_visitor_in_china_gets_download_options_in_the_mobile_store_qr_code_block(index_page, placeholder_images, channel_links, client):
    page = get_mobile_store_qr_code_test_page()

    soup = get_soup(client, path=page.url, country_code="CN")

    assert find_official_google_play_badges(soup) == []
    all_store_buttons = soup.select(".fl-mobile-store-buttons")
    assert all_store_buttons
    for store_buttons in all_store_buttons:
        assert store_buttons.select_one(".fl-android-download-options") is not None


@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=True)
def test_visitor_in_china_gets_download_options_on_the_mobile_page_without_a_cms_page(minimal_site, channel_links, client):
    soup = get_soup(client, path="/en-US/mobile/", country_code="CN")

    assert find_official_google_play_badges(soup) == []
    groups = soup.select(".fl-android-download-options")
    assert len(groups) == 3
    assert groups[0].select_one("a")["id"] == "android-download"
    assert soup.select_one("a[data-cta-type='firefox_focus'][href^='https://play.google.com/']") is not None


@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=True)
def test_visitor_in_china_gets_the_android_download_options_url(home_page, client):
    html = get_soup(client, path=home_page.url, country_code="CN").select_one("html")

    assert html["data-android-download-options-url"] == "/en-US/download/android/"


@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=True)
def test_visitor_in_china_gets_the_android_download_options_url_on_a_django_page(minimal_site, client):
    html = get_soup(client, path="/en-US/browsers/desktop/", country_code="CN").select_one("html")

    assert html["data-android-download-options-url"] == "/en-US/download/android/"


@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=True)
def test_visitor_outside_china_does_not_get_the_android_download_options_url(home_page, client):
    html = get_soup(client, path=home_page.url, country_code="US").select_one("html")

    assert html["data-country-code"] == "US"
    assert not html.has_attr("data-android-download-options-url")


@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=False)
def test_visitor_in_china_does_not_get_the_android_download_options_url_when_the_switch_is_off(home_page, client):
    html = get_soup(client, path=home_page.url, country_code="CN").select_one("html")

    assert html["data-country-code"] == "CN"
    assert not html.has_attr("data-android-download-options-url")


@override_switch("FIREFOX_APP_STORE_BANNER", active=True)
@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=True)
def test_visitor_in_china_gets_the_android_download_page_from_the_app_store_banner(minimal_site, client):
    banner = get_soup(client, path="/en-US/browsers/desktop/", country_code="CN").select_one("#firefox-app-store-banner")

    android_link = banner.select_one("a.show-android")
    assert android_link["href"] == "/en-US/download/android/"
    assert "ga-product-download" not in android_link["class"]
    assert banner.select_one("p.show-android") is None


@override_switch("FIREFOX_APP_STORE_BANNER", active=True)
@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=True)
def test_visitor_outside_china_gets_google_play_from_the_app_store_banner(minimal_site, client):
    banner = get_soup(client, path="/en-US/browsers/desktop/", country_code="US").select_one("#firefox-app-store-banner")

    assert banner.select_one("a.show-android")["href"].startswith(GOOGLE_PLAY_PREFIX)
    assert banner.select_one("p.show-android") is not None


@override_switch("FIREFOX_APP_STORE_BANNER", active=True)
@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=False)
def test_visitor_in_china_gets_google_play_from_the_app_store_banner_when_the_switch_is_off(minimal_site, client):
    banner = get_soup(client, path="/en-US/browsers/desktop/", country_code="CN").select_one("#firefox-app-store-banner")

    assert banner.select_one("a.show-android")["href"].startswith(GOOGLE_PLAY_PREFIX)
    assert banner.select_one("p.show-android") is not None


@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=True)
def test_visitor_outside_china_gets_the_official_google_play_badge_on_the_android_download_page(android_download_page, channel_links, client):
    soup = get_soup(client, path="/en-US/download/android/", country_code="US")

    assert len(find_official_google_play_badges(soup)) == 1
    assert soup.select_one(".fl-android-download-options") is None


@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=False)
def test_visitor_outside_china_gets_every_android_download_option_on_a_page_showing_all_of_them_when_the_switch_is_off(
    all_options_download_page, channel_links, client
):
    actions = get_soup(client, path=all_options_download_page.url, country_code="US").select_one(".download-page-actions")

    links = actions.select(".fl-android-download-options a")
    assert len(links) == 4
    assert_store_badge(links[0], href_prefix=GOOGLE_PLAY_PREFIX, logo="logo-google-play.svg", cta_text="Play Store")
    assert links[0]["id"] == "playStoreLink-primary"
    assert_store_badge(links[1], href_prefix=XIAOMI_GETAPPS_LINK, logo="logo-xiaomi-getapps.svg", cta_text="Xiaomi GetApps")
    assert_store_badge(links[2], href_prefix=HUAWEI_APPGALLERY_LINK, logo="logo-huawei-appgallery.svg", cta_text="Huawei AppGallery")
    assert links[3]["href"] == APK_LINK
    assert links[3]["data-cta-position"] == "download-intro"


@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=False)
def test_visitor_outside_china_gets_every_android_download_option_from_a_store_button_on_a_page_showing_all_of_them(
    all_options_download_page, channel_links, client
):
    section = get_cards_list_section()
    section["value"]["buttons"] = [get_button_variants()["store_android"]]
    all_options_download_page.content = [section]
    all_options_download_page.save_revision().publish()

    soup = get_soup(client, path=all_options_download_page.url, country_code="US")

    assert len(soup.select(".fl-android-download-options")) == 2
    assert find_official_google_play_badges(soup) == []


@override_switch(ANDROID_DOWNLOAD_OPTIONS_SWITCH, active=False)
def test_visitor_outside_china_gets_the_page_itself_as_the_android_download_options_url_on_a_page_showing_all_of_them(
    all_options_download_page, client
):
    html = get_soup(client, path=all_options_download_page.url, country_code="US").select_one("html")

    assert html["data-android-download-options-url"] == all_options_download_page.url
