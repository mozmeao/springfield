# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import io
import json

from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command
from django.core.management.base import CommandError

import pytest
from taggit.models import TaggedItem
from wagtail.contrib.redirects.models import Redirect
from wagtail.fields import StreamField
from wagtail.images.tests.utils import get_test_image_file
from wagtail.models import Locale, Page, PageViewRestriction, Site

from springfield.base.published_export import EXPORT_RULES, ExportContext, is_exported
from springfield.blog.models.pages import BlogArticleAuthor, BlogArticlePage, BlogIndexPage, BlogTopicPage, HeroStyle
from springfield.blog.models.snippets import BlogAuthor, BlogTopic
from springfield.cms.models import BannerSnippet, NavigationSnippet, SmartWindowPage, WhatsNewIndexPage
from springfield.cms.models.images import SpringfieldImage
from springfield.cms.tests.conftest import minimal_site  # noqa: F401
from springfield.cms.tests.factories import (
    FreeFormPage2026Factory,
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


def image_embed(image) -> str:
    return f'<p><embed alt="" embedtype="image" format="fullwidth" id="{image.pk}"/></p>'


def test_image_uploader_is_written_as_null_and_users_are_absent(tmp_path, minimal_site):  # noqa: F811
    uploader = WagtailUserFactory()
    image = SpringfieldImage.objects.create(title="Café ñ 日本", file=get_test_image_file(), uploaded_by_user=uploader)
    SimpleRichTextPageFactory(parent=minimal_site.root_page, live=True, content=image_embed(image), slug="uses-image")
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
    SimpleRichTextPageFactory(parent=stub, live=True, slug="under-stub")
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


def test_never_published_snippet_is_not_exported(tmp_path):
    draft = BannerSnippet.objects.create(heading="Draft", content="Draft", locale=Locale.get_default(), live=False)
    live = BannerSnippet.objects.create(heading="Live", content="Live", locale=Locale.get_default(), live=True)
    banners = rows_for(dump_rows(tmp_path), "cms.BannerSnippet")
    assert live.pk in banners
    assert draft.pk not in banners


def test_users_and_revisions_of_live_page_and_snippet_are_written_as_null(tmp_path, minimal_site):  # noqa: F811
    editor = WagtailUserFactory()
    page = minimal_site.root_page
    page_revision = page.save_revision(user=editor)
    Page.objects.filter(pk=page.pk).update(owner=editor, locked_by=editor, latest_revision=page_revision, live_revision=page_revision)
    snippet = BannerSnippet.objects.create(heading="Live", content="Live", locale=Locale.get_default(), live=True)
    snippet.save_revision(user=editor)
    assert snippet.latest_revision_id is not None
    rows = dump_rows(tmp_path)
    page_fields = rows_for(rows, "wagtailcore.Page")[page.pk]
    assert [page_fields[name] for name in ("owner", "locked_by", "latest_revision", "live_revision")] == [None] * 4
    assert rows_for(rows, "cms.BannerSnippet")[snippet.pk]["latest_revision"] is None


def test_required_topic_of_live_topic_page_is_exported(tmp_path, minimal_site):  # noqa: F811
    topic = BlogTopic.objects.create(name="Draft topic", slug="draft-topic", locale=Locale.get_default(), live=False)
    blog_index = minimal_site.root_page.add_child(instance=BlogIndexPage(title="Blog", slug="blog", live=True))
    blog_index.add_child(instance=BlogTopicPage(title="Topic", slug="topic", topic=topic, live=True))
    assert topic.pk in rows_for(dump_rows(tmp_path), "blog.BlogTopic")


def test_stub_required_fk_to_draft_snippet_keeps_snippet(tmp_path, minimal_site):  # noqa: F811
    topic = BlogTopic.objects.create(name="Draft topic", slug="draft-topic", locale=Locale.get_default(), live=False)
    blog_index = minimal_site.root_page.add_child(instance=BlogIndexPage(title="Blog", slug="blog", live=True))
    topic_page = blog_index.add_child(instance=BlogTopicPage(title="Topic", slug="topic", topic=topic, live=False))
    SimpleRichTextPageFactory(parent=topic_page, live=True, slug="under-stub")
    rows = dump_rows(tmp_path)
    assert topic_page.pk in rows_for(rows, "blog.BlogTopicPage")
    assert topic.pk in rows_for(rows, "blog.BlogTopic")


def test_custom_navigation_pointing_at_draft_snippet_is_nulled(tmp_path, minimal_site):  # noqa: F811
    navigation = NavigationSnippet.objects.create(name="Draft navigation", locale=Locale.get_default(), live=False)
    page = SimpleRichTextPageFactory(parent=minimal_site.root_page, live=True, custom_navigation=navigation, slug="custom-navigation")
    assert rows_for(dump_rows(tmp_path), "cms.SimpleRichTextPage")[page.pk]["custom_navigation"] is None


def test_redirects_to_unexported_pages_are_dropped_link_redirects_kept(tmp_path, minimal_site):  # noqa: F811
    draft = SimpleRichTextPageFactory(parent=minimal_site.root_page, live=False, slug="draft")
    to_draft = Redirect.objects.create(old_path="/to-draft", redirect_page=draft)
    to_link = Redirect.objects.create(old_path="/to-link", redirect_link="https://example.com")
    redirects = rows_for(dump_rows(tmp_path), "wagtailredirects.Redirect")
    assert to_link.pk in redirects
    assert to_draft.pk not in redirects


def test_author_link_of_draft_article_is_dropped(tmp_path, minimal_site):  # noqa: F811
    author = BlogAuthor.objects.create(name="Author", slug="author", locale=Locale.get_default(), live=True)
    topic = BlogTopic.objects.create(name="Topic", slug="topic", locale=Locale.get_default(), live=True)
    blog_index = minimal_site.root_page.add_child(instance=BlogIndexPage(title="Blog", slug="blog", live=True))
    live_article = blog_index.add_child(
        instance=BlogArticlePage(title="Live", slug="live-article", hero_style=HeroStyle.TEXT_ONLY, topic=topic, live=True)
    )
    draft_article = blog_index.add_child(
        instance=BlogArticlePage(title="Draft", slug="draft-article", hero_style=HeroStyle.TEXT_ONLY, topic=topic, live=False)
    )
    live_link = BlogArticleAuthor.objects.create(page=live_article, author=author)
    draft_link = BlogArticleAuthor.objects.create(page=draft_article, author=author)
    author_links = rows_for(dump_rows(tmp_path), "blog.BlogArticleAuthor")
    assert live_link.pk in author_links
    assert draft_link.pk not in author_links


def test_site_with_unexported_root_page_fails_the_export(tmp_path, minimal_site):  # noqa: F811
    draft = SimpleRichTextPageFactory(parent=minimal_site.root_page, live=False, slug="draft-root")
    Site.objects.create(hostname="other.example.com", port=80, root_page=draft)
    with pytest.raises(CommandError):
        dump_rows(tmp_path)


def test_image_used_only_by_draft_page_is_not_exported(tmp_path, minimal_site):  # noqa: F811
    image = SpringfieldImage.objects.create(title="Launch-Art-8e0d", file=get_test_image_file())
    SimpleRichTextPageFactory(parent=minimal_site.root_page, live=False, content=image_embed(image), slug="draft")
    rows = dump_rows(tmp_path)
    assert image.pk not in rows_for(rows, "cms.SpringfieldImage")
    assert "Launch-Art-8e0d" not in json.dumps(rows)


def test_images_used_by_live_page_are_exported(tmp_path, minimal_site):  # noqa: F811
    fk_image, block_image, rich_text_image = (SpringfieldImage.objects.create(title=title, file=get_test_image_file()) for title in "ABC")
    blog_index = minimal_site.root_page.add_child(instance=BlogIndexPage(title="Blog", slug="blog", live=True))
    video_block = ("video", {"video_url": "https://www.youtube.com/watch?v=abc", "alt": "Video", "poster": block_image})
    content = [("media", [video_block]), ("text", image_embed(rich_text_image))]
    topic = BlogTopic.objects.create(name="Topic", slug="topic", locale=Locale.get_default(), live=True)
    article = BlogArticlePage(
        title="Live", slug="live", hero_style=HeroStyle.TEXT_ONLY, topic=topic, image=fk_image, image_alt="Hero", content=content, live=True
    )
    blog_index.add_child(instance=article)
    images = rows_for(dump_rows(tmp_path), "cms.SpringfieldImage")
    assert {fk_image.pk, block_image.pk, rich_text_image.pk} <= images.keys()


def test_image_used_by_live_snippet_is_exported(tmp_path):
    image = SpringfieldImage.objects.create(title="Author photo", file=get_test_image_file())
    BlogAuthor.objects.create(name="Author", slug="author", bio=image_embed(image), locale=Locale.get_default(), live=True)
    assert image.pk in rows_for(dump_rows(tmp_path), "cms.SpringfieldImage")


def test_stub_required_image_is_exported(tmp_path, minimal_site):  # noqa: F811
    image = SpringfieldImage.objects.create(title="Smart Window", file=get_test_image_file())
    smart_window = minimal_site.root_page.add_child(
        instance=SmartWindowPage(
            title="Smart Window", slug="smart-window", image=image, heading_text="<p>H</p>", subheading_text="<p>S</p>", live=False
        )
    )
    SimpleRichTextPageFactory(parent=smart_window, live=True, slug="under-stub")
    rows = dump_rows(tmp_path)
    assert smart_window.pk in rows_for(rows, "cms.SmartWindowPage")
    assert image.pk in rows_for(rows, "cms.SpringfieldImage")


def test_image_used_only_in_stub_cleared_content_is_not_exported(tmp_path, minimal_site):  # noqa: F811
    image = SpringfieldImage.objects.create(title="Stub-Art-3c7e", file=get_test_image_file())
    stub = FreeFormPage2026Factory(parent=minimal_site.root_page, live=False, content=[("rich_text", f"<p>Stub-Text-3c7e</p>{image_embed(image)}")])
    SimpleRichTextPageFactory(parent=stub, live=True, slug="under-stub")
    rows = dump_rows(tmp_path)
    assert rows_for(rows, "cms.FreeFormPage2026")[stub.pk]["content"] in ("[]", [])
    assert image.pk not in rows_for(rows, "cms.SpringfieldImage")
    assert "Stub-Text-3c7e" not in json.dumps(rows) and "Stub-Art-3c7e" not in json.dumps(rows)


def test_tags_of_unused_images_are_absent(tmp_path, minimal_site):  # noqa: F811
    unused = SpringfieldImage.objects.create(title="Unused", file=get_test_image_file())
    unused.tags.add("Leaky-Tag-2d9f")
    used = SpringfieldImage.objects.create(title="Used", file=get_test_image_file())
    used.tags.add("Kept-Tag")
    SimpleRichTextPageFactory(parent=minimal_site.root_page, live=True, content=image_embed(used), slug="uses-image")
    rows = dump_rows(tmp_path)
    assert "Leaky-Tag-2d9f" not in json.dumps(rows)
    assert "Kept-Tag" in json.dumps(rows)


def test_snippet_model_without_exported_ids_is_not_exported():
    assert not is_exported(BannerSnippet, 1, ExportContext())


def test_tagged_item_with_stale_content_type_is_dropped(tmp_path, minimal_site):  # noqa: F811
    image = SpringfieldImage.objects.create(title="Stale", file=get_test_image_file())
    image.tags.add("Stale-Tag-6a1c")
    stale = TaggedItem.objects.filter(object_id=image.pk).first()
    TaggedItem.objects.filter(pk=stale.pk).update(content_type=ContentType.objects.create(app_label="gone", model="gone"))
    assert TaggedItem.objects.filter(pk=stale.pk).exists()
    rows = dump_rows(tmp_path)
    assert stale.pk not in rows_for(rows, "taggit.TaggedItem")


def dump_report(tmp_path) -> str:
    report = io.StringIO()
    call_command("dump_published_data", output=str(tmp_path / "report.jsonl"), stdout=report)
    return report.getvalue()


def test_report_lists_stub_pages(tmp_path, minimal_site):  # noqa: F811
    stub = StructuralPageFactory(parent=minimal_site.root_page, live=False, slug="structure")
    SimpleRichTextPageFactory(parent=stub, live=True, slug="under-stub")
    assert f"Stub page {stub.pk} {stub.url_path} (" in dump_report(tmp_path)


def test_report_counts_view_restricted_pages_and_partial_exports(tmp_path, minimal_site):  # noqa: F811
    restricted = SimpleRichTextPageFactory(parent=minimal_site.root_page, live=True, slug="private")
    PageViewRestriction.objects.create(page=restricted, restriction_type=PageViewRestriction.LOGIN)
    SpringfieldImage.objects.create(title="Unused", file=get_test_image_file())
    report = dump_report(tmp_path)
    assert "View-restricted pages dropped: 1" in report
    assert "wagtailcore.Page: exported " in report
    assert "cms.SpringfieldImage: exported 0 of 1" in report


def test_report_summarises_kept_stub_fields_once_per_field(tmp_path, minimal_site):  # noqa: F811
    topic = BlogTopic.objects.create(name="Draft topic", slug="draft-topic", locale=Locale.get_default(), live=False)
    blog_index = minimal_site.root_page.add_child(instance=BlogIndexPage(title="Blog", slug="blog", live=True))
    for slug in ("first", "second"):
        stub = blog_index.add_child(instance=BlogTopicPage(title=slug, slug=slug, topic=topic, live=False))
        SimpleRichTextPageFactory(parent=stub, live=True, slug=f"under-{slug}")
    report = dump_report(tmp_path)
    assert report.count("Kept required field on stub: blog.BlogTopicPage.topic") == 1
    assert "blog.BlogTopicPage.topic (2 pages)" in report


def test_report_counts_streamfield_reference_to_dropped_snippet(tmp_path, minimal_site):  # noqa: F811
    draft_topic = BlogTopic.objects.create(name="Draft topic", slug="draft-topic", locale=Locale.get_default(), live=False)
    minimal_site.root_page.add_child(
        instance=BlogIndexPage(
            title="Blog",
            slug="blog",
            live=True,
            featured_topics=[{"type": "topic", "value": draft_topic.pk}],
        )
    )
    assert "Dangling content references: 1" in dump_report(tmp_path)


def test_report_lists_unpublished_snippets_kept_only_for_stubs(tmp_path, minimal_site):  # noqa: F811
    stub_topic, live_page_topic = (
        BlogTopic.objects.create(name=slug, slug=slug, locale=Locale.get_default(), live=False) for slug in ("stub-topic", "live-page-topic")
    )
    blog_index = minimal_site.root_page.add_child(instance=BlogIndexPage(title="Blog", slug="blog", live=True))
    stub = blog_index.add_child(instance=BlogTopicPage(title="Stub", slug="stub", topic=stub_topic, live=False))
    SimpleRichTextPageFactory(parent=stub, live=True, slug="under-stub")
    blog_index.add_child(instance=BlogTopicPage(title="Live", slug="live", topic=live_page_topic, live=True))
    report = dump_report(tmp_path)
    assert f"Kept unpublished snippet for stub: blog.BlogTopic {stub_topic.pk}\n" in report
    assert f"Kept unpublished snippet for stub: blog.BlogTopic {live_page_topic.pk}\n" not in report
