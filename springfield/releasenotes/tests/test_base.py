# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from django.core.cache import caches
from django.http import Http404, HttpResponse
from django.test.client import RequestFactory
from django.test.utils import override_settings
from django.urls import resolve

from bs4 import BeautifulSoup

from lib.l10n_utils import render_to_string
from springfield.base.tests import TestCase
from springfield.base.urlresolvers import reverse
from springfield.firefox.firefox_details import FirefoxDesktop
from springfield.releasenotes import views
from springfield.releasenotes.models import Note, ProductRelease

TESTS_PATH = Path(__file__).parent
DATA_PATH = str(TESTS_PATH.joinpath("data"))
RELEASES_PATH = str(TESTS_PATH)


def enterprise_release():
    return ProductRelease(
        product="Firefox Enterprise",
        channel="Release",
        version="145.0",
        release_date=datetime.date.fromisoformat("2026-08-26"),
        created=datetime.datetime.fromisoformat("2026-08-26T16:52:24.375082+00:00"),
        modified=datetime.datetime.fromisoformat("2026-08-26T16:53:36.605054+00:00"),
        is_public=True,
    )


@override_settings(RELEASE_NOTES_PATH=RELEASES_PATH)
class TestReleaseViews(TestCase):
    # Set DEV=False, otherwise all the releases will be erroneously made public
    # through the following refresh function, leading to wrong results in
    # get_release_or_404
    @override_settings(DEV=False)
    def setUp(self):
        ProductRelease.objects.refresh()
        caches["release-notes"].clear()
        self.activate_locale("en-US")
        self.factory = RequestFactory()
        self.request = self.factory.get("/")

        self.render_patch = patch("springfield.releasenotes.views.l10n_utils.render")
        self.mock_render = self.render_patch.start()
        self.mock_render.return_value.has_header.return_value = False

    def tearDown(self):
        self.render_patch.stop()

    @property
    def last_ctx(self):
        """
        Convenient way to access the context of the last rendered
        response.
        """
        return self.mock_render.call_args[0][2]

    @patch("springfield.releasenotes.models.get_release")
    def test_get_release_or_404(self, get_release):
        assert views.get_release_or_404("version", "product") == get_release.return_value
        get_release.assert_called_with("product", "version", None, False)
        get_release.return_value = None
        with self.assertRaises(Http404):
            views.get_release_or_404("version", "product")

    def test_get_release_or_404_esr(self):
        rel = views.get_release_or_404("24.5.0", "Firefox")
        assert rel.version == "24.5.0"
        assert rel.channel == "ESR"

    @override_settings(DEV=False)
    def test_get_esr_release_versions_with_draft_at_same_url(self) -> None:
        release = views.get_release_or_404("24.5.0", "Firefox")
        assert release.channel == "ESR"
        release.pk = None
        release.channel = "Release"
        release.is_public = False
        release.save()

        self.addCleanup(caches["release-notes"].clear)
        assert views.get_release_or_404(release.version, "Firefox", include_drafts=True).channel == "Release"
        assert views.get_esr_release_versions() == {"45.0esr"}

    def test_get_release_or_404_endswith_esr(self):
        rel = views.get_release_or_404("45.0esr", "Firefox")
        assert rel.version == "45.0esr"
        assert rel.channel == "ESR"

    @override_settings(DEV=False)
    @patch("springfield.releasenotes.views.release_notes_template")
    @patch("springfield.releasenotes.views.get_release_or_404")
    @patch("springfield.releasenotes.views.equivalent_release_url")
    def test_release_notes(self, mock_equiv_rel_url, get_release_or_404, mock_release_notes_template):
        """
        Should use release returned from get_release_or_404 with the
        correct params and pass the correct context variables and
        template to l10n_utils.render.
        """
        mock_release = get_release_or_404.return_value
        mock_release.major_version = "34"
        mock_release.get_notes.return_value = []

        views.release_notes(self.request, "27.0")
        get_release_or_404.assert_called_with("27.0", "Firefox", True)
        assert self.last_ctx["version"] == "27.0"
        assert self.last_ctx["release"] == mock_release
        assert self.mock_render.call_args[0][1] == mock_release_notes_template.return_value
        mock_equiv_rel_url.assert_called_with(mock_release)
        mock_release_notes_template.assert_called_with(mock_release.channel, "Firefox", 34)

    @patch("springfield.releasenotes.views.get_release_or_404")
    def test_enterprise_release_notes_skips_mdn_note(self, get_release_or_404):
        """Enterprise releases must not receive the injected MDN Developer Information note."""
        mock_release = get_release_or_404.return_value
        mock_release.product = "Firefox Enterprise"
        mock_release.major_version = "145"
        mock_release.get_notes.return_value = []

        views.release_notes(self.request, "145.0", product="Firefox Enterprise")

        assert not any(note.get("id") == "mdn" for note in self.last_ctx["release_notes"])

    @patch("springfield.releasenotes.views.get_latest_release")
    @patch("springfield.releasenotes.views.get_release_or_404")
    def test_release_notes_flags_whether_enterprise_notes_are_live(self, get_release_or_404, get_latest_release):
        """The context says whether any Enterprise release is live, so the subnav can hide a link that would 404."""
        get_release_or_404.return_value.major_version = "145"
        get_release_or_404.return_value.get_notes.return_value = []

        get_latest_release.return_value = None
        views.release_notes(self.request, "145.0")
        assert self.last_ctx["has_enterprise_notes"] is False

        get_latest_release.return_value = enterprise_release()
        views.release_notes(self.request, "145.0")
        assert self.last_ctx["has_enterprise_notes"] is True
        get_latest_release.assert_called_with("Firefox Enterprise", "release")

    @override_settings(DEV=False)
    def test_has_enterprise_notes_ignores_unpublished_releases(self):
        """An Enterprise release that is not yet public must not make the link appear."""
        caches["release-notes"].clear()
        assert views.has_enterprise_notes() is False

        release = enterprise_release()
        release.is_public = False
        release.save()
        caches["release-notes"].clear()
        assert views.has_enterprise_notes() is False

        release.is_public = True
        release.save()
        caches["release-notes"].clear()
        assert views.has_enterprise_notes() is True

    @patch("springfield.releasenotes.views.get_release_or_404")
    def test_release_notes_beta_redirect(self, get_release_or_404):
        """
        Should redirect to url for beta release
        """
        release = Mock()
        release.get_absolute_url.return_value = "/firefox/27.0beta/releasenotes/"
        get_release_or_404.side_effect = [Http404, release]
        response = views.release_notes(self.request, "27.0")
        assert response.status_code == 302
        assert response["location"] == "/firefox/27.0beta/releasenotes/"
        get_release_or_404.assert_called_with("27.0beta", "Firefox", True)

    @patch("springfield.releasenotes.views.get_release_or_404")
    def test_system_requirements(self, get_release_or_404):
        """
        Should use release returned from get_release_or_404, with a
        default channel of Release and default product of Firefox,
        and pass the version to l10n_utils.render
        """
        views.system_requirements(self.request, "27.0.1")
        get_release_or_404.assert_called_with("27.0.1", "Firefox")
        assert self.last_ctx["release"] == get_release_or_404.return_value
        assert self.last_ctx["version"] == "27.0.1"
        assert self.mock_render.call_args[0][1] == "firefox/releases/system_requirements.html"

    def test_enterprise_release_notes_route(self):
        """Enterprise release-note URLs resolve to the Enterprise release-notes view."""
        url = reverse("firefox.enterprise.releasenotes", args=["145.0", "release"])
        assert url == "/en-US/firefox/enterprise/145.0/releasenotes/"

        match = resolve(url)
        assert match.func == views.release_notes
        assert match.kwargs == {"version": "145.0", "product": "Firefox Enterprise"}

    def test_enterprise_system_requirements_route(self):
        """Enterprise system-requirement URLs resolve to the Enterprise view."""
        url = reverse("firefox.enterprise.system_requirements", args=["145.0"])
        assert url == "/en-US/firefox/enterprise/145.0/system-requirements/"

        match = resolve(url)
        assert match.func == views.system_requirements
        assert match.kwargs == {"version": "145.0", "product": "Firefox Enterprise"}

    def test_release_notes_template(self):
        """
        Should return correct template name based on channel
        and product
        """
        assert views.release_notes_template("Nightly", "Firefox") == "firefox/releases/nightly-notes.html"
        assert views.release_notes_template("Aurora", "Firefox") == "firefox/releases/aurora-notes.html"
        assert views.release_notes_template("Aurora", "Firefox", 35) == "firefox/releases/dev-browser-notes.html"
        assert views.release_notes_template("Aurora", "Firefox", 34) == "firefox/releases/aurora-notes.html"
        assert views.release_notes_template("Beta", "Firefox") == "firefox/releases/beta-notes.html"
        assert views.release_notes_template("Release", "Firefox") == "firefox/releases/release-notes.html"
        assert views.release_notes_template("ESR", "Firefox") == "firefox/releases/esr-notes.html"
        assert views.release_notes_template("", "") == "firefox/releases/release-notes.html"

    def test_enterprise_notes_heading_and_download_ctas(self):
        """
        Should name the product in the heading and point both download CTAs
        at the enterprise download page.
        """
        rendered = render_to_string(
            request=RequestFactory().get("/"),
            template_name="firefox/releases/release-notes.html",
            context={"release_notes": [], "release": enterprise_release()},
        )
        release_notes_document = BeautifulSoup(rendered, "html.parser")
        assert release_notes_document.select_one("h1").get_text(" ", strip=True) == "Firefox Enterprise Release Notes"
        for element_id in ("download-enterprise-primary", "download-enterprise-secondary"):
            button = release_notes_document.select_one(f"#{element_id}")
            assert button["href"] == "/en-US/enterprise/"
            assert button.get_text(strip=True) == "Request Early Access"

    def test_enterprise_subnav_entry_is_current_on_enterprise_notes(self):
        """Enterprise release notes mark Enterprise as the current subnavigation entry."""
        rendered = render_to_string(
            request=RequestFactory().get("/en-US/firefox/enterprise/145.0/releasenotes/"),
            template_name="firefox/releases/release-notes.html",
            context={"release_notes": [], "release": enterprise_release(), "has_enterprise_notes": True},
        )
        release_notes_document = BeautifulSoup(rendered, "html.parser")
        subnav_entries = [(link.get_text(strip=True), link.get("aria-current")) for link in release_notes_document.select(".fl-subnav-list a")]
        assert subnav_entries == [
            ("Desktop", None),
            ("Enterprise", "page"),
            ("Desktop Beta & Developer Edition", None),
            ("Desktop Nightly", None),
            ("Android", None),
            ("iOS", None),
        ]

    def test_enterprise_subnav_entry_hidden_until_enterprise_notes_are_live(self):
        """Without a live Enterprise release the subnav omits the Enterprise link, which would 404."""
        rendered = render_to_string(
            request=RequestFactory().get("/en-US/firefox/145.0/releasenotes/"),
            template_name="firefox/releases/release-notes.html",
            context={"release_notes": [], "release": enterprise_release(), "has_enterprise_notes": False},
        )
        release_notes_document = BeautifulSoup(rendered, "html.parser")
        subnav_entries = [link.get_text(strip=True) for link in release_notes_document.select(".fl-subnav-list a")]
        assert subnav_entries == [
            "Desktop",
            "Desktop Beta & Developer Edition",
            "Desktop Nightly",
            "Android",
            "iOS",
        ]

    def test_notes_template_includes_progressive_rollout_indicator_if_appropriate(self):
        for note_data, expected in [
            (
                {
                    "bug": None,
                    "created": "2023-10-18T15:00:45.721582+00:00",
                    "id": 789795,
                    "is_public": True,
                    "modified": "2023-11-14T03:22:59.082462+00:00",
                    "note": "Recently closed tabs now persist between sessions that don't have automatic session restore enabled. Manually restoring a previous session will continue to reopen any previously open tabs or windows.",  # noqa
                    "sort_num": 0,
                    "tag": "New",
                    "progressive_rollout": False,
                },
                False,
            ),
            (
                {
                    "bug": None,
                    "created": "2023-10-18T14:59:52.262138+00:00",
                    "id": 789794,
                    "is_public": True,
                    "modified": "2023-11-14T03:22:58.386974+00:00",
                    "note": "Gradually rolling out in Fx119, Firefox now allows you to edit PDFs by adding images and alt text, in addition to text and drawings.\r\n\r\n![screenshot of a photo of a red fox being added to a PDF. The alt text tool is open to the left of the photo, ready for a description to be added.][1]\r\n\r\n[1]: https://www.firefox.com/media/img/firefox/releasenotes/note-images/119_pdf_alt_text.png",  # noqa
                    "sort_num": 0,
                    "tag": "New",
                    "progressive_rollout": True,
                },
                True,
            ),
            (
                {
                    "bug": None,
                    "created": "2023-10-18T15:00:45.721582+00:00",
                    "id": 789795,
                    "is_public": True,
                    "modified": "2023-11-14T03:22:59.082462+00:00",
                    "note": "Recently closed tabs now persist between sessions that don't have automatic session restore enabled. Manually restoring a previous session will continue to reopen any previously open tabs or windows.",  # noqa
                    "sort_num": 0,
                    "tag": "New",
                    # Deliberately no progressive_rollout key/value pair
                },
                False,
            ),
        ]:
            fake_request = RequestFactory().get("/")

            with self.subTest(note_data=note_data, expected=expected):
                note = Note(data=note_data)
                fake_release = ProductRelease(
                    **{
                        "product": "Firefox",
                        "channel": "Release",
                        "version": "556.0",
                        "release_date": datetime.date.fromisoformat("2117-08-02"),
                        "created": datetime.datetime.fromisoformat("2117-03-21T13:19:13.668000+00:00"),
                        "modified": datetime.datetime.fromisoformat("2117-03-21T13:19:13.668000+00:00"),
                        "is_public": True,
                    }
                )
                fake_release_notes = [note]
                rendered = render_to_string(
                    request=fake_request,
                    template_name="firefox/releases/notes.html",
                    context={
                        "release_notes": fake_release_notes,
                        "release": fake_release,
                    },
                )
                assert ('class="release-note-progressive-rollout-indicator"' in rendered) is expected

    def test_notes_template_includes_country_list_if_progressive_rollout_is_enabled(self):
        for note_data, expected in [
            (
                {
                    "bug": None,
                    "created": "2023-10-18T15:00:45.721582+00:00",
                    "id": 789795,
                    "is_public": True,
                    "modified": "2023-11-14T03:22:59.082462+00:00",
                    "note": "Recently closed tabs now persist between sessions that don't have automatic session restore enabled. Manually restoring a previous session will continue to reopen any previously open tabs or windows.",  # noqa
                    "sort_num": 0,
                    "tag": "New",
                    "progressive_rollout": False,
                    "relevant_countries": [],
                },
                False,  # no country list to show and progressive rollout is not enabled
            ),
            (
                {
                    "bug": None,
                    "created": "2023-10-18T14:59:52.262138+00:00",
                    "id": 789794,
                    "is_public": True,
                    "modified": "2023-11-14T03:22:58.386974+00:00",
                    "note": "Gradually rolling out in Fx119, Firefox now allows you to edit PDFs by adding images and alt text, in addition to text and drawings.\r\n\r\n![screenshot of a photo of a red fox being added to a PDF. The alt text tool is open to the left of the photo, ready for a description to be added.][1]\r\n\r\n[1]: https://www.firefox.com/media/img/firefox/releasenotes/note-images/119_pdf_alt_text.png",  # noqa
                    "sort_num": 0,
                    "tag": "New",
                    "progressive_rollout": True,
                    "relevant_countries": [],
                },
                False,  # no country list to show even though progressive rollout is enabled
            ),
            (
                {
                    "bug": None,
                    "created": "2023-10-18T15:00:45.721582+00:00",
                    "id": 789795,
                    "is_public": True,
                    "modified": "2023-11-14T03:22:59.082462+00:00",
                    "note": "Recently closed tabs now persist between sessions that don't have automatic session restore enabled. Manually restoring a previous session will continue to reopen any previously open tabs or windows.",  # noqa
                    "sort_num": 0,
                    "tag": "New",
                    # Deliberately no progressive_rollout or country_list key/value pair
                },
                False,  # no data to drive either thing
            ),
            (
                {
                    "bug": None,
                    "created": "2023-10-18T14:59:52.262138+00:00",
                    "id": 789794,
                    "is_public": True,
                    "modified": "2023-11-14T03:22:58.386974+00:00",
                    "note": "Gradually rolling out in Fx119, Firefox now allows you to edit PDFs by adding images and alt text, in addition to text and drawings.\r\n\r\n![screenshot of a photo of a red fox being added to a PDF. The alt text tool is open to the left of the photo, ready for a description to be added.][1]\r\n\r\n[1]: https://www.firefox.com/media/img/firefox/releasenotes/note-images/119_pdf_alt_text.png",  # noqa
                    "sort_num": 0,
                    "tag": "New",
                    "progressive_rollout": True,
                    "relevant_countries": [{"name": "Antarctica", "code": "AQ"}, {"name": "Åland Islands", "code": "AX"}],
                },
                True,  # Should see the country list because progressive rollout is enabled and there is a country list
            ),
            (
                {
                    "bug": None,
                    "created": "2023-10-18T14:59:52.262138+00:00",
                    "id": 789794,
                    "is_public": True,
                    "modified": "2023-11-14T03:22:58.386974+00:00",
                    "note": "Gradually rolling out in Fx119, Firefox now allows you to edit PDFs by adding images and alt text, in addition to text and drawings.\r\n\r\n![screenshot of a photo of a red fox being added to a PDF. The alt text tool is open to the left of the photo, ready for a description to be added.][1]\r\n\r\n[1]: https://www.firefox.com/media/img/firefox/releasenotes/note-images/119_pdf_alt_text.png",  # noqa
                    "sort_num": 0,
                    "tag": "New",
                    "progressive_rollout": False,
                    "relevant_countries": [{"name": "Antarctica", "code": "AQ"}, {"name": "Åland Islands", "code": "AX"}],
                },
                False,  # No country list shown because progressive rollout is disabled, even though there is a country list
            ),
        ]:
            fake_request = RequestFactory().get("/")

            with self.subTest(note_data=note_data, expected=expected):
                note = Note(data=note_data)
                fake_release = ProductRelease(
                    **{
                        "product": "Firefox",
                        "channel": "Release",
                        "version": "556.0",
                        "release_date": datetime.date.fromisoformat("2117-08-02"),
                        "created": datetime.datetime.fromisoformat("2117-03-21T13:19:13.668000+00:00"),
                        "modified": datetime.datetime.fromisoformat("2117-03-21T13:19:13.668000+00:00"),
                        "is_public": True,
                    }
                )
                fake_release_notes = [note]
                rendered = render_to_string(
                    request=fake_request,
                    template_name="firefox/releases/notes.html",
                    context={
                        "release_notes": fake_release_notes,
                        "release": fake_release,
                    },
                )
                assert ('class="relevant-countries"' in rendered) is expected

                assert ("Åland Islands" in rendered) is expected
                assert ("Antarctica" in rendered) is expected

                # Country codes are never included in the markup
                assert "AX" not in rendered
                assert "AQ" not in rendered

    def test_notes_template_section_order(self):
        """Unresolved issues sit right after Changed, ahead of the long developer and web platform sections."""
        tags = ["Community", "Known", "Resolved", "HTML5", "Developer", "Enterprise", "Changed", "Fixed", "Labs", "New"]
        release = ProductRelease(
            product="Firefox",
            channel="Release",
            version="556.0",
            release_date=datetime.date.fromisoformat("2117-08-02"),
            created=datetime.datetime.fromisoformat("2117-03-21T13:19:13.668000+00:00"),
            modified=datetime.datetime.fromisoformat("2117-03-21T13:19:13.668000+00:00"),
            is_public=True,
        )
        rendered = render_to_string(
            request=RequestFactory().get("/"),
            template_name="firefox/releases/notes.html",
            context={
                "release_notes": [Note(data={"id": note_id, "tag": tag}) for note_id, tag in enumerate(tags)],
                "release": release,
            },
        )
        release_notes_document = BeautifulSoup(rendered, "html.parser")
        section_ids = [section["id"] for section in release_notes_document.select(".c-release-notes > [id]")]
        assert section_ids == ["new", "labs", "fixed", "changed", "known", "enterprise", "developer", "html5", "resolved", "community"]

    @override_settings(DEV=False)
    def test_non_public_release(self):
        """
        Should raise 404 if release is not public and not settings.DEV, unless
        the include_drafts option is enabled
        """
        with self.assertRaises(Http404):
            views.get_release_or_404("58.0a1", "Firefox")
        assert not views.get_release_or_404("58.0a1", "Firefox", True).is_public
        with self.assertRaises(Http404):
            views.get_release_or_404("58.0a1", "Firefox for Android")
        assert not views.get_release_or_404("58.0a1", "Firefox for Android", True).is_public

    def test_no_equivalent_release_url(self):
        """
        Should return None
        """
        release = Mock()
        release.equivalent_android_release.return_value = None
        release.equivalent_desktop_release.return_value = None
        assert views.equivalent_release_url(release) is None

    def test_android_equivalent_release_url(self):
        """
        Should return the url for the equivalent android release
        """
        release = Mock()
        assert views.equivalent_release_url(release) == release.equivalent_android_release.return_value.get_absolute_url.return_value

    def test_desktop_equivalent_release_url(self):
        """
        Should return the url for the equivalent desktop release
        """
        release = Mock()
        release.equivalent_android_release.return_value = None
        assert views.equivalent_release_url(release) == release.equivalent_desktop_release.return_value.get_absolute_url.return_value

    def test_get_download_url_android(self):
        """
        Shoud return the download link for the release.channel from
        android_builds. Note that the channel names are from ship-it, so those
        are different from the internal names like release, beta or alpha.
        """
        store_url = "https://play.google.com/store/apps/details?id=%s"

        release = Mock(product="Firefox for Android", channel="Release")
        link = views.get_download_url(release)
        assert link.startswith(store_url % "org.mozilla.firefox")

        release = Mock(product="Firefox for Android", channel="Beta")
        link = views.get_download_url(release)
        assert link.startswith(store_url % "org.mozilla.firefox_beta")

        release = Mock(product="Firefox for Android", channel="Nightly")
        link = views.get_download_url(release)
        assert link.startswith(store_url % "org.mozilla.fenix")

    def test_check_url(self):
        with self.activate_locale("en-US"):
            assert views.check_url("Firefox for Android", "45.0") == "https://support.mozilla.org/kb/will-firefox-work-my-mobile-device"
            assert views.check_url("Firefox for Android", "46.0") == "/en-US/firefox/android/46.0/system-requirements/"
            assert views.check_url("Firefox for iOS", "1.4") == "/en-US/firefox/ios/1.4/system-requirements/"
            assert views.check_url("Firefox Enterprise", "145.0") == "/en-US/firefox/enterprise/145.0/system-requirements/"
            assert views.check_url("Firefox", "42.0") == "/en-US/firefox/42.0/system-requirements/"

    @override_settings(DEV=False)
    def test_nightly_feed(self):
        """Nightly Notes feed should be served with public changes"""
        views.nightly_feed(self.request)
        assert len(self.last_ctx["notes"]) == 24
        assert self.last_ctx["notes"][0].id == 787237
        assert self.last_ctx["notes"][1].id == 787246
        assert self.last_ctx["notes"][2].id == 787245
        assert self.last_ctx["notes"][3].id == 787115
        assert self.last_ctx["notes"][4].id == 787108

    @override_settings(DEV=True)
    def test_nightly_feed_dev_mode(self):
        """Nightly Notes feed should be served with all changes in DEV"""
        views.nightly_feed(self.request)
        assert len(self.last_ctx["notes"]) == 26


class TestReleaseNotesIndex(TestCase):
    pd_cache = caches["product-details"]

    def setUp(self):
        self.pd_cache.clear()

    @patch("springfield.releasenotes.views.l10n_utils.render")
    def test_relnotes_index_firefox(self, render_mock):
        firefox_desktop = FirefoxDesktop(json_dir=DATA_PATH)
        with patch("springfield.releasenotes.views.firefox_desktop", firefox_desktop):
            render_mock().render.return_value = HttpResponse("")
            with self.activate_locale("en-US"):
                self.client.get(reverse("firefox.releases.index"))
            releases = render_mock.call_args[0][2]["releases"]
            assert len(releases) == len(firefox_desktop.firefox_history_major_releases)
            assert releases[0][0] == 82.0
            assert releases[0][1]["major"] == "82.0"
            assert releases[0][1]["minor"] == ["82.0.1", "82.0.2", "82.0.3"]
            assert releases[4][0] == 78.0
            assert releases[4][1]["major"] == "78.0"
            assert releases[4][1]["minor"] == ["78.0.1", "78.0.2", "78.1.0", "78.2.0", "78.3.0", "78.3.1", "78.4.0", "78.4.1"]
            assert releases[49][0] == 33.1
            assert releases[49][1]["major"] == "33.1"
            assert releases[49][1]["minor"] == ["33.1.1"]
            assert releases[50][0] == 33.0
            assert releases[50][1]["major"] == "33.0"
            assert releases[50][1]["minor"] == ["33.0.1", "33.0.2", "33.0.3"]
            assert releases[52][0] == 31.0
            assert releases[52][1]["major"] == "31.0"
            assert releases[52][1]["minor"] == [
                "31.1.0",
                "31.1.1",
                "31.2.0",
                "31.3.0",
                "31.4.0",
                "31.5.0",
                "31.5.2",
                "31.5.3",
                "31.6.0",
                "31.7.0",
                "31.8.0",
            ]
            assert releases[69][1]["major"] == "14.0.1"
            assert releases[69][1]["minor"] == []
            # ensure v5.0 doesn't match v50.0
            assert releases[78][1]["major"] == "5.0"
            assert releases[78][1]["minor"] == ["5.0.1"]


class TestNotesRedirects(TestCase):
    def _test(self, url_from, url_to):
        with self.activate_locale("en-US"):
            url = "/en-US" + url_from
        response = self.client.get(url)
        assert response.status_code == 302
        assert response["Location"] == "/en-US" + url_to

    @patch(
        "springfield.releasenotes.views.get_latest_release_or_404",
        Mock(return_value=ProductRelease(product="Firefox", version="22.0", channel="Release")),
    )
    def test_desktop_release_version(self):
        self._test("/firefox/notes/", "/firefox/22.0/releasenotes/")
        self._test("/firefox/latest/releasenotes/", "/firefox/22.0/releasenotes/")

    @patch(
        "springfield.releasenotes.views.get_latest_release_or_404",
        Mock(return_value=ProductRelease(product="Firefox", version="23.0beta", channel="Beta")),
    )
    def test_desktop_beta_version(self):
        self._test("/firefox/beta/notes/", "/firefox/23.0beta/releasenotes/")

    @patch(
        "springfield.releasenotes.views.get_latest_release_or_404",
        Mock(return_value=ProductRelease(product="Firefox", version="23.0beta", channel="Beta")),
    )
    def test_desktop_developer_version(self):
        self._test("/firefox/developer/notes/", "/firefox/23.0beta/releasenotes/")

    @patch(
        "springfield.releasenotes.views.get_latest_release_or_404",
        Mock(return_value=ProductRelease(product="Firefox", version="24.2.0", channel="ESR")),
    )
    def test_desktop_esr_version(self):
        self._test("/firefox/organizations/notes/", "/firefox/24.2.0/releasenotes/")

    @patch(
        "springfield.releasenotes.views.get_latest_release_or_404",
        Mock(return_value=ProductRelease(product="Firefox for Android", version="22.0", channel="Release")),
    )
    def test_android_release_version(self):
        self._test("/firefox/android/notes/", "/firefox/android/22.0/releasenotes/")

    @patch(
        "springfield.releasenotes.views.get_latest_release_or_404",
        Mock(return_value=ProductRelease(product="Firefox for Android", version="23.0beta", channel="Beta")),
    )
    def test_android_beta_version(self):
        self._test("/firefox/android/beta/notes/", "/firefox/android/23.0beta/releasenotes/")

    @patch(
        "springfield.releasenotes.views.get_latest_release_or_404",
        Mock(return_value=ProductRelease(product="Firefox for Android", version="24.0a2", channel="Aurora")),
    )
    def test_android_aurora_version(self):
        self._test("/firefox/android/aurora/notes/", "/firefox/android/24.0a2/auroranotes/")

    @patch(
        "springfield.releasenotes.views.get_latest_release_or_404",
        Mock(return_value=ProductRelease(product="Firefox for iOS", version="1.4", channel="Release")),
    )
    def test_ios_release_version(self):
        self._test("/firefox/ios/notes/", "/firefox/ios/1.4/releasenotes/")


class TestSysreqRedirect(TestCase):
    def _test(self, url_from, url_to):
        with self.activate_locale("en-US"):
            url = "/en-US" + url_from
        response = self.client.get(url)
        assert response.status_code == 302
        assert response["Location"] == "/en-US" + url_to

    @patch(
        "springfield.releasenotes.views.get_latest_release_or_404",
        Mock(return_value=ProductRelease(product="Firefox", version="22.0", channel="Release")),
    )
    def test_desktop_release_version(self):
        self._test("/firefox/system-requirements/", "/firefox/22.0/system-requirements/")

    @patch(
        "springfield.releasenotes.views.get_latest_release_or_404",
        Mock(return_value=ProductRelease(product="Firefox", version="23.0beta", channel="Beta")),
    )
    def test_desktop_beta_version(self):
        self._test("/firefox/beta/system-requirements/", "/firefox/23.0beta/system-requirements/")

    @patch(
        "springfield.releasenotes.views.get_latest_release_or_404",
        Mock(return_value=ProductRelease(product="Firefox", version="23.0beta", channel="Beta")),
    )
    def test_desktop_developer_version(self):
        self._test("/firefox/developer/system-requirements/", "/firefox/23.0beta/system-requirements/")

    @patch(
        "springfield.releasenotes.views.get_latest_release_or_404",
        Mock(return_value=ProductRelease(product="Firefox", version="24.2.0", channel="ESR")),
    )
    def test_desktop_esr_version(self):
        self._test("/firefox/organizations/system-requirements/", "/firefox/24.2.0/system-requirements/")


class TestAdjacentMajorReleases(TestCase):
    """Tests for get_adjacent_major_releases() pagination helper."""

    def _make_release(self, version, product="Firefox", channel="Release", is_public=True):
        """Helper to create mock release objects."""
        release = Mock()
        release.version = version
        release.product = product
        release.channel = channel
        release.is_public = is_public
        # Parse major version from version string (e.g., "146.0" -> 146)
        release.major_version_int = int(version.split(".")[0])
        release.get_absolute_url.return_value = f"/en-US/firefox/{version}/releasenotes/"
        return release

    @patch("springfield.releasenotes.views.get_release")
    def test_returns_both_adjacent_releases(self, mock_get_release):
        """Should return URLs for both previous and next major releases."""
        release = self._make_release("146.0")

        prev_release = self._make_release("145.0")
        next_release = self._make_release("147.0")

        def get_release_side_effect(product, version, channel):
            if version == "145.0":
                return prev_release
            if version == "147.0":
                return next_release
            return None

        mock_get_release.side_effect = get_release_side_effect

        result = views.get_adjacent_major_releases(release)

        assert result["previous"]["url"] == "/en-US/firefox/145.0/releasenotes/"
        assert result["previous"]["version"] == "145.0"
        assert result["next"]["url"] == "/en-US/firefox/147.0/releasenotes/"
        assert result["next"]["version"] == "147.0"

    @patch("springfield.releasenotes.views.get_release")
    def test_no_previous_for_version_1(self, mock_get_release):
        """Should return None for previous when at version 1."""
        release = self._make_release("1.0")
        release.major_version_int = 1

        next_release = self._make_release("2.0")
        mock_get_release.return_value = next_release

        result = views.get_adjacent_major_releases(release)

        assert result["previous"] is None
        assert result["next"] is not None
        # Should only call get_release for next version (2.0), not 0.0
        mock_get_release.assert_called_once_with("Firefox", "2.0", "Release")

    @patch("springfield.releasenotes.views.get_release")
    def test_no_next_when_latest_release(self, mock_get_release):
        """Should return None for next when release doesn't exist."""
        release = self._make_release("147.0")

        prev_release = self._make_release("146.0")

        def get_release_side_effect(product, version, channel):
            if version == "146.0":
                return prev_release
            return None  # 148.0 doesn't exist

        mock_get_release.side_effect = get_release_side_effect

        result = views.get_adjacent_major_releases(release)

        assert result["previous"] is not None
        assert result["next"] is None

    def test_minor_release_has_no_pagination(self):
        """Minor releases (146.0.1) should not show pagination."""
        release = self._make_release("146.0.1")
        release.major_version_int = 146

        result = views.get_adjacent_major_releases(release)

        # Minor releases should not show pagination controls
        assert result["previous"] is None
        assert result["next"] is None

    @patch("springfield.releasenotes.views.get_release")
    def test_respects_product(self, mock_get_release):
        """Should only query releases for the same product."""
        release = self._make_release("146.0", product="Firefox for Android")

        mock_get_release.return_value = None

        views.get_adjacent_major_releases(release)

        # Verify calls used correct product
        calls = mock_get_release.call_args_list
        assert all(call[0][0] == "Firefox for Android" for call in calls)

    def test_returns_none_for_beta_channel(self):
        """Should return no pagination for Beta channel."""
        release = self._make_release("147.0", channel="Beta")

        result = views.get_adjacent_major_releases(release)

        assert result["previous"] is None
        assert result["next"] is None

    def test_returns_none_for_nightly_channel(self):
        """Should return no pagination for Nightly channel."""
        release = self._make_release("148.0", channel="Nightly")

        result = views.get_adjacent_major_releases(release)

        assert result["previous"] is None
        assert result["next"] is None

    def test_returns_none_for_ios(self):
        """Should return no pagination for iOS releases."""
        release = self._make_release("146.0", product="Firefox for iOS")

        result = views.get_adjacent_major_releases(release)

        assert result["previous"] is None
        assert result["next"] is None

    @patch("springfield.releasenotes.views.ProductRelease")
    def test_esr_queries_database(self, mock_ProductRelease):
        """ESR releases should query DB since versions skip."""
        release = self._make_release("128.0esr", channel="ESR")
        release.major_version_int = 128

        # Mock ESR releases in DB
        esr_115 = self._make_release("115.0esr", channel="ESR")
        esr_140 = self._make_release("140.0esr", channel="ESR")

        # Mock the queryset chain: filter -> annotate -> only -> filter -> order_by -> first
        mock_qs = Mock()
        mock_ProductRelease.objects.filter.return_value.annotate.return_value.only.return_value = mock_qs

        def filter_side_effect(**kwargs):
            filter_mock = Mock()
            if "major_int__lt" in kwargs:
                # Previous: return 115.0esr
                filter_mock.order_by.return_value.first.return_value = esr_115
            elif "major_int__gt" in kwargs:
                # Next: return 140.0esr
                filter_mock.order_by.return_value.first.return_value = esr_140
            return filter_mock

        mock_qs.filter.side_effect = filter_side_effect

        result = views.get_adjacent_major_releases(release)

        # Should find 115.0esr as previous (not 127.0esr which doesn't exist)
        assert result["previous"]["version"] == "115.0esr"
        # Should find 140.0esr as next (not 129.0esr)
        assert result["next"]["version"] == "140.0esr"

    @patch("springfield.releasenotes.views.ProductRelease")
    def test_esr_no_previous_for_first(self, mock_ProductRelease):
        """First ESR release should have no previous."""
        release = self._make_release("115.0esr", channel="ESR")
        release.major_version_int = 115

        esr_128 = self._make_release("128.0esr", channel="ESR")

        # Mock the queryset chain: filter -> annotate -> only -> filter -> order_by -> first
        mock_qs = Mock()
        mock_ProductRelease.objects.filter.return_value.annotate.return_value.only.return_value = mock_qs

        def filter_side_effect(**kwargs):
            filter_mock = Mock()
            if "major_int__lt" in kwargs:
                # No previous for first ESR
                filter_mock.order_by.return_value.first.return_value = None
            elif "major_int__gt" in kwargs:
                # Next: return 128.0esr
                filter_mock.order_by.return_value.first.return_value = esr_128
            return filter_mock

        mock_qs.filter.side_effect = filter_side_effect

        result = views.get_adjacent_major_releases(release)

        assert result["previous"] is None
        assert result["next"]["version"] == "128.0esr"

    @patch("springfield.releasenotes.views.ProductRelease")
    def test_esr_no_next_for_latest(self, mock_ProductRelease):
        """Latest ESR release should have no next."""
        release = self._make_release("128.0esr", channel="ESR")
        release.major_version_int = 128

        esr_115 = self._make_release("115.0esr", channel="ESR")

        # Mock the queryset chain: filter -> annotate -> only -> filter -> order_by -> first
        mock_qs = Mock()
        mock_ProductRelease.objects.filter.return_value.annotate.return_value.only.return_value = mock_qs

        def filter_side_effect(**kwargs):
            filter_mock = Mock()
            if "major_int__lt" in kwargs:
                # Previous: return 115.0esr
                filter_mock.order_by.return_value.first.return_value = esr_115
            elif "major_int__gt" in kwargs:
                # No next for latest ESR
                filter_mock.order_by.return_value.first.return_value = None
            return filter_mock

        mock_qs.filter.side_effect = filter_side_effect

        result = views.get_adjacent_major_releases(release)

        assert result["previous"]["version"] == "115.0esr"
        assert result["next"] is None

    @patch("springfield.releasenotes.views.ProductRelease")
    def test_esr_excludes_minor_point_releases(self, mock_ProductRelease):
        """ESR pagination should not break on minor point releases like 102.2.0esr."""
        release = self._make_release("128.0esr", channel="ESR")
        release.major_version_int = 128

        # Mock the queryset - ensure the regex filter is used
        mock_qs = Mock()
        mock_ProductRelease.objects.filter.return_value.annotate.return_value.only.return_value = mock_qs
        mock_qs.filter.return_value.order_by.return_value.first.return_value = None

        # Should not raise an error
        views.get_adjacent_major_releases(release)

        # Verify filter was called with regex pattern
        filter_call = mock_ProductRelease.objects.filter.call_args
        assert "version__regex" in filter_call.kwargs


class TestReleaseNotesPaginationContext(TestCase):
    """Tests that pagination context is passed to template."""

    @override_settings(DEV=False)
    def setUp(self):
        caches["release-notes"].clear()
        self.factory = RequestFactory()
        self.request = self.factory.get("/")
        self.render_patch = patch("springfield.releasenotes.views.l10n_utils.render")
        self.mock_render = self.render_patch.start()
        self.mock_render.return_value.has_header.return_value = False

    def tearDown(self):
        self.render_patch.stop()

    @property
    def last_ctx(self):
        return self.mock_render.call_args[0][2]

    @patch("springfield.releasenotes.views.get_adjacent_major_releases")
    @patch("springfield.releasenotes.views.get_release_or_404")
    @patch("springfield.releasenotes.views.equivalent_release_url")
    def test_pagination_in_context(self, mock_equiv, mock_get_release, mock_get_adjacent):
        """release_notes view should include pagination in context."""
        mock_release = mock_get_release.return_value
        mock_release.major_version = "146"
        mock_release.get_notes.return_value = []
        mock_release.product = "Firefox"

        mock_get_adjacent.return_value = {
            "previous": {"url": "/firefox/145.0/releasenotes/", "version": "145.0"},
            "next": {"url": "/firefox/147.0/releasenotes/", "version": "147.0"},
        }

        views.release_notes(self.request, "146.0")

        assert "pagination" in self.last_ctx
        assert self.last_ctx["pagination"]["previous"]["version"] == "145.0"
        assert self.last_ctx["pagination"]["next"]["version"] == "147.0"
