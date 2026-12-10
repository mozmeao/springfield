# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import pytest
from wagtail.models import Locale, ReferenceIndex

from springfield.blog.models import BlogAuthor
from springfield.cms.images.usage_filters import (
    filter_images_by_locale,
    filter_images_by_mode,
    filter_images_under_pages,
    get_light_counterpart_path,
    is_dark_path,
)
from springfield.cms.models import PartnerRepack
from springfield.cms.models.images import SpringfieldImage
from springfield.cms.tests.factories import ArticleDetailPageFactory, ArticleIndexPageFactory, LocaleFactory, SimpleRichTextPageFactory

pytestmark = [pytest.mark.django_db]


@pytest.mark.parametrize(
    ("dark", "light"),
    [
        ("content.ab12.settings.dark_mode_image", "content.ab12.image"),
        ("content.ab12.settings.dark_mode_mobile_image", "content.ab12.settings.mobile_image"),
        ("table.cd34.dark_mode_image", "table.cd34.image"),
        ("featured_image_dark_mode", "featured_image"),
        ("featured_image_dark_mode_mobile", "featured_image_mobile"),
        ("sticker_dark_mode", "sticker"),
        ("image_dark_mode_mobile", "image_mobile"),
        ("logo_dark", "logo"),
    ],
)
def test_light_counterpart_path(dark, light):
    assert is_dark_path(dark)
    assert not is_dark_path(light)
    assert get_light_counterpart_path(dark) == light


def test_mode_filters_split_a_variant_pair(make_image, make_reference, root_page):
    light, dark, unpaired = make_image(), make_image(), make_image()
    page = SimpleRichTextPageFactory(parent=root_page)
    make_reference(light, page, "content.ab12.image")
    make_reference(dark, page, "content.ab12.settings.dark_mode_image")
    make_reference(unpaired, page, "content.ef56.image")
    images = SpringfieldImage.objects.all()
    assert list(filter_images_by_mode(images, "dark")) == [dark]
    assert list(filter_images_by_mode(images, "light")) == [light]


def test_dark_variant_without_light_image(make_image, make_reference, root_page):
    dark = make_image()
    make_reference(dark, SimpleRichTextPageFactory(parent=root_page), "featured_image_dark_mode")
    images = SpringfieldImage.objects.all()
    assert list(filter_images_by_mode(images, "dark")) == [dark]
    assert list(filter_images_by_mode(images, "light")) == []


def test_light_mode_filter_with_more_dark_references_than_the_database_expression_limit(make_image, make_reference, root_page):
    light, dark = make_image(), make_image()
    page = SimpleRichTextPageFactory(parent=root_page)
    make_reference(light, page, "featured_image")
    dark_reference = make_reference(dark, page, "featured_image_dark_mode")
    ReferenceIndex.objects.bulk_create(
        ReferenceIndex(
            content_type_id=dark_reference.content_type_id,
            base_content_type_id=dark_reference.base_content_type_id,
            object_id=str(page.pk),
            to_content_type_id=dark_reference.to_content_type_id,
            to_object_id=str(dark.pk),
            model_path="content.block.settings.dark_mode_image",
            content_path=f"content.{index}.settings.dark_mode_image",
            content_path_hash=ReferenceIndex._get_content_path_hash(f"content.{index}.settings.dark_mode_image"),
        )
        for index in range(1500)
    )

    assert list(filter_images_by_mode(SpringfieldImage.objects.all(), "light")) == [light]


def test_mode_filter_with_a_real_page(make_image, root_page):
    """End to end through Wagtail's indexer, on ArticleDetailPage's featured image pair."""
    light, dark = make_image(), make_image()
    index = ArticleIndexPageFactory(
        parent=root_page,
        other_articles_heading="<p>More Articles</p>",
        other_articles_subheading="<p>Explore additional articles below.</p>",
    )
    page = ArticleDetailPageFactory(
        parent=index,
        featured_image=light,
        featured_image_dark_mode=dark,
    )
    ReferenceIndex.create_or_update_for_object(page)
    images = SpringfieldImage.objects.all()
    assert list(filter_images_by_mode(images, "dark")) == [dark]
    assert list(filter_images_by_mode(images, "light")) == [light]


@pytest.fixture
def french():
    return LocaleFactory(language_code="fr")


def test_locale_filter_keeps_only_images_the_default_page_does_not_use(make_image, make_reference, root_page, french):
    shared, french_only = make_image(), make_image()
    english_page = SimpleRichTextPageFactory(parent=root_page, slug="firefox-home")
    french_page = SimpleRichTextPageFactory(parent=root_page, slug="accueil", locale=french, translation_key=english_page.translation_key)
    make_reference(shared, english_page, "og_image")
    make_reference(shared, french_page, "og_image")
    make_reference(french_only, french_page, "content.ab12.image")
    assert list(filter_images_by_locale(SpringfieldImage.objects.all(), french)) == [french_only]


def test_locale_filter_counts_a_page_with_no_default_translation(make_image, make_reference, root_page, french):
    image = make_image()
    make_reference(image, SimpleRichTextPageFactory(parent=root_page, locale=french), "og_image")
    assert list(filter_images_by_locale(SpringfieldImage.objects.all(), french)) == [image]


def test_locale_filter_counts_translatable_snippets(make_image, make_reference, french):
    shared, portrait = make_image(), make_image()
    english_author = BlogAuthor.objects.create(name="Ada", slug="ada", locale=Locale.get_default())
    french_author = BlogAuthor.objects.create(name="Ada", slug="ada", locale=french, translation_key=english_author.translation_key)
    make_reference(shared, english_author, "image")
    make_reference(shared, french_author, "image")
    make_reference(portrait, french_author, "bio.ab12.image")
    assert list(filter_images_by_locale(SpringfieldImage.objects.all(), french)) == [portrait]


def test_locale_filter_does_not_pair_a_snippet_with_a_page(make_image, make_reference, root_page, french):
    image = make_image()
    french_author = BlogAuthor.objects.create(name="Ada", slug="ada", locale=french)
    page = SimpleRichTextPageFactory(parent=root_page, translation_key=french_author.translation_key)
    make_reference(image, french_author, "image")
    make_reference(image, page, "og_image")
    assert list(filter_images_by_locale(SpringfieldImage.objects.all(), french)) == [image]


def test_locale_filter_ignores_non_translatable_snippets(make_image, make_reference, french):
    image = make_image()
    make_reference(image, PartnerRepack.objects.create(name="Acme", slug="acme"), "image")
    assert list(filter_images_by_locale(SpringfieldImage.objects.all(), french)) == []


def test_page_tree_filter_covers_translations_and_descendants(make_image, make_reference, root_page, french):
    a, b, c = make_image(), make_image(), make_image()
    english_download = SimpleRichTextPageFactory(parent=root_page, slug="download")
    french_download = SimpleRichTextPageFactory(parent=root_page, slug="telecharger", locale=french, translation_key=english_download.translation_key)
    make_reference(a, SimpleRichTextPageFactory(parent=english_download, slug="child"), "og_image")
    make_reference(b, SimpleRichTextPageFactory(parent=french_download, slug="enfant", locale=french), "og_image")
    make_reference(c, SimpleRichTextPageFactory(parent=root_page, slug="other"), "og_image")
    assert set(filter_images_under_pages(SpringfieldImage.objects.all(), [english_download])) == {a, b}


def test_page_tree_filter_ignores_snippet_references(make_image, make_reference, root_page):
    image = make_image()
    parent = SimpleRichTextPageFactory(parent=root_page, slug="download")
    child = SimpleRichTextPageFactory(parent=parent, slug="child")
    author = BlogAuthor.objects.create(pk=child.pk, name="Ada", slug="ada", locale=Locale.get_default())
    make_reference(image, author, "image")
    assert list(filter_images_under_pages(SpringfieldImage.objects.all(), [parent])) == []
