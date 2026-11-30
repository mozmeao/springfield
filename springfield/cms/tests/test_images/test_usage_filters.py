# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import re

from django.contrib.contenttypes.models import ContentType

import pytest
from wagtail.models import ReferenceIndex

from springfield.cms.images.usage_filters import filter_images_by_mode, get_light_counterpart_path, is_dark_path
from springfield.cms.models.images import SpringfieldImage
from springfield.cms.tests.factories import ArticleDetailPageFactory, ArticleIndexPageFactory, SimpleRichTextPageFactory

pytestmark = [pytest.mark.django_db]


@pytest.fixture
def make_reference():
    """Create a ReferenceIndex row from `source` to `image` at `content_path`, without going through a page's fields."""

    def create(image, source, content_path):
        return ReferenceIndex.objects.create(
            content_type=ContentType.objects.get_for_model(source),
            base_content_type=source.get_base_content_type(),
            object_id=str(source.pk),
            to_content_type=ContentType.objects.get_for_model(SpringfieldImage),
            to_object_id=str(image.pk),
            model_path=re.sub(r"[0-9a-f]{4,}(-[0-9a-f]{4,})*", "block", content_path),
            content_path=content_path,
            content_path_hash=ReferenceIndex._get_content_path_hash(content_path),
        )

    return create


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
