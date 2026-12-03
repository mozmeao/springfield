# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.staticfiles import finders
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

import pytest
from bs4 import BeautifulSoup
from PIL import Image as PillowImage
from wagtail.models import Collection

from springfield.cms.models.images import SpringfieldImage

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def stub_rendition_pre_generation():
    with patch.object(SpringfieldImage, "_pre_generate_expected_renditions"):
        yield


def png_upload(width, height):
    buffer = BytesIO()
    PillowImage.new("RGB", (width, height), (117, 79, 224)).save(buffer, format="PNG")
    return SimpleUploadedFile("upload.png", buffer.getvalue(), content_type="image/png")


def test_add_view_tags_the_uploaded_image(admin_client):
    admin_client.post(
        reverse("wagtailimages:add"),
        {"title": "Hero", "description": "A hero", "file": png_upload(1920, 1080)},
    )

    assert list(SpringfieldImage.objects.get(title="Hero").tags.names()) == ["16:9"]


def test_edit_view_replacing_the_file_swaps_the_ratio_tag(admin_client, make_image):
    image = make_image()
    image.tags.add("4:3", "brand")

    admin_client.post(
        reverse("wagtailimages:edit", args=[image.pk]),
        {"title": image.title, "description": image.description, "tags": "4:3, brand", "file": png_upload(1080, 1920)},
    )

    assert sorted(image.tags.names()) == ["9:16", "brand"]


def test_multiple_upload_tags_the_image_once_its_details_are_filled_in(admin_client):
    # The model rejects a filename title and a missing description, so the upload step alone
    # never saves an image: it is stored as an UploadedFile until the editor fills in the card.
    upload_response = admin_client.post(
        reverse("wagtailimages:add_multiple"),
        {"files[]": png_upload(1500, 1000), "collection": Collection.get_first_root_node().pk},
        headers={"x-requested-with": "XMLHttpRequest"},
    )
    uploaded_file_id = upload_response.json()["uploaded_file_id"]
    prefix = f"uploaded-image-{uploaded_file_id}"

    admin_client.post(
        reverse("wagtailimages:create_multiple_from_uploaded_image", args=[uploaded_file_id]),
        {
            f"{prefix}-title": "Wide photo",
            f"{prefix}-description": "A wide photo",
            f"{prefix}-collection": Collection.get_first_root_node().pk,
        },
    )

    assert list(SpringfieldImage.objects.get().tags.names()) == ["3:2"]


def test_inline_edit_restores_a_removed_ratio_tag(admin_client, make_image):
    image = make_image()
    image.tags.add("4:3")

    response = admin_client.post(
        reverse("cms_image_inline_edit", args=[image.pk]),
        {
            f"image-{image.pk}-title": image.title,
            f"image-{image.pk}-description": image.description,
            f"image-{image.pk}-tags": "",
        },
    )

    assert list(image.tags.names()) == ["4:3"]
    tags_input = BeautifulSoup(response.content, "html.parser").select_one(f"input[name='image-{image.pk}-tags']")
    assert tags_input["value"] == "4:3"


def test_edit_page_warns_when_close_to_a_ratio(admin_client, make_image):
    image = make_image()
    SpringfieldImage.objects.filter(pk=image.pk).update(width=1920, height=1050)

    response = admin_client.get(reverse("wagtailimages:edit", args=[image.pk]))

    warning = BeautifulSoup(response.content, "html.parser").select_one(".help-block.help-warning")
    assert warning.get_text(strip=True) == "This image is close to 16:9 (1920×1050) but not exact. Check the cropping."


def test_edit_page_has_no_warning_for_an_exact_ratio(admin_client, make_image):
    image = make_image()

    response = admin_client.get(reverse("wagtailimages:edit", args=[image.pk]))

    assert "but not exact" not in response.content.decode()


def upload_from_chooser(admin_client, width, height, query=""):
    response = admin_client.post(
        reverse("wagtailimages_chooser:create") + query,
        {
            "image-chooser-upload-title": "Hero",
            "image-chooser-upload-description": "A hero",
            "image-chooser-upload-file": png_upload(width, height),
        },
    )
    return response.json()


def test_chooser_upload_pauses_on_the_crop_warning(admin_client):
    response_data = upload_from_chooser(admin_client, 1920, 1050)

    image = SpringfieldImage.objects.get(title="Hero")
    assert response_data["step"] == "duplicate_found"
    fragment = BeautifulSoup(response_data["htmlFragment"], "html.parser")
    assert fragment.select_one(".help-warning").get_text(strip=True) == "This image is close to 16:9 (1920×1050) but not exact. Check the cropping."
    assert fragment.select_one("a.use-new-image")["href"] == reverse("wagtailimages_chooser:chosen", args=[image.pk])
    assert fragment.select_one("a.edit-image")["href"] == reverse("wagtailimages:edit", args=[image.pk])


def test_wagtail_chooser_script_still_handles_the_reused_duplicate_found_step():
    # The crop warning borrows this step and its use-new-image link; fail loudly if a Wagtail
    # upgrade renames either.
    script_path = finders.find("wagtailimages/js/image-chooser-modal.js")
    assert script_path, "Wagtail moved its image chooser script"
    script = Path(script_path).read_text(encoding="utf-8")

    assert "duplicate_found" in script
    assert ".use-new-image" in script


def test_chooser_upload_with_select_format_continues_to_the_format_step(admin_client):
    response_data = upload_from_chooser(admin_client, 1920, 1050, query="?select_format=true")

    image = SpringfieldImage.objects.get(title="Hero")
    continue_url = BeautifulSoup(response_data["htmlFragment"], "html.parser").select_one("a.use-new-image")["href"]
    assert continue_url.startswith(reverse("wagtailimages_chooser:select_format", args=[image.pk]))
    assert "select_format=true" in continue_url


def test_chooser_upload_of_an_exact_ratio_is_chosen_straight_away(admin_client):
    response_data = upload_from_chooser(admin_client, 1920, 1080)

    assert response_data["step"] == "chosen"
