# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
from io import StringIO
from pathlib import Path
from unittest.mock import DEFAULT, patch

from django.core import mail
from django.core.management import call_command
from django.test import TestCase as DjangoTestCase, override_settings

import pytest
from wagtail.models import Page

from springfield.base.fixtures.registry import PAGE_FIXTURES
from springfield.base.management.commands import update_product_details_files
from springfield.base.tests import TestCase
from springfield.cms.models import FreeFormPage2026


class CheckEmailDeliverabilityTestCase(DjangoTestCase):
    @override_settings(EMAIL_HOST_USER="", EMAIL_HOST_PASSWORD="")
    @patch("sys.stdout")
    def test_no_email_config_at_all(self, mock_stdout):
        with self.assertRaises(SystemExit) as cm:
            call_command("check_email_deliverability")
        self.assertEqual(cm.exception.code, 0)

        mock_stdout.write.assert_called_once_with("Email not configured for sending. Exiting\n")

    @override_settings(EMAIL_HOST_USER="user", EMAIL_HOST_PASSWORD="pass")
    @patch("sys.stdout")
    def test_no_email_address_at_all(self, mock_stdout):
        with self.assertRaises(SystemExit) as cm:
            call_command("check_email_deliverability")
        self.assertEqual(cm.exception.code, 1)

        mock_stdout.write.assert_called_once_with("Unable to send test email: no destination address available\n")

    @override_settings(EMAIL_HOST_USER="user", EMAIL_HOST_PASSWORD="pass")
    @patch.dict(
        "os.environ",
        {"EMAIL_DELIVERABILITY_TEST_ADDRESS": "envtest@example.com"},
    )
    @patch("sys.stdout")
    def test_send_test_email_with_env_var_email(self, mock_stdout):
        email_address = "envtest@example.com"
        call_command("check_email_deliverability", email=email_address)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "Test email to confirm email deliverability")
        self.assertEqual(mail.outbox[0].to, [email_address])
        mock_stdout.write.assert_called_once_with(f"Test email sent successfully to {email_address}\n")

    @override_settings(EMAIL_HOST_USER="user", EMAIL_HOST_PASSWORD="pass")
    @patch("sys.stdout")
    def test_send_test_email_with_cli_email_argument(self, mock_stdout):
        email_address = "test@example.com"
        call_command("check_email_deliverability", email=email_address)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "Test email to confirm email deliverability")
        self.assertEqual(mail.outbox[0].to, [email_address])
        mock_stdout.write.assert_called_once_with(f"Test email sent successfully to {email_address}\n")


PD_REPO_TEST_PATH = Path(__file__).parent.joinpath("test_pd_repo")


@override_settings(PROD_DETAILS_STORAGE="PDDatabaseStorage", PROD_DETAILS_TEST_DIR=str(PD_REPO_TEST_PATH.joinpath("product-details")))
class TestUpdateProductDetailsFiles(TestCase):
    def setUp(self):
        self.command = update_product_details_files.Command()
        self.command.repo.path = PD_REPO_TEST_PATH
        self.command.repo.path_str = str(PD_REPO_TEST_PATH)

    def test_handle_diff_loads_all(self):
        with patch.multiple(self.command, update_file_data=DEFAULT, validate_data=DEFAULT, file_storage=DEFAULT, load_changes=DEFAULT, repo=DEFAULT):
            options = dict(quiet=False, database="default", force=False)
            self.command.update_file_data.return_value = True
            self.command.handle(**options)
            assert self.command.file_storage.all_json_files.called
            self.command.load_changes.assert_called_with(options, self.command.file_storage.all_json_files())
            assert self.command.repo.set_db_latest.called

    def test_handle_error_no_set_latest(self):
        with patch.multiple(self.command, update_file_data=DEFAULT, validate_data=DEFAULT, file_storage=DEFAULT, load_changes=DEFAULT, repo=DEFAULT):
            options = dict(quiet=False, database="default", force=False)
            self.command.update_file_data.return_value = True
            self.command.load_changes.side_effect = Exception("broke yo")
            with self.assertRaises(Exception):
                self.command.handle(**options)
            assert self.command.file_storage.all_json_files.called
            self.command.load_changes.assert_called_with(options, self.command.file_storage.all_json_files())
            assert not self.command.repo.set_db_latest.called

    def _storage_with(self, versions, builds):
        data = {"firefox_versions.json": versions, "firefox_primary_builds.json": builds}
        return patch.object(self.command, "file_storage", **{"data.side_effect": data.__getitem__})

    def test_rejects_esr_115_without_builds_for_its_version(self):
        # The version feed can move to a new ESR 115 before the build index does.
        builds = {f"locale-{locale_index}": {"115.45.0esr": {}} for locale_index in range(30)}
        with self._storage_with({"FIREFOX_ESR115": "115.46.0esr"}, builds):
            with self.assertRaises(ValueError):
                self.command.count_builds("FIREFOX_ESR115")

    def test_accepts_esr_115_with_builds_for_its_version(self):
        builds = {f"locale-{locale_index}": {"115.46.0esr": {}} for locale_index in range(30)}
        with self._storage_with({"FIREFOX_ESR115": "115.46.0esr"}, builds):
            self.command.count_builds("FIREFOX_ESR115")

    def test_skips_a_retired_esr_115(self):
        with self._storage_with({}, {}):
            self.command.count_builds("FIREFOX_ESR115")

    def test_validates_esr_115(self):
        assert "FIREFOX_ESR115" in update_product_details_files.FIREFOX_VERSION_KEYS

    def test_handle_no_diff_does_nothing(self):
        with patch.multiple(self.command, update_file_data=DEFAULT, validate_data=DEFAULT, file_storage=DEFAULT, load_changes=DEFAULT, repo=DEFAULT):
            options = dict(quiet=False, database="default", force=False)
            self.command.update_file_data.return_value = False
            self.command.handle(**options)
            assert not self.command.file_storage.all_json_files.called
            assert not self.command.repo.set_db_latest.called


# Loading every page fixture takes about a minute on CI. Each fixture also has its own test in
# springfield/cms/tests/test_fixture_page_translation.py, which still runs on every PR, so this one
# only adds the command's own setup and the fixtures running together.
@pytest.mark.slow
@pytest.mark.django_db
def test_load_page_fixtures_loads_registry_pages():
    """The load_page_fixtures command seeds every page fixture in the registry."""
    call_command("load_page_fixtures", stdout=StringIO())

    # The command actually ran the fixtures (representative page exists).
    assert FreeFormPage2026.objects.filter(slug="test-buttons").exists()

    # Every registry fixture is get-or-create, so re-running them all after the
    # command must create no new pages — proving the command loaded them all.
    page_count = Page.objects.count()
    for fixture in PAGE_FIXTURES:
        fixture()
    assert Page.objects.count() == page_count
