# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import json
import tempfile
from io import StringIO
from pathlib import Path
from unittest.mock import call, patch

from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, TransactionTestCase

import everett
import pytest
from wagtail.models import Page
from wagtail_localize.models import StringTranslation, Translation, TranslationSource

from springfield.cms import icon_utils
from springfield.cms.management.commands.create_pretranslated_phrases import PHRASES
from springfield.cms.models import PretranslatedPhrase
from springfield.cms.tests.factories import LocaleFactory, SimpleRichTextPageFactory


@patch("springfield.cms.management.commands.bootstrap_local_admin.sys.stdout.write")
class BootstrapLocalAdminTests(TransactionTestCase):
    def _run_test(self, mock_write, expected_output):
        out = StringIO()
        call_command("bootstrap_local_admin", stdout=out)
        output = mock_write.call_args_list
        self.assertEqual(output, expected_output)

    @patch.dict("os.environ", {"WAGTAIL_ADMIN_EMAIL": "", "WAGTAIL_ADMIN_PASSWORD": ""})
    def test_no_env_vars_available(self, mock_write):
        self._run_test(
            mock_write=mock_write,
            expected_output=[
                call("Not bootstrapping an Admin user: WAGTAIL_ADMIN_EMAIL not defined in environment\n"),
            ],
        )

    @patch.dict("os.environ", {"WAGTAIL_ADMIN_EMAIL": "test@mozilla.com", "WAGTAIL_ADMIN_PASSWORD": ""})
    def test_email_available(self, mock_write):
        self._run_test(
            mock_write=mock_write,
            expected_output=[
                call("Created Admin user test@mozilla.com for local SSO use\n"),
            ],
        )

    @patch.dict("os.environ", {"WAGTAIL_ADMIN_EMAIL": "test@example.com", "WAGTAIL_ADMIN_PASSWORD": ""})
    def test_email_available_but_not_moco(self, mock_write):
        self._run_test(
            mock_write=mock_write,
            expected_output=[
                call("Not bootstrapping an Admin user: WAGTAIL_ADMIN_EMAIL is not a @mozilla.com email address\n"),
            ],
        )

    @patch.dict("os.environ", {"WAGTAIL_ADMIN_EMAIL": "test@mozilla.com", "WAGTAIL_ADMIN_PASSWORD": "secret"})
    def test_email_and_password_available(self, mock_write):
        self._run_test(
            mock_write=mock_write,
            expected_output=[
                call("Created Admin user test@mozilla.com with password 'secret'\n"),
            ],
        )

    @patch.dict("os.environ", {"WAGTAIL_ADMIN_EMAIL": "", "WAGTAIL_ADMIN_PASSWORD": ""})
    def test_only_password_available(self, mock_write):
        self._run_test(
            mock_write=mock_write,
            expected_output=[
                call("Not bootstrapping an Admin user: WAGTAIL_ADMIN_EMAIL not defined in environment\n"),
            ],
        )

    @patch.dict("os.environ", {"WAGTAIL_ADMIN_EMAIL": "test@mozilla.com", "WAGTAIL_ADMIN_PASSWORD": ""})
    def test_existing_user_exists_email_only(self, mock_write):
        out = StringIO()
        call_command("bootstrap_local_admin", stdout=out)
        call_command("bootstrap_local_admin", stdout=out)
        output = mock_write.call_args_list
        expected_output = [
            call("Created Admin user test@mozilla.com for local SSO use\n"),
            call("Admin user test@mozilla.com already exists\n"),
        ]
        self.assertEqual(output, expected_output)

    @patch.dict("os.environ", {"WAGTAIL_ADMIN_EMAIL": "test@mozilla.com", "WAGTAIL_ADMIN_PASSWORD": "secret"})
    def test_existing_user_exists_email_and_password(self, mock_write):
        out = StringIO()
        call_command("bootstrap_local_admin", stdout=out)
        call_command("bootstrap_local_admin", stdout=out)
        output = mock_write.call_args_list
        expected_output = [
            call("Created Admin user test@mozilla.com with password 'secret'\n"),
            call("Admin user test@mozilla.com already exists\n"),
        ]
        self.assertEqual(output, expected_output)


@patch("springfield.cms.management.commands.bootstrap_demo_server_admins.sys.stdout.write")
class BootstrapDemoAdminsTests(TransactionTestCase):
    maxDiff = None

    def _run_test(self, mock_write, expected_output):
        out = StringIO()
        call_command("bootstrap_demo_server_admins", stdout=out)
        output = mock_write.call_args_list
        self.assertEqual(output, expected_output)

    @patch.dict("os.environ", {"DEMO_SERVER_ADMIN_USERS": ""})
    def test_no_env_vars_available(self, mock_write):
        self._run_test(
            mock_write=mock_write,
            expected_output=[
                call("Not bootstrapping users: DEMO_SERVER_ADMIN_USERS not set\n"),
            ],
        )

    @patch.dict("os.environ", {"DEMO_SERVER_ADMIN_USERS": ","})
    def test_only_empty_list_available(self, mock_write):
        with self.assertRaises(everett.InvalidValueError):
            self._run_test(
                mock_write=None,
                expected_output=None,
            )

    @patch.dict("os.environ", {"DEMO_SERVER_ADMIN_USERS": "test@mozilla.com, test2@mozilla.com,  test3@mozilla.com "})
    def test_multiple_emails_available(self, mock_write):
        self._run_test(
            mock_write=mock_write,
            expected_output=[
                call("Bootstrapping 3 SSO users\n"),
                call("Created Admin user test@mozilla.com for local SSO use\n"),
                call("Created Admin user test2@mozilla.com for local SSO use\n"),
                call("Created Admin user test3@mozilla.com for local SSO use\n"),
            ],
        )

    @patch.dict("os.environ", {"DEMO_SERVER_ADMIN_USERS": "testadmin@mozilla.com"})
    def test_single_email_available(self, mock_write):
        self._run_test(
            mock_write=mock_write,
            expected_output=[
                call("Bootstrapping 1 SSO users\n"),
                call("Created Admin user testadmin@mozilla.com for local SSO use\n"),
            ],
        )

    @patch.dict("os.environ", {"DEMO_SERVER_ADMIN_USERS": "testadmin@mozilla.com"})
    def test_user_created_has_appropriate_perms(self, mock_write):
        self._run_test(
            mock_write=mock_write,
            expected_output=[
                call("Bootstrapping 1 SSO users\n"),
                call("Created Admin user testadmin@mozilla.com for local SSO use\n"),
            ],
        )
        user = User.objects.get(email="testadmin@mozilla.com")
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)
        self.assertFalse(user.has_usable_password())

    @patch.dict("os.environ", {"DEMO_SERVER_ADMIN_USERS": "test@mozilla.com, test2@mozilla.com, test3@mozilla.com"})
    def test_multiple_emails_available_but_exist_already_somehow(self, mock_write):
        # This is not likely to happen in reality, but worth testing
        self._run_test(
            mock_write=mock_write,
            expected_output=[
                call("Bootstrapping 3 SSO users\n"),
                call("Created Admin user test@mozilla.com for local SSO use\n"),
                call("Created Admin user test2@mozilla.com for local SSO use\n"),
                call("Created Admin user test3@mozilla.com for local SSO use\n"),
            ],
        )
        mock_write.reset_mock()
        self._run_test(
            mock_write=mock_write,
            expected_output=[
                call("Bootstrapping 3 SSO users\n"),
                call("User test@mozilla.com already exists - not creating\n"),
                call("User test2@mozilla.com already exists - not creating\n"),
                call("User test3@mozilla.com already exists - not creating\n"),
            ],
        )


class SmartlingSyncTests(TestCase):
    @patch("springfield.cms.management.commands.run_smartling_sync.call_command")
    def test_sentry_logging_for_run_smartling_sync_command(self, mock_call_command):
        test_exception = Exception("Boom!")
        mock_call_command.side_effect = test_exception
        with patch("springfield.cms.management.commands.run_smartling_sync.capture_exception") as mock_capture_exception:
            call_command("run_smartling_sync")
        mock_capture_exception.assert_called_once_with(test_exception)

    @patch("springfield.cms.management.commands.bootstrap_local_admin.sys.stderr.write")
    @patch("springfield.cms.management.commands.run_smartling_sync.call_command")
    def test_error_messaging_for_run_smartling_sync_command(self, mock_call_command, mock_stderr_write):
        test_exception = Exception("Boom!")
        mock_call_command.side_effect = test_exception
        call_command("run_smartling_sync")

        expected_output = "\nsync_smartling did not execute successfully: Boom!\n"
        output = mock_stderr_write.call_args_list[0][0][0]
        self.assertEqual(output, expected_output)


# ---------------------------------------------------------------------------
# Helpers shared by LinkTranslationsAfterExport tests
# ---------------------------------------------------------------------------


def _run_link_translations(**options):
    """Run link_translations_after_export; return (stdout_str, stderr_str)."""
    out = StringIO()
    err = StringIO()
    call_command("link_translations_after_export", stdout=out, stderr=err, **options)
    return out.getvalue(), err.getvalue()


def _clear_localize_records():
    """Delete all wagtail_localize records to simulate the post-DB-export state."""
    TranslationSource.objects.all().delete()
    # Cascades via FK to Translation, StringTranslation, StringSegment, etc.


def _make_translated_page(target_locale, *, en_slug, en_title, translated_title=None):
    """
    Create an en-US content page (under the existing site home) and copy it to
    *target_locale*.  If *translated_title* is provided the translated page is
    updated and published with that title so that a StringTranslation can later
    be inferred.  Returns (en_page, translated_page).
    """
    en_home = Page.objects.get(slug="home")
    en_page = SimpleRichTextPageFactory(parent=en_home, slug=en_slug, title=en_title)
    translated_page = en_page.copy_for_translation(target_locale)
    if translated_title:
        translated_page.title = translated_title
        translated_page.save_revision().publish()
    return en_page, translated_page


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestLinkTranslationsAfterExport:
    """Tests for the link_translations_after_export management command."""

    def test_no_pages(self):
        """Command completes cleanly when there are no multi-locale page groups."""
        out, err = _run_link_translations()
        assert "TranslationSources: 0" in out
        assert "Translations: 0" in out
        assert "StringTranslations: 0" in out
        assert "Errors: 0" in out
        assert err == ""

    def test_untranslated_page(self):
        """A page existing only in one locale creates no wagtail_localize records."""
        en_home = Page.objects.get(slug="home")
        SimpleRichTextPageFactory(parent=en_home, slug="en-only", title="English Only")
        _clear_localize_records()

        out, err = _run_link_translations()

        # There were no errors.
        assert "Errors: 0" in out
        assert err == ""
        # Nothing was translated.
        assert TranslationSource.objects.count() == 0
        assert Translation.objects.count() == 0
        assert "TranslationSources: 0" in out

    def test_translated_page_creates_structural_records(self):
        """TranslationSource and Translation records are recreated for translated pages."""
        en_home = Page.objects.get(slug="home")
        fr_locale = LocaleFactory(language_code="fr")
        en_home.copy_for_translation(fr_locale)

        en_page, _ = _make_translated_page(fr_locale, en_slug="structural-en", en_title="Structural EN")
        _clear_localize_records()

        assert TranslationSource.objects.count() == 0
        assert Translation.objects.count() == 0

        out, err = _run_link_translations()

        # There were no errors.
        assert "Errors: 0" in out
        assert err == ""
        # Two multi-locale groups: en_home↔fr_home and en_page↔fr_page
        assert TranslationSource.objects.count() == 2
        assert Translation.objects.filter(enabled=True).count() == 2
        # The content page's group is specifically linked
        en_home_source = TranslationSource.objects.get(object_id=str(en_home.translation_key))
        assert Translation.objects.filter(source=en_home_source, target_locale=fr_locale, enabled=True).exists()
        en_page_source = TranslationSource.objects.get(object_id=str(en_page.translation_key))
        assert Translation.objects.filter(source=en_page_source, target_locale=fr_locale, enabled=True).exists()

    def test_translated_page_creates_string_translations(self):
        """StringTranslation records are created when translated content differs from source."""
        en_home = Page.objects.get(slug="home")
        fr_locale = LocaleFactory(language_code="fr")
        fr_home = en_home.copy_for_translation(fr_locale)

        en_page, fr_page = _make_translated_page(
            fr_locale,
            en_slug="string-en",
            en_title="English Title",
            translated_title="Titre français",
        )
        _clear_localize_records()
        assert StringTranslation.objects.count() == 0

        out, err = _run_link_translations()

        # There were no errors.
        assert "Errors: 0" in out
        assert err == ""
        # StringTranslations were created
        assert StringTranslation.objects.count() == 2
        # There is a StringTranslation for the fr homepage slug (the fr homepage
        # exists because the translated fr page needs a homepage to exist)
        assert StringTranslation.objects.filter(data=fr_home.slug).exists()
        # There is a StringTranslation for the translated page in the fr locale
        assert StringTranslation.objects.filter(data=fr_page.title).exists()
        # The fr_page slug matches the en_page slug, so there is no StringTranslation for it
        assert en_page.slug == fr_page.slug

    def test_dry_run(self):
        """--dry-run prints a warning but makes no DB changes."""
        en_home = Page.objects.get(slug="home")
        fr_locale = LocaleFactory(language_code="fr")
        en_home.copy_for_translation(fr_locale)
        _make_translated_page(fr_locale, en_slug="dry-run-en", en_title="Dry Run EN")
        _clear_localize_records()

        out, err = _run_link_translations(dry_run=True)

        # There were no errors.
        assert "Errors: 0" in out
        assert err == ""
        # No translations were created
        assert TranslationSource.objects.count() == 0
        assert Translation.objects.count() == 0
        assert "DRY RUN" in out

    def test_skip_string_translations(self):
        """--skip-string-translations creates structural records but no StringTranslations."""
        en_home = Page.objects.get(slug="home")
        fr_locale = LocaleFactory(language_code="fr")
        en_home.copy_for_translation(fr_locale)
        _make_translated_page(
            fr_locale,
            en_slug="skip-strings-en",
            en_title="Skip Strings EN",
            translated_title="Skip Strings FR",
        )
        _clear_localize_records()

        out, err = _run_link_translations(skip_string_translations=True)

        # There were no errors.
        assert "Errors: 0" in out
        assert err == ""
        # A TranslationSource and a Translation were created, but no StringTranslations.
        assert TranslationSource.objects.count() >= 1
        assert Translation.objects.filter(enabled=True).count() >= 1
        assert StringTranslation.objects.count() == 0
        assert "StringTranslations: 0" in out

    def test_page_ids_filters_to_matching_group(self):
        """--page_ids limits processing to groups that contain a specified page ID."""
        en_home = Page.objects.get(slug="home")
        fr_locale = LocaleFactory(language_code="fr")
        en_home.copy_for_translation(fr_locale)

        en_page1, _ = _make_translated_page(fr_locale, en_slug="group1-en", en_title="Group 1 EN")
        en_page2, _ = _make_translated_page(fr_locale, en_slug="group2-en", en_title="Group 2 EN")
        _clear_localize_records()

        out, err = _run_link_translations(page_ids=str(en_page1.pk))

        # There were no errors.
        assert "Errors: 0" in out
        assert err == ""
        # The en_page1 was translated into the fr locale.
        assert TranslationSource.objects.count() == 1
        en_page1_source = TranslationSource.objects.filter(object_id=str(en_page1.translation_key)).first()
        assert Translation.objects.count() == 1
        assert Translation.objects.filter(source=en_page1_source, target_locale__language_code="fr")
        assert "matching --page_ids filter" in out

    def test_page_ids_accepts_target_page_id(self):
        """--page_ids works when a translated (target) page ID is passed instead of source ID."""
        en_home = Page.objects.get(slug="home")
        fr_locale = LocaleFactory(language_code="fr")
        en_home.copy_for_translation(fr_locale)

        en_page, fr_page = _make_translated_page(fr_locale, en_slug="target-id-en", en_title="Target ID EN")
        _clear_localize_records()

        # Pass the translated page's pk — the whole group should be linked
        out, err = _run_link_translations(page_ids=str(fr_page.pk))

        # There were no errors.
        assert "Errors: 0" in out
        assert err == ""
        # The en_page was translated into the fr_page.
        assert "TranslationSources: 1" in out
        assert "Translations: 1" in out
        assert TranslationSource.objects.count() == 1
        assert Translation.objects.count() == 1
        source = TranslationSource.objects.filter(object_id=str(en_page.translation_key)).first()
        assert source is not None
        assert Translation.objects.filter(source=source, target_locale=fr_locale).exists()

    def test_page_ids_invalid_input_raises_system_exit(self):
        """--page_ids rejects non-integer values with a SystemExit."""
        with pytest.raises(SystemExit):
            _run_link_translations(page_ids="not-a-number")

    def test_idempotent(self):
        """Running the command twice produces identical record counts."""
        en_home = Page.objects.get(slug="home")
        fr_locale = LocaleFactory(language_code="fr")
        en_home.copy_for_translation(fr_locale)
        _make_translated_page(
            fr_locale,
            en_slug="idempotent-en",
            en_title="Idempotent EN",
            translated_title="Idempotent FR",
        )
        _clear_localize_records()

        _run_link_translations()
        source_count = TranslationSource.objects.count()
        translation_count = Translation.objects.count()
        string_count = StringTranslation.objects.count()

        _run_link_translations()
        assert TranslationSource.objects.count() == source_count
        assert Translation.objects.count() == translation_count
        assert StringTranslation.objects.count() == string_count

    def test_multiple_target_locales(self):
        """Pages translated into multiple locales each get their own Translation record."""
        en_home = Page.objects.get(slug="home")
        fr_locale = LocaleFactory(language_code="fr")
        de_locale = LocaleFactory(language_code="de")
        en_home.copy_for_translation(fr_locale)
        en_home.copy_for_translation(de_locale)

        en_page, _ = _make_translated_page(fr_locale, en_slug="multi-locale-en", en_title="Multi Locale EN")
        en_page.copy_for_translation(de_locale)
        _clear_localize_records()

        out, err = _run_link_translations()

        # There were no errors.
        assert "Errors: 0" in out
        assert err == ""
        # The en_home was translated into fr and de locales, and also, the
        # en_page was translated into the fr and de locales.
        assert "TranslationSources: 2" in out
        assert "Translations: 4" in out
        assert TranslationSource.objects.count() == 2
        en_home_source = TranslationSource.objects.filter(object_id=str(en_home.translation_key)).first()
        en_page_source = TranslationSource.objects.filter(object_id=str(en_page.translation_key)).first()
        assert Translation.objects.count() == 4
        assert Translation.objects.filter(source=en_home_source, target_locale__language_code="fr")
        assert Translation.objects.filter(source=en_home_source, target_locale__language_code="de")
        assert Translation.objects.filter(source=en_page_source, target_locale__language_code="fr")
        assert Translation.objects.filter(source=en_page_source, target_locale__language_code="de")


class TestGenerateFlareIconCssCommand(TestCase):
    """Tests for the generate_flare_icon_css management command."""

    def _run_command(self, icon_dir, output):
        out = StringIO()
        call_command("generate_flare_icon_css", icon_dir=str(icon_dir), output=str(output), stdout=out)
        return out.getvalue()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.icon_dir = self.tmp / "icons"
        self.icon_dir.mkdir()
        self.output_file = self.tmp / "out.css"

    def _make_svg(self, *parts):
        """Create an SVG file at icon_dir / *parts, creating parent dirs as needed."""
        path = self.icon_dir.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("<svg/>")
        return path

    def _run(self):
        # icon_dir is self.tmp / "icons"; static_dir is self.tmp so that
        # icon_dir_static_path resolves to "icons" and static() produces /static/icons/...
        with patch("django.conf.settings.ROOT_PATH", self.tmp), patch("django.conf.settings.STATICFILES_DIRS", [self.tmp]):
            return self._run_command(
                icon_dir=Path("icons"),
                output=Path("out.css"),
            )

    def test_generates_rule_for_each_svg(self):
        self._make_svg("a", "icon-a.svg")
        self._make_svg("b", "icon-b.svg")
        self._make_svg("c", "icon-c.svg")
        self._run()
        css = self.output_file.read_text()
        assert css.count("{") == 3

    def test_class_name_is_stem_without_size_suffix(self):
        self._make_svg("activity", "activity-16.svg")
        self._run()
        css = self.output_file.read_text()
        assert ".fl-icon-activity {" in css
        assert ".fl-icon-activity-16 {" not in css

    def test_icon_url_value(self):
        self._make_svg("activity", "activity-16.svg")
        with patch("django.conf.settings.ROOT_PATH", self.tmp), patch("django.conf.settings.STATICFILES_DIRS", [self.tmp]):
            self._run_command(icon_dir=Path("icons"), output=Path("out.css"))
        css = self.output_file.read_text()
        assert "--icon-src: url(" in css
        assert "activity-16.svg" in css

    def test_collision_keeps_first_skips_second_not_in_colling_paths_constant(self):
        # Two files that produce the same icon value: only the first (alphabetically) is kept.
        # Note: since neither "/arrows/left-16.svg" nor "/user/left-16.svg" are in
        # icon_utils._COLLIDING_PATHS, the second of these is skipped. A separate
        # unit test tests the scenario that one of 2 colliding files is in
        # icon_utils._COLLIDING_PATHS.
        self._make_svg("arrows", "left-16.svg")
        self._make_svg("user", "left-16.svg")
        self._run()
        css = self.output_file.read_text()
        assert ".fl-icon-left {" in css
        assert css.count("{") == 1

    def test_colliding_paths_generate_separate_rules(self):
        # desktop-16 and mobile-24 icons with the same CSS name generate two separate rules
        # when the mobile-24 path is registered in _COLLIDING_PATHS.
        self._make_svg("desktop-16", "add", "add-16.svg")
        self._make_svg("mobile-24", "add", "add-24.svg")

        with patch.object(icon_utils, "_COLLIDING_PATHS", frozenset({"mobile-24/add/add-24"})):
            self._run()

        css = self.output_file.read_text()
        # The first file gets ".fl-icon-add".
        assert ".fl-icon-add {" in css
        # The second file gets the more verbose ".fl-icon-mobile-24-add-add-24".
        assert ".fl-icon-mobile-24-add-add-24 {" in css
        assert css.count("{") == 2

    def test_non_svg_files_excluded(self):
        self._make_svg("a", "icon.svg")
        (self.icon_dir / "a" / "readme.txt").write_text("text")
        (self.icon_dir / "a" / "data.json").write_text("{}")
        self._run()
        css = self.output_file.read_text()
        assert css.count("{") == 1

    def test_hidden_files_excluded(self):
        self._make_svg("a", "visible.svg")
        (self.icon_dir / "a" / ".hidden.svg").write_text("<svg/>")
        self._run()
        css = self.output_file.read_text()
        assert ".fl-icon-visible {" in css
        assert ".fl-icon-.hidden {" not in css
        assert css.count("{") == 1

    def test_mpl_header_present(self):
        self._make_svg("a", "icon.svg")
        self._run()
        css = self.output_file.read_text()
        assert "Mozilla Public" in css
        assert "https://mozilla.org/MPL/2.0/" in css

    def test_run_command_comment_present(self):
        self._make_svg("a", "icon.svg")
        self._run()
        css = self.output_file.read_text()
        assert "generate_flare_icon_css" in css

    def test_output_file_written(self):
        self._make_svg("a", "icon.svg")
        self._run()
        assert self.output_file.exists()

    def test_summary_line_printed(self):
        self._make_svg("a", "icon-a.svg")
        self._make_svg("b", "icon-b.svg")
        out = self._run()
        assert "Generated 2 rules" in out

    def test_collision_warning_printed(self):
        self._make_svg("arrows", "left-16.svg")
        self._make_svg("user", "left-16.svg")
        out = self._run()
        assert "collision" in out.lower()
        assert "ACTION REQUIRED" in out

    def test_no_conflict_warning_when_no_conflicts(self):
        self._make_svg("a", "icon-a.svg")
        self._make_svg("b", "icon-b.svg")
        out = self._run()
        assert "ACTION REQUIRED" not in out

    def test_missing_icon_dir_raises_command_error(self):
        from django.core.management.base import CommandError

        with patch("django.conf.settings.ROOT_PATH", self.tmp):
            with self.assertRaises(CommandError):
                self._run_command(icon_dir=Path("nonexistent"), output=Path("out.css"))


def run_create_pretranslated_phrases():
    out = StringIO()
    call_command("create_pretranslated_phrases", stdout=out)
    return out.getvalue()


@pytest.mark.django_db
class TestCreatePretranslatedPhrases:
    def test_creates_one_record_per_phrase(self):
        run_create_pretranslated_phrases()

        assert PretranslatedPhrase.objects.count() == len(PHRASES)
        for info in PHRASES.values():
            assert PretranslatedPhrase.objects.filter(
                translation_key=info["translation_key"],
                label=info["label"],
            ).exists()

    def test_translation_sources_created_for_every_phrase(self):
        run_create_pretranslated_phrases()

        ct = ContentType.objects.get_for_model(PretranslatedPhrase)
        assert TranslationSource.objects.filter(specific_content_type=ct).count() == len(PHRASES)

    def test_rerunning_is_idempotent(self):
        run_create_pretranslated_phrases()
        run_create_pretranslated_phrases()

        assert PretranslatedPhrase.objects.count() == len(PHRASES)
        ct = ContentType.objects.get_for_model(PretranslatedPhrase)
        assert TranslationSource.objects.filter(specific_content_type=ct).count() == len(PHRASES)

    def test_creates_translated_phrase_for_each_locale_with_ftl_coverage(self):
        """PretranslatedPhrases are created for each Locale."""
        fr_locale = LocaleFactory(language_code="fr")
        de_locale = LocaleFactory(language_code="de")

        # Create some FTL translations for fr, but not for de.
        ftl_translations_by_locale = {
            "fr": {
                "navigation-firefox.ftl": {"navigation-get-firefox": "Obtenir Firefox"},
                "download_button.ftl": {"download-button-download-firefox": "Télécharger Firefox"},
            },
        }

        def fake_get_ftl_translations_at_subpath(locale, ftl_subpath):
            return ftl_translations_by_locale.get(locale, {}).get(ftl_subpath, {})

        with patch(
            "springfield.cms.ftl_parser.get_ftl_translations_at_subpath",
            side_effect=fake_get_ftl_translations_at_subpath,
        ):
            run_create_pretranslated_phrases()

        # PretranslatedPhrases exist for each phrase in en-US and in fr.
        assert PretranslatedPhrase.objects.count() == len(["en-US", "fr"]) * len(PHRASES)
        # en-US row exists for every phrase
        for info in PHRASES.values():
            assert PretranslatedPhrase.objects.filter(
                translation_key=info["translation_key"],
                locale__language_code="en-US",
                label=info["label"],
            ).exists(), f"missing en-US row for {info['label']}"
        # fr row exists for every phrase
        assert PretranslatedPhrase.objects.filter(
            translation_key=PHRASES["get_firefox"]["translation_key"],
            locale=fr_locale,
            label="Obtenir Firefox",
        ).exists()
        assert PretranslatedPhrase.objects.filter(
            translation_key=PHRASES["download_firefox"]["translation_key"],
            locale=fr_locale,
            label="Télécharger Firefox",
        ).exists()
        # de row does NOT exist — no FTL coverage configured for it.
        assert not PretranslatedPhrase.objects.filter(locale=de_locale).exists()


TOKEN_EXPORT = {
    "collections": {
        "tokens": {
            "modes": ["default"],
            "variables": {
                "color/white": ["rgb(255, 255, 255)"],
                "color/black": ["rgb(0, 0, 0)"],
                "spacing/sm": [8],
                "font-weight/bold": [700],
            },
        },
        "theme-color": {
            "modes": ["light", "dark", "enterprise"],
            "variables": {
                "color/text": ["@color/black", "@color/white", "@color/black"],
                "card/bg-color": ["@color/white", "@color/white", "@color/white"],
                "tabs/selected-color": ["@color/text", "@color/text", "@color/text"],
                "card/border-color": ["@color/white", "@color/black", "@color/black"],
                "unread/color": ["@color/white", "@color/black", "@color/white"],
            },
        },
        "theme-responsive": {
            "modes": ["base", "sm-up", "md-up", "lg-up", "enterprise-base", "enterprise-sm-up", "enterprise-md-up", "enterprise-lg-up"],
            "variables": {"font-size/heading-xl": [48, 64, 80, 80, 48, 57.6, 72, 72]},
        },
        "theme-enterprise": {"modes": ["base", "md-up"], "variables": {"radius/square": [32, 72]}},
    },
    "shadows": {"shadow/dialog": [{"inset": False, "x": 0, "y": 4, "blur": 16, "spread": 0, "color": "@color/black"}]},
}
TOKEN_OVERRIDES = {"theme-responsive": {"font-size/heading-xl": {"reason": "Smaller on phones.", "values": {"base": 40, "enterprise-base": 40}}}}
TOKEN_REGION_FILES = {
    "media/css/cms/variables/flare-tokens.css": ["primitives"],
    "media/css/cms/variables/flare-light-theme.css": ["light"],
    "media/css/cms/variables/flare-dark-theme.css": ["dark"],
    "media/css/cms/flare-theme.css": ["shared", "responsive"],
    "media/css/cms/themes/enterprise.css": ["enterprise-root", "enterprise", "enterprise-responsive"],
}
TOKEN_READER_CSS = """.reader {
    color: var(--color__text);
    background: var(--card__bg-color);
    outline-color: var(--tabs__selected-color);
    border-color: var(--card__border-color);
    font-size: var(--font-size__heading-xl);
    border-radius: var(--radius__square);
}
"""


@pytest.fixture
def token_tree(tmp_path, settings):
    """A repo root holding a Figma export, its overrides, the marked CSS files and one component that reads tokens."""
    settings.ROOT_PATH = tmp_path
    variables = tmp_path / "media/css/cms/variables"
    variables.mkdir(parents=True)
    (variables / "figma-tokens.json").write_text(json.dumps(TOKEN_EXPORT))
    (variables / "figma-token-overrides.json").write_text(json.dumps(TOKEN_OVERRIDES))
    for path, regions in TOKEN_REGION_FILES.items():
        markers = "".join(f"/* Generated by generate_flare_token_css: {name} */\n/* End of generated {name} */\n" for name in regions)
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(f".hand-written {{}}\n{markers}")
    (tmp_path / "media/css/cms/components").mkdir()
    (tmp_path / "media/css/cms/components/reader.css").write_text(TOKEN_READER_CSS)
    return tmp_path


def test_generate_flare_token_css_writes_primitives_and_shadows(token_tree):
    call_command("generate_flare_token_css", stdout=StringIO())

    css = (token_tree / "media/css/cms/variables/flare-tokens.css").read_text()
    assert css.startswith(".hand-written {}\n")
    assert "--color__white: rgb(255, 255, 255);" in css
    assert "--spacing__sm: 8px;" in css
    assert "--font-weight__bold: 700;" in css
    assert "--shadow__dialog: 0 4px 16px 0 var(--color__black);" in css


def test_generate_flare_token_css_places_theme_colors_by_mode(token_tree):
    out = StringIO()
    call_command("generate_flare_token_css", stdout=out)

    shared = (token_tree / "media/css/cms/flare-theme.css").read_text()
    light = (token_tree / "media/css/cms/variables/flare-light-theme.css").read_text()
    dark = (token_tree / "media/css/cms/variables/flare-dark-theme.css").read_text()
    assert "--card__bg-color: var(--color__white);" in shared
    assert "--card__bg-color" not in light + dark
    assert "--color__text: var(--color__black);" in light
    assert "--color__text: var(--color__white);" in dark
    assert "--tabs__selected-color: var(--color__text);" in light
    assert "--tabs__selected-color: var(--color__text);" in dark
    assert "--unread__color" not in shared + light + dark
    assert "Skipped 1 theme variables that no CSS reads: --unread__color" in out.getvalue()


def test_generate_flare_token_css_writes_breakpoints_and_enterprise(token_tree):
    call_command("generate_flare_token_css", stdout=StringIO())

    theme = (token_tree / "media/css/cms/flare-theme.css").read_text()
    enterprise = (token_tree / "media/css/cms/themes/enterprise.css").read_text()
    assert "--font-size__heading-xl: 2.5rem;" in theme
    assert "@media (--viewport-sm-up) {\n    :root {\n        --font-size__heading-xl: 4rem;" in theme
    assert "@media (--viewport-md-up) {\n    :root {\n        --font-size__heading-xl: 5rem;" in theme
    assert "--viewport-lg-up" not in theme
    assert "--card__border-color: var(--color__black);" in enterprise
    assert "--radius__square: 32px;" in enterprise
    assert "--font-size__heading-xl: 3.6rem;" in enterprise
    assert "--font-size__heading-xl: 4.5rem;\n        --radius__square: 72px;" in enterprise
    assert "--viewport-lg-up" not in enterprise


def test_generate_flare_token_css_warns_about_reads_nothing_defines(token_tree):
    (token_tree / "media/css/cms/components/stale.css").write_text(".stale { color: var(--color__renamed-in-figma); }\n")
    out = StringIO()
    call_command("generate_flare_token_css", stdout=out)

    assert "CSS reads Figma variables that nothing defines: --color__renamed-in-figma" in out.getvalue()


def test_generate_flare_token_css_requires_every_region(token_tree):
    (token_tree / "media/css/cms/flare-theme.css").write_text("/* Generated by generate_flare_token_css: shared */\n/* End of generated shared */\n")

    with pytest.raises(CommandError, match="responsive"):
        call_command("generate_flare_token_css", stdout=StringIO())


def test_generate_flare_token_css_rejects_an_override_for_an_unknown_variable(token_tree):
    overrides = {"theme-responsive": {"font-size/missing": {"reason": "", "values": {"base": 1}}}}
    (token_tree / "media/css/cms/variables/figma-token-overrides.json").write_text(json.dumps(overrides))

    with pytest.raises(CommandError, match="font-size/missing"):
        call_command("generate_flare_token_css", stdout=StringIO())
