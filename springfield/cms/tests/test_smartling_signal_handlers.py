# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from unittest import mock

import pytest
from wagtail_localize_smartling.signals import job_sync_failed

from springfield.cms.tests.factories import SimpleRichTextPageFactory, create_unsynced_smartling_job_with_page_files


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("failure", "permanent", "expected_report_count"),
    [
        pytest.param(ValueError("duplicate job name"), True, 1, id="permanent_failure"),
        # Transient failures go unreported because a later sync usually succeeds.
        pytest.param(TimeoutError(), False, 0, id="transient_failure"),
    ],
)
@mock.patch("springfield.cms.wagtail_localize_smartling.signal_handlers.capture_exception")
def test_a_failure_is_reported_only_when_it_is_permanent(mock_capture_exception, failure, permanent, expected_report_count):
    job = create_unsynced_smartling_job_with_page_files([SimpleRichTextPageFactory()])

    job_sync_failed.send(sender=type(job), instance=job, exception=failure, permanent=permanent)

    assert mock_capture_exception.call_args_list == [mock.call(failure)] * expected_report_count


@pytest.mark.django_db
@mock.patch("springfield.cms.wagtail_localize_smartling.signal_handlers.capture_exception")
def test_a_failure_to_report_is_swallowed(mock_capture_exception):
    """Asserts by not raising: an outage at the reporting end is not the sync's problem."""
    mock_capture_exception.side_effect = RuntimeError("sentry is down")
    job = create_unsynced_smartling_job_with_page_files([SimpleRichTextPageFactory()])

    job_sync_failed.send(sender=type(job), instance=job, exception=ValueError(), permanent=True)
