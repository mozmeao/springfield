# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import io
import json

from django.core.management import call_command

import pytest
from wagtail.images.tests.utils import get_test_image_file

from springfield.base.published_export import EXPORT_RULES
from springfield.cms.models.images import SpringfieldImage
from springfield.cms.tests.conftest import minimal_site  # noqa: F401
from springfield.cms.tests.factories import WagtailUserFactory

pytestmark = pytest.mark.django_db


def dump_rows(tmp_path) -> list[dict]:
    output_path = tmp_path / "export.jsonl"
    call_command("dump_published_data", output=str(output_path), stdout=io.StringIO())
    return [json.loads(line) for line in output_path.read_text(encoding="utf-8").splitlines()]


def rows_for(rows, label) -> dict[int, dict]:
    return {row["pk"]: row["fields"] for row in rows if row["model"] == label.lower()}


def test_image_uploader_is_written_as_null_and_users_are_absent(tmp_path, minimal_site):  # noqa: F811
    uploader = WagtailUserFactory()
    image = SpringfieldImage.objects.create(title="Café ñ 日本", file=get_test_image_file(), uploaded_by_user=uploader)
    rows = dump_rows(tmp_path)
    assert rows_for(rows, "cms.SpringfieldImage")[image.pk]["uploaded_by_user"] is None
    assert rows_for(rows, "cms.SpringfieldImage")[image.pk]["title"] == "Café ñ 日本"
    assert rows_for(rows, "auth.User") == {}
    assert rows_for(rows, "wagtailcore.Revision") == {}


def test_failed_export_leaves_no_output_file(tmp_path, monkeypatch):
    def failing_rule(context):
        raise RuntimeError("export failed")

    monkeypatch.setitem(EXPORT_RULES, "auth.Group", failing_rule)
    output_path = tmp_path / "export.jsonl"
    with pytest.raises(RuntimeError):
        call_command("dump_published_data", output=str(output_path), stdout=io.StringIO())
    assert not output_path.exists()
