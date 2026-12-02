# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from urllib.parse import parse_qs, urlparse

from django.core.cache import caches

import pytest
from bs4 import BeautifulSoup
from markus.testing import MetricsMock

from springfield.cms.models import PartnerRepack

pytestmark = [pytest.mark.django_db]

ACME_PRODUCT = "partner-firefox-release-acme-acme-001-latest"


def make_partner(**fields):
    partner = PartnerRepack(**{"name": "Acme", "slug": "acme", "live": True, **fields})
    partner.save()
    return partner


def partner_link(link_os):
    return f"https://download.mozilla.org/?product={ACME_PRODUCT}&os={link_os}"


WINDOWS_DE = {"windows64_url": partner_link("win64"), "windows32_url": partner_link("win"), "windows_languages": "de"}
MAC_DE = {"mac_url": partner_link("osx"), "mac_languages": "de"}
LINUX_DE = {"linux_url": partner_link("linux64"), "linux_languages": "de"}


def render_page(client, path):
    response = client.get(path)
    assert response.status_code == 200
    return BeautifulSoup(response.content, "html.parser")


def partner_urls(soup):
    """Map each `os` with a partner download link anywhere on the page to its URL."""
    return {link["href"].split("os=")[1].split("&")[0]: link["href"] for link in soup.select(f'a[href*="{ACME_PRODUCT}"]')}


@pytest.fixture
def acme():
    return make_partner(windows64_url=partner_link("win64"), windows_languages="en-US")


def test_published_partner_gets_a_noindex_partner_page(client, acme):
    response = client.get("/en-US/get/?p=acme")

    assert response.status_code == 200
    soup = BeautifulSoup(response.content, "html.parser")
    assert soup.find("meta", attrs={"name": "robots"})["content"] == "noindex,follow"
    assert soup.find("main", class_="c-partner-download")["data-partner"] == "acme"


@pytest.mark.parametrize(
    "path, expected_location",
    [
        ("/en-US/get/", "/en-US/thanks/"),
        ("/de/get/?p=", "/de/thanks/"),
        ("/de/get/?p=%20", "/de/thanks/"),
        ("/fr/get/?p=nobody&utm_source=x&utm_campaign=y", "/fr/thanks/?utm_source=x&utm_campaign=y"),
        ("/fr/get/?utm_source=x&p=nobody&utm_campaign=y", "/fr/thanks/?utm_source=x&utm_campaign=y"),
    ],
)
def test_no_usable_partner_forwards_to_thanks(client, path, expected_location):
    response = client.get(path)

    assert response.status_code == 302
    assert response["Location"] == expected_location


def test_unpublished_partner_forwards_to_thanks(client, acme):
    acme.live = False
    acme.save()

    response = client.get("/en-US/get/?p=acme")

    assert response.status_code == 302
    assert response["Location"] == "/en-US/thanks/"


@pytest.mark.parametrize("link_name", ["ACME", "acme%20"])
def test_partner_link_name_ignores_case_and_spaces(client, acme, link_name):
    response = client.get(f"/en-US/get/?p={link_name}")

    assert response.status_code == 200
    assert response.context["partner"] == acme


@pytest.mark.parametrize(
    "link_name, reason",
    [("", "missing"), ("nobody", "unknown"), ("acme", "inactive")],
)
def test_forwarding_counts_the_reason_without_the_link_name(client, acme, link_name, reason):
    acme.live = False
    acme.save()

    with MetricsMock() as metrics_mock:
        client.get(f"/en-US/get/?p={link_name}")

    metrics_mock.assert_incr_once("springfield.partner_download.unknown", tags=[f"reason:{reason}"])


@pytest.mark.parametrize("path", ["/en-US/get/?p=acme", "/en-US/get/?p=nobody"])
def test_page_and_forward_use_the_default_cache_time(client, acme, path):
    response = client.get(path)

    assert response["Cache-Control"] == "max-age=600"


def test_unprefixed_link_goes_to_the_visitors_language(client, acme):
    response = client.get("/get/?p=acme", HTTP_ACCEPT_LANGUAGE="de")

    assert response.status_code == 302
    assert response["Location"] == "/de/get/?p=acme"


def test_unknown_url_locale_keeps_the_usual_redirect(client, acme):
    response = client.get("/xx/get/?p=acme", HTTP_ACCEPT_LANGUAGE="de")

    assert response.status_code == 302
    assert response["Location"] == "/de/xx/get/?p=acme"


def test_footer_languages_leave_out_the_mac_japanese_code(client, acme):
    response = client.get("/en-US/get/?p=acme")

    assert "ja" in response.context["translations"]
    assert "ja-JP-mac" not in response.context["translations"]


@pytest.fixture
def production_locales(tmp_path, settings):
    """Run with production locale rules and a French translation of only the shared download strings."""
    french_download_dir = tmp_path / "fr" / "firefox" / "download"
    french_download_dir.mkdir(parents=True)
    (french_download_dir / "desktop.ftl").write_text("firefox-desktop-download-meta-title-v2 = Télécharger pour ordinateur\n")
    settings.DEV = False
    settings.FLUENT_PATHS = [tmp_path, settings.FLUENT_LOCAL_PATH]
    caches["fluent"].clear()
    yield
    caches["fluent"].clear()


@pytest.mark.parametrize("locale", ["en-CA", "en-GB", "es-AR", "pt-PT"])
def test_alias_locale_is_kept_for_the_partner_build(client, acme, production_locales, locale):
    response = client.get(f"/{locale}/get/?p=acme")

    assert response.status_code == 200
    assert response.context["partner_lang"] == locale
    assert response.context["options"]["windows"] == {"state": "language", "urls": {}}


def test_untranslated_partner_strings_show_in_english(client, acme, production_locales):
    response = client.get("/fr/get/?p=acme")

    assert response.status_code == 200
    assert BeautifulSoup(response.content, "html.parser").title.get_text(strip=True) == "Télécharger pour ordinateur"
    assert response.context["fluent_l10n"].format_value("partner-download-continue") == "Continue to firefox.com"


def test_untranslated_store_message_shows_in_english(client, production_locales):
    make_partner(fallback_mode="immediate", **WINDOWS_DE)

    response = client.get("/fr/get/?p=acme")

    assert response.status_code == 200
    store = BeautifulSoup(response.content, "html.parser").select_one('section[data-state="store"]')
    assert store.h1.get_text(strip=True) == "Taking you to the app store…"


def test_locale_without_any_translations_shows_english(client, acme, production_locales):
    # `production_locales` only translates French, so German has no Fluent files at all.
    response = client.get("/de/get/?p=acme")

    assert response.status_code == 200
    assert response.context["partner_lang"] == "de"
    assert BeautifulSoup(response.content, "html.parser").title.get_text(strip=True) == "Download Firefox for Desktop — from Mozilla"
    assert response.context["fluent_l10n"].format_value("partner-download-continue") == "Continue to firefox.com"


def test_alias_locale_without_its_build_offers_regular_firefox(client):
    make_partner(windows64_url=partner_link("win64"), windows_languages="en-US")

    soup = render_page(client, "/en-CA/get/?p=acme")

    assert soup.find("main")["data-windows"] == "language"
    assert partner_urls(soup) == {}


@pytest.mark.parametrize("fields", [WINDOWS_DE, MAC_DE, LINUX_DE])
def test_no_partner_url_for_a_language_the_build_lacks(client, fields):
    make_partner(**fields)

    assert partner_urls(render_page(client, "/fr/get/?p=acme")) == {}


@pytest.mark.parametrize(
    "fields, expected_os",
    [(WINDOWS_DE, {"win64", "win"}), (MAC_DE, {"osx"}), (LINUX_DE, {"linux64"})],
)
def test_only_systems_with_a_build_get_partner_urls(client, fields, expected_os):
    make_partner(**fields)

    assert set(partner_urls(render_page(client, "/de/get/?p=acme"))) == expected_os


def test_partner_url_adds_the_page_language_last(client):
    make_partner(windows64_url=f"{partner_link('win64')}&foo=1&lang=fr", windows_languages="de")

    soup = render_page(client, "/de/get/?p=acme")

    assert partner_urls(soup) == {"win64": f"https://download.mozilla.org/?product={ACME_PRODUCT}&os=win64&lang=de"}


def test_japanese_partner_urls_use_the_mac_code_on_mac_only(client):
    make_partner(windows64_url=partner_link("win64"), windows_languages="ja", mac_url=partner_link("osx"), mac_languages="ja")

    urls = partner_urls(render_page(client, "/ja/get/?p=acme"))

    assert urls["osx"].endswith("&lang=ja-JP-mac")
    assert urls["win64"].endswith("&lang=ja")


def test_partner_urls_stay_on_the_production_server(client, settings):
    settings.BOUNCER_URL = "https://bouncer.stage.example/"
    make_partner(windows64_url=partner_link("win64"), windows_languages="de")

    soup = render_page(client, "/de/get/?p=acme")

    assert partner_urls(soup)["win64"].startswith("https://download.mozilla.org/?")
    linux_option = soup.select_one('section[data-state="linux_device"] a.os_linux64')
    assert linux_option["href"].startswith("https://bouncer.stage.example/")


def test_messages_name_the_partner(client):
    make_partner(**WINDOWS_DE)

    soup = render_page(client, "/en-US/get/?p=acme")

    for state in ["language", "device", "linux_language", "linux_device"]:
        assert "from Acme" in soup.select_one(f'section[data-state="{state}"] h1').get_text(strip=True)


def test_immediate_partner_gives_linux_the_regular_heading(client):
    make_partner(fallback_mode="immediate", **WINDOWS_DE)

    response = client.get("/en-US/get/?p=acme")

    soup = BeautifulSoup(response.content, "html.parser")
    linux_heading = response.context["fluent_l10n"].format_value("firefox-desktop-download-select-linux")
    for state in ["linux_language", "linux_device"]:
        assert soup.select_one(f'section[data-state="{state}"] h1').decode_contents() == linux_heading


def test_store_state_offers_both_store_buttons(client):
    make_partner(fallback_mode="immediate", **WINDOWS_DE)

    store = render_page(client, "/en-US/get/?p=acme").select_one('section[data-state="store"]')

    assert store.h1.get_text(strip=True) == "Taking you to the app store…"
    assert store.select_one('.download-list [data-download-version="android"]')["href"].startswith(
        "https://play.google.com/store/apps/details?id=org.mozilla.firefox"
    )
    assert store.select_one('.download-list [data-download-version="ios"]')["href"].startswith(
        "https://apps.apple.com/us/app/apple-store/id989804926?"
    )


@pytest.mark.parametrize(
    "query, campaign",
    [
        ("", "acme"),
        ("&utm_campaign=acme+launch", "acme launch"),
    ],
)
def test_store_buttons_default_to_the_partner_campaign(client, query, campaign):
    make_partner(**WINDOWS_DE)

    soup = render_page(client, f"/en-US/get/?p=acme{query}")

    for state in ["language", "device", "store"]:
        section = soup.select_one(f'section[data-state="{state}"]')
        play_url = urlparse(section.select_one('[data-download-version="android"]')["href"])
        referrer = parse_qs(parse_qs(play_url.query)["referrer"][0])
        assert referrer["utm_campaign"] == [campaign]
        app_store_url = urlparse(section.select_one('[data-download-version="ios"]')["href"])
        assert parse_qs(app_store_url.query) == {"mz_pr": ["firefox_mobile"], "pt": ["373246"], "ct": [campaign], "mt": ["8"]}


def test_app_store_button_uses_the_page_languages_store(client):
    make_partner(**WINDOWS_DE)

    soup = render_page(client, "/de/get/?p=acme")

    app_store_url = soup.select_one('section[data-state="store"] [data-download-version="ios"]')["href"]
    assert app_store_url.startswith("https://apps.apple.com/de/app/apple-store/id989804926?")


def test_page_makes_the_partner_the_default_download_campaign(client):
    make_partner(**WINDOWS_DE)

    soup = render_page(client, "/de/get/?p=acme")

    assert soup.find("html")["data-stub-attribution-campaign"] == "acme"


def test_partner_name_is_escaped(client):
    make_partner(name="<b>Acme</b> & Co", windows64_url=partner_link("win64"), windows_languages="de")

    soup = render_page(client, "/en-US/get/?p=acme")

    language_heading = soup.select_one('section[data-state="language"] h1')
    assert "from <b>Acme</b> & Co" in language_heading.get_text()
    assert language_heading.find("b") is None


@pytest.mark.parametrize("label, expected_text", [("visit", "Visit Acme"), ("learn_more", "Learn more")])
def test_link_for_current_firefox_users_uses_its_label(client, label, expected_text):
    make_partner(**WINDOWS_DE, firefox_user_link_url="https://acme.example/", firefox_user_link_label=label)

    links = render_page(client, "/en-US/get/?p=acme").select('section[data-state="firefox"] a')

    assert [(link.get_text(strip=True), link["href"]) for link in links] == [
        ("Continue to firefox.com", "/en-US/"),
        (expected_text, "https://acme.example/"),
    ]


def test_current_firefox_users_only_continue_without_a_partner_link(client):
    make_partner(**WINDOWS_DE)

    links = render_page(client, "/de/get/?p=acme").select('section[data-state="firefox"] a')

    assert [link["href"] for link in links] == ["/de/"]


def test_page_has_no_other_language_link(client):
    make_partner(**WINDOWS_DE)

    soup = render_page(client, "/en-US/get/?p=acme")

    assert "Download in another language" not in soup.get_text()


def test_markup_for_the_page_script(client):
    make_partner(**WINDOWS_DE, **MAC_DE, **LINUX_DE)

    soup = render_page(client, "/de/get/?p=acme")

    main = soup.find("main")
    sections = soup.select("section[data-state]")
    assert [section["data-state"] for section in sections] == [
        "download",
        "linux",
        "firefox",
        "language",
        "device",
        "store",
        "linux_language",
        "linux_device",
        "unsupported_os",
    ]
    assert all(section.has_attr("hidden") for section in sections)
    assert (main["data-partner"], main["data-lang"]) == ("acme", "de")
    assert (main["data-windows"], main["data-osx"], main["data-linux"]) == ("available", "available", "available")
    repack_links = soup.select(".c-partner-download-links a")
    assert [(link["class"], link["data-download-version"]) for link in repack_links] == [
        (["download-link"], "win64"),
        (["download-link"], "win"),
        (["download-link"], "osx"),
    ]
    linux_link = soup.select_one(f'section[data-state="linux"] a[href*="{ACME_PRODUCT}"]')
    assert "download-link" not in linux_link["class"]
    assert not linux_link.has_attr("data-download-version")


def test_state_blocks_have_no_duplicate_ids(client):
    make_partner(windows64_url=partner_link("win64"), windows_languages="en-US", mac_url=partner_link("osx"), mac_languages="de")

    ids = [element["id"] for element in render_page(client, "/de/get/?p=acme").select("main [id]")]

    assert len(ids) == len(set(ids))


def test_page_names_the_partner_for_download_events(client):
    make_partner(**WINDOWS_DE)

    soup = render_page(client, "/de/get/?p=acme")

    assert soup.find("html")["data-download-partner"] == "acme"


@pytest.mark.parametrize("fallback_mode", ["message", "immediate"])
def test_page_gives_the_script_and_download_events_the_partners_fallback_mode(client, fallback_mode):
    make_partner(fallback_mode=fallback_mode, **WINDOWS_DE)

    soup = render_page(client, "/de/get/?p=acme")

    assert soup.find("html")["data-download-partner-mode"] == fallback_mode
