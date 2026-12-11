# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import inspect
import json
import sys

from sentry_sdk.utils import event_from_exception

from springfield.cms.models import ContactPage
from springfield.settings import (
    SENSITIVE_FIELDS_NEVER_MASKED,
    SENSITIVE_FIELDS_TO_MASK_ENTIRELY,
    SENTRY_FRAME_VARS_DROPPED_FOR,
    before_send,
)


def test_pre_sentry_sanitisation__before_send_setup():
    # It's tricky getting hold of the live/configured sentry_sdk Client in tests
    # but we can at least confirm the source is set up how we expect

    # Sense check that we're passing in the params
    _func_source = inspect.getsource(before_send)
    assert "with_default_keys=True,\n" in _func_source
    assert "sensitive_keys=SENSITIVE_FIELDS_TO_MASK_ENTIRELY,\n" in _func_source
    # And not passing in these without adjusting the rest of the tests
    assert "partial_keys=SENSITIVE_FIELDS_TO_MASK_PARTIALLY,\n" not in _func_source
    assert "mask_position=POSITION.LEFT,\n" not in _func_source
    assert "off_set=" not in _func_source

    assert SENSITIVE_FIELDS_TO_MASK_ENTIRELY == [
        "x-mozilla-ops-canary",
        "ref_key",
        "invitation",
        "git_config_value",
        "authentication",
        "fluent_repo_auth",
        # Basket's list
        "amo_id",
        "company",
        "custom_id",
        "email",
        "first_name",
        "firstname",
        "fxa_id",
        "ip_address",
        "job_title",
        "last_name",
        "lastname",
        "lead_fields",
        "mobile_number",
        "payee_id",
        "payload",
        "phone",
        "primary_email",
        "remote_addr",
        "remoteaddresschain",
        "task_fields",
        "token",
        "uid",
        "user",
        "x-forwarded-for",
    ]


def test_sensitive_fields_never_masked():
    assert SENSITIVE_FIELDS_NEVER_MASKED == {
        "user-agent",
        "user_agent",
        "http_user_agent",
    }


def test_sensitive_fields_to_mask_entirely_are_lowercase():
    # DesensitizationProcessor lowercases the event key before its substring
    # match but leaves the configured entries as-is, so an entry containing
    # an uppercase letter can never match anything.
    mixed_case_entries = [entry for entry in SENSITIVE_FIELDS_TO_MASK_ENTIRELY if entry != entry.lower()]
    assert mixed_case_entries == []


example_unsanitised_data = {
    # Default blocklist
    "password": "this is in sentry_processor's default set of keys to scrub",
    "secret": "this is in sentry_processor's default set of keys to scrub",
    "passwd": "this is in sentry_processor's default set of keys to scrub",
    "api_key": "this is in sentry_processor's default set of keys to scrub",
    "apikey": "this is in sentry_processor's default set of keys to scrub",
    "dsn": "this is in sentry_processor's default set of keys to scrub",
    "token": "this is in sentry_processor's default set of keys to scrub AND out blocklist of keys",
    # Custom blocklist
    "email": "These items are on our blocklist and should be removed entirely",
    # Mixed-case header key as Sentry's Django integration records it. The
    # processor lowercases it before matching against our (lowercase) entry.
    "X-Mozilla-Ops-Canary": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
    # Frame local in SyntheticServerErrorMiddleware holding the header value.
    # Masked via the default "token" substring entry, so the canary value
    # cannot leak if an exception is captured while it is in scope.
    "provided_token": "b'0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef'",
    "ref_key": "a referral ID, on our blocklist and removed entirely",
    "invitation": "an invite code, on our blocklist and removed entirely",
    # Basket's list, with key spellings as they reach the event: Django
    # integration header and env keys keep their original case.
    "amo_id": "a Basket PII field, on our blocklist and removed entirely",
    "company": "a Basket PII field, on our blocklist and removed entirely",
    "custom_id": "a Basket PII field, on our blocklist and removed entirely",
    "first_name": "a Basket PII field, on our blocklist and removed entirely",
    "firstname": "a Basket PII field, on our blocklist and removed entirely",
    "fxa_id": "a Basket PII field, on our blocklist and removed entirely",
    "ip_address": "a Basket PII field, on our blocklist and removed entirely",
    "job_title": "a Basket PII field, on our blocklist and removed entirely",
    "last_name": "a Basket PII field, on our blocklist and removed entirely",
    "lastname": "a Basket PII field, on our blocklist and removed entirely",
    "lead_fields": "a Basket PII field, on our blocklist and removed entirely",
    "mobile_number": "a Basket PII field, on our blocklist and removed entirely",
    "payee_id": "a Basket PII field, on our blocklist and removed entirely",
    "payload": "a Basket PII field, on our blocklist and removed entirely",
    "phone": "a Basket PII field, on our blocklist and removed entirely",
    "primary_email": "a Basket PII field, on our blocklist and removed entirely",
    "REMOTE_ADDR": "a Basket PII field, on our blocklist and removed entirely",
    "remoteaddresschain": "a Basket PII field, on our blocklist and removed entirely",
    "task_fields": "a Basket PII field, on our blocklist and removed entirely",
    "uid": "a Basket PII field, on our blocklist and removed entirely",
    "user": "a Basket PII field, on our blocklist and removed entirely",
    "X-Forwarded-For": "a Basket PII field, on our blocklist and removed entirely",
}

expected_sanitised_data = {
    "password": "********",
    "secret": "********",
    "passwd": "********",
    "api_key": "********",
    "apikey": "********",
    "dsn": "********",
    "token": "********",
    # Custom blocklist
    "email": "********",
    "X-Mozilla-Ops-Canary": "********",
    "provided_token": "********",
    "ref_key": "********",
    "invitation": "********",
    "amo_id": "********",
    "company": "********",
    "custom_id": "********",
    "first_name": "********",
    "firstname": "********",
    "fxa_id": "********",
    "ip_address": "********",
    "job_title": "********",
    "last_name": "********",
    "lastname": "********",
    "lead_fields": "********",
    "mobile_number": "********",
    "payee_id": "********",
    "payload": "********",
    "phone": "********",
    "primary_email": "********",
    "REMOTE_ADDR": "********",
    "remoteaddresschain": "********",
    "task_fields": "********",
    "uid": "********",
    "user": "********",
    "X-Forwarded-For": "********",
}


def _prep_test_data(shared_datadir, data_to_splice):
    retval = []

    raw_json = (shared_datadir / "example_sentry_payload.json").read_text()

    for payload in data_to_splice:
        fake_event = json.loads(raw_json)["payload"]

        # Splice in some fake data we expect to be sanitised
        fake_event["exception"]["values"][0]["stacktrace"]["frames"][1]["vars"].update(
            payload,
        )

        # This gets filtered by filter_http
        _request = {}
        _request["data"] = payload
        _request["cookies"] = payload
        _request["env"] = payload
        _request["headers"] = payload
        _request["query_string"] = "?" + "&".join(
            [f"{key}={val}" for key, val in payload.items()],
        )
        fake_event["request"] = _request

        # This gets filtered by filter_extra - where we add a nested version, too
        fake_event["extra"].update(payload)
        fake_event["extra"]["nested"] = payload

        retval.append(fake_event)

    return retval


def test_pre_sentry_sanitisation(shared_datadir):
    # Be sure that sentry_processor is dropping/masking what we expect it to.
    # Note that this test is worked backwards from the sentry_processor code,
    # not based on actual Sentry data payloads (which we should also do.)

    # (datadir is a pytest fixture from pytest-datadir)

    noop_because_hint_is_not_used = None

    input_event, expected_sanitised_event = _prep_test_data(
        shared_datadir=shared_datadir,
        data_to_splice=[example_unsanitised_data, expected_sanitised_data],
    )

    # quick pre-flight check
    stringified = json.dumps(input_event)

    assert "blocklist" in stringified

    output = before_send(
        event=input_event,
        hint=noop_because_hint_is_not_used,
    )
    # The request body is masked whole rather than key by key; see
    # test_pre_sentry_sanitisation_masks_request_body_whole.
    expected_sanitised_event["request"]["data"] = "********"
    assert output == expected_sanitised_event

    # quick belt-and-braces check, too
    stringified = json.dumps(output)

    assert "blocklist" not in stringified


def test_pre_sentry_sanitisation_git_config_value(shared_datadir):
    # GIT_CONFIG_VALUE_0 is a subprocess-env/stack-frame local, never an
    # HTTP request field, so it's only realistic to exercise via the
    # exception stacktrace path - unlike
    # test_pre_sentry_sanitisation's shared fixtures, which also push every
    # blocklist key through filter_http's synthetic query_string, where
    # sentry_processor's naive key=value splitter mishandles the "="
    # padding in this value's base64 encoding regardless of masking config.
    noop_because_hint_is_not_used = None
    raw_json = (shared_datadir / "example_sentry_payload.json").read_text()
    fake_event = json.loads(raw_json)["payload"]
    fake_event["exception"]["values"][0]["stacktrace"]["frames"][1]["vars"]["GIT_CONFIG_VALUE_0"] = "AUTHORIZATION: Basic ZHVkZTphYmlkZXM="

    output = before_send(event=fake_event, hint=noop_because_hint_is_not_used)

    sanitised_vars = output["exception"]["values"][0]["stacktrace"]["frames"][1]["vars"]
    assert sanitised_vars["GIT_CONFIG_VALUE_0"] == "********"


def test_pre_sentry_sanitisation_authentication_in_nested_params_dict(shared_datadir):
    # Mirrors lib.l10n_utils.management.commands.l10n_update.update_fluent_files,
    # where a per-iteration frame local ("params") is a dict that can carry a
    # raw, unencoded credential nested one level deep - not a top-level frame
    # var - so this exercises the recursive dict-walking path specifically.
    noop_because_hint_is_not_used = None
    raw_json = (shared_datadir / "example_sentry_payload.json").read_text()
    fake_event = json.loads(raw_json)["payload"]
    fake_event["exception"]["values"][0]["stacktrace"]["frames"][1]["vars"]["params"] = {
        "path": "/app/data/www-firefox-l10n",
        "remote_url": "https://github.com/mozmeao/www-firefox-l10n",
        "branch_name": "main",
        "authentication": "ghp_realisticrawtoken1234567890",
    }

    output = before_send(event=fake_event, hint=noop_because_hint_is_not_used)

    sanitised_params = output["exception"]["values"][0]["stacktrace"]["frames"][1]["vars"]["params"]
    assert sanitised_params["authentication"] == "********"
    # sibling keys in the same nested dict are untouched
    assert sanitised_params["path"] == "/app/data/www-firefox-l10n"


def test_pre_sentry_sanitisation_fluent_repo_auth_in_nested_git_options(shared_datadir):
    # Mirrors springfield.utils.git.GitRepo.git(), where a frame local
    # ("git_options") holds {"env": {**os.environ, **environment_overrides}} -
    # i.e. FLUENT_REPO_AUTH (read from the real container env at config-load
    # time) sitting two levels deep, alongside GIT_CONFIG_VALUE_0.
    noop_because_hint_is_not_used = None
    raw_json = (shared_datadir / "example_sentry_payload.json").read_text()
    fake_event = json.loads(raw_json)["payload"]
    fake_event["exception"]["values"][0]["stacktrace"]["frames"][1]["vars"]["git_options"] = {
        "stderr": -2,
        "env": {
            "PATH": "/usr/bin",
            "FLUENT_REPO_AUTH": "ghp_realisticrawtoken1234567890",
            "GIT_CONFIG_VALUE_0": "AUTHORIZATION: Basic ZHVkZTphYmlkZXM=",
        },
    }

    output = before_send(event=fake_event, hint=noop_because_hint_is_not_used)

    sanitised_env = output["exception"]["values"][0]["stacktrace"]["frames"][1]["vars"]["git_options"]["env"]
    assert sanitised_env["FLUENT_REPO_AUTH"] == "********"
    assert sanitised_env["GIT_CONFIG_VALUE_0"] == "********"
    # a non-sensitive sibling key two levels deep is untouched
    assert sanitised_env["PATH"] == "/usr/bin"


def test_pre_sentry_sanitisation_masks_keys_containing_a_blocklist_entry(shared_datadir):
    # Matching is a substring test on the lowercased key, so the short Basket
    # entries ("user", "uid") also mask any key that contains them, apart
    # from the exact keys in SENSITIVE_FIELDS_NEVER_MASKED.
    noop_because_hint_is_not_used = None
    raw_json = (shared_datadir / "example_sentry_payload.json").read_text()
    fake_event = json.loads(raw_json)["payload"]
    user_agent = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:150.0) Gecko/20100101 Firefox/150.0"
    fake_event["request"] = {
        "headers": {
            "User-Agent": user_agent,
            "Accept-Language": "en-US",
        },
    }
    frame_vars = fake_event["exception"]["values"][0]["stacktrace"]["frames"][1]["vars"]
    frame_vars.update(
        {
            "user_agent": user_agent,
            "username": "a-cms-editor",
            "page_uuid": "6f1c1b0e-8a7e-4a43-9d1a-2b5e8f0c9a11",
            "country_code": "DE",
            "locale": "de",
        }
    )

    output = before_send(event=fake_event, hint=noop_because_hint_is_not_used)

    sanitised_headers = output["request"]["headers"]
    assert sanitised_headers["User-Agent"] == user_agent
    assert sanitised_headers["Accept-Language"] == "en-US"
    sanitised_vars = output["exception"]["values"][0]["stacktrace"]["frames"][1]["vars"]
    assert sanitised_vars["user_agent"] == user_agent
    assert sanitised_vars["username"] == "********"
    assert sanitised_vars["page_uuid"] == "********"
    assert sanitised_vars["country_code"] == "DE"
    assert sanitised_vars["locale"] == "de"


def test_pre_sentry_sanitisation_masks_request_body_whole(shared_datadir):
    # A ContactPage POST carries fields whose names editors choose, so keys
    # that match no blocklist entry must still be masked.
    noop_because_hint_is_not_used = None
    raw_json = (shared_datadir / "example_sentry_payload.json").read_text()
    fake_event = json.loads(raw_json)["payload"]
    fake_event["request"] = {
        "data": {"your_name": "Jane Doe", "message": "Please call me back"},
        "headers": {"Accept-Language": "en-US"},
    }

    output = before_send(event=fake_event, hint=noop_because_hint_is_not_used)

    assert output["request"]["data"] == "********"
    assert output["request"]["headers"] == {"Accept-Language": "en-US"}


def test_sentry_frame_vars_dropped_for_names_contact_page():
    # The prefix is matched against live frames' qualified names, so it must
    # still name the real class, or ContactPage frames would go unmatched.
    assert SENTRY_FRAME_VARS_DROPPED_FOR == {(ContactPage.__module__, f"{ContactPage.__qualname__}.")}


def raise_from_contact_page_code():
    # A request without a writable contact_form_count makes this staticmethod
    # raise from inside a ContactPage frame.
    ContactPage.next_form_number(request=None)


def test_pre_sentry_sanitisation_drops_all_frame_vars_when_raised_through_contact_page_code():
    submitted_email = "jane@acme.com"
    try:
        raise_from_contact_page_code()
    except AttributeError:
        event, hint = event_from_exception(sys.exc_info())
    frames = event["exception"]["values"][0]["stacktrace"]["frames"]
    assert [frame["function"] for frame in frames] == [
        "test_pre_sentry_sanitisation_drops_all_frame_vars_when_raised_through_contact_page_code",
        "raise_from_contact_page_code",
        "next_form_number",
    ]
    assert submitted_email in json.dumps(frames[0]["vars"])

    output = before_send(event=event, hint=hint)

    sanitised_frames = output["exception"]["values"][0]["stacktrace"]["frames"]
    assert len(sanitised_frames) == len(frames)
    assert not any("vars" in frame for frame in sanitised_frames)


def test_pre_sentry_sanitisation_drops_all_frame_vars_when_contact_page_code_raised_a_chained_exception():
    # Sentry sends every exception in the chain, so one raised in ContactPage
    # code taints the whole event even when it isn't the one reported.
    try:
        try:
            raise_from_contact_page_code()
        except AttributeError as contact_page_error:
            raise RuntimeError("raised while handling a ContactPage error") from contact_page_error
    except RuntimeError:
        event, hint = event_from_exception(sys.exc_info())
    exception_values = event["exception"]["values"]
    assert len(exception_values) == 2
    assert all("vars" in frame for value in exception_values for frame in value["stacktrace"]["frames"])

    output = before_send(event=event, hint=hint)

    assert not any("vars" in frame for value in output["exception"]["values"] for frame in value["stacktrace"]["frames"])


def test_pre_sentry_sanitisation_keeps_frame_vars_when_contact_page_code_is_not_on_the_stack():
    request_path = "/en-US/some-page/"
    try:
        raise ValueError(request_path)
    except ValueError:
        event, hint = event_from_exception(sys.exc_info())

    output = before_send(event=event, hint=hint)

    sanitised_frames = output["exception"]["values"][0]["stacktrace"]["frames"]
    assert sanitised_frames[0]["vars"]["request_path"] == f"'{request_path}'"
