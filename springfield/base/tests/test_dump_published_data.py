# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import io
import json

from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command

import pytest
from wagtail.fields import StreamField
from wagtail.images.tests.utils import get_test_image_file
from wagtail.models import Page, PageViewRestriction

from springfield.base.published_export import EXPORT_RULES
from springfield.cms.models import WhatsNewIndexPage
from springfield.cms.models.images import SpringfieldImage
from springfield.cms.tests.conftest import minimal_site  # noqa: F401
from springfield.cms.tests.factories import (
    SimpleRichTextPageFactory,
    StructuralPageFactory,
    WagtailUserFactory,
    WhatsNewIndexPageFactory,
    WhatsNewPage2026Factory,
)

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


def test_never_published_page_text_is_not_exported(tmp_path, minimal_site):  # noqa: F811
    draft = SimpleRichTextPageFactory(parent=minimal_site.root_page, live=False, first_published_at=None, title="Unreleased-Title-7f3a", slug="draft")
    rows = dump_rows(tmp_path)
    assert minimal_site.root_page.pk in rows_for(rows, "wagtailcore.Page")
    assert draft.pk not in rows_for(rows, "wagtailcore.Page")
    assert "Unreleased-Title-7f3a" not in json.dumps(rows)


def test_stub_parent_keeps_type_with_content_cleared(tmp_path, minimal_site):  # noqa: F811
    index = WhatsNewIndexPageFactory(parent=minimal_site.root_page, live=False, internal_title="Internal-Title-5d0b")
    child = WhatsNewPage2026Factory(parent=index, live=True)
    rows = dump_rows(tmp_path)
    assert rows_for(rows, "wagtailcore.Page")[index.pk]["content_type"] == ContentType.objects.get_for_model(WhatsNewIndexPage).pk
    assert rows_for(rows, "wagtailcore.Page")[index.pk]["numchild"] == 1
    assert index.pk in rows_for(rows, "cms.WhatsNewIndexPage")
    stub_fields = rows_for(rows, "cms.WhatsNewIndexPage")[index.pk]
    assert stub_fields["internal_title"] == ""
    for field in WhatsNewIndexPage._meta.local_fields:
        if isinstance(field, StreamField):
            assert stub_fields[field.name] in ("[]", [])
    assert child.pk in rows_for(rows, "cms.WhatsNewPage2026")


def test_nested_stubs_are_both_kept_with_child_counts(tmp_path, minimal_site):  # noqa: F811
    outer = StructuralPageFactory(parent=minimal_site.root_page, live=False, slug="outer")
    inner = StructuralPageFactory(parent=outer, live=False, slug="inner")
    StructuralPageFactory(parent=outer, live=False, slug="dead-sibling")  # dead sibling, no live descendant
    SimpleRichTextPageFactory(parent=inner, live=True)
    pages = rows_for(dump_rows(tmp_path), "wagtailcore.Page")
    assert pages[outer.pk]["numchild"] == 1
    assert pages[inner.pk]["numchild"] == 1


def test_live_page_draft_title_matches_title(tmp_path, minimal_site):  # noqa: F811
    page = SimpleRichTextPageFactory(parent=minimal_site.root_page, live=True, title="Published", slug="published")
    Page.objects.filter(pk=page.pk).update(draft_title="Draft-Only-Title", has_unpublished_changes=True)
    fields = rows_for(dump_rows(tmp_path), "wagtailcore.Page")[page.pk]
    assert fields["draft_title"] == fields["title"]
    assert fields["has_unpublished_changes"] is False


def test_alias_of_unexported_page_is_nulled(tmp_path, minimal_site):  # noqa: F811
    source = SimpleRichTextPageFactory(parent=minimal_site.root_page, live=False, slug="alias-source")
    alias = SimpleRichTextPageFactory(parent=minimal_site.root_page, live=True, alias_of=source, slug="alias")
    assert rows_for(dump_rows(tmp_path), "wagtailcore.Page")[alias.pk]["alias_of"] is None


def test_stub_seo_fields_are_cleared(tmp_path, minimal_site):  # noqa: F811
    stub = StructuralPageFactory(
        parent=minimal_site.root_page, live=False, slug="stub", seo_title="Secret-SEO-91c2", search_description="Secret-Desc-91c2"
    )
    SimpleRichTextPageFactory(parent=stub, live=True)
    rows = dump_rows(tmp_path)
    assert rows_for(rows, "wagtailcore.Page")[stub.pk]["seo_title"] == ""
    assert "Secret-SEO-91c2" not in json.dumps(rows) and "Secret-Desc-91c2" not in json.dumps(rows)


def test_restricted_live_page_and_its_child_are_not_exported(tmp_path, minimal_site):  # noqa: F811
    private = SimpleRichTextPageFactory(parent=minimal_site.root_page, live=True, title="Private-Title-4b1e", slug="private")
    child = SimpleRichTextPageFactory(parent=private, live=True)
    PageViewRestriction.objects.create(page=private, restriction_type=PageViewRestriction.PASSWORD, password="x")
    rows = dump_rows(tmp_path)
    assert minimal_site.root_page.pk in rows_for(rows, "wagtailcore.Page")
    assert {private.pk, child.pk}.isdisjoint(rows_for(rows, "wagtailcore.Page"))
    assert "Private-Title-4b1e" not in json.dumps(rows)


def test_restricted_non_live_parent_is_not_a_stub(tmp_path, minimal_site):  # noqa: F811
    parent = StructuralPageFactory(parent=minimal_site.root_page, live=False, slug="restricted-parent")
    child = SimpleRichTextPageFactory(parent=parent, live=True)
    PageViewRestriction.objects.create(page=parent, restriction_type=PageViewRestriction.LOGIN)
    pages = rows_for(dump_rows(tmp_path), "wagtailcore.Page")
    assert minimal_site.root_page.pk in pages
    assert {parent.pk, child.pk}.isdisjoint(pages)
