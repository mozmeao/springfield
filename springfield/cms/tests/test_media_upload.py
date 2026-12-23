# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.templatetags.static import static
from django.urls import reverse

import pytest
from bs4 import BeautifulSoup
from wagtailmedia.forms import get_media_form
from wagtailmedia.models import Media, MediaType

pytestmark = [pytest.mark.django_db]

# The header `ffmpeg` writes at the start of a WebM file.
WEBM_HEADER = b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01\x42\xf7\x81\x01\x42\xf2\x81\x04\x42\xf3\x81\x08\x42\x82\x84webm\x42\x87\x81\x04\x42\x85\x81\x02"
# The same header with the document type of a Matroska (`.mkv`) file.
MATROSKA_HEADER = (
    b"\x1a\x45\xdf\xa3\xa3\x42\x86\x81\x01\x42\xf7\x81\x01\x42\xf2\x81\x04\x42\xf3\x81\x08\x42\x82\x88matroska\x42\x87\x81\x04\x42\x85\x81\x02"
)
# The WebM header with the size of its document type written in two bytes, which EBML allows.
WEBM_HEADER_WITH_A_TWO_BYTE_DOCTYPE_SIZE = (
    b"\x1a\x45\xdf\xa3\xa0\x42\x86\x81\x01\x42\xf7\x81\x01\x42\xf2\x81\x04\x42\xf3\x81\x08\x42\x82\x40\x04webm\x42\x87\x81\x04\x42\x85\x81\x02"
)
PLAIN_TEXT = b"Plain text in a file renamed to .webm"
SIX_MEGABYTES = 6 * 1024 * 1024

NOT_WEBM_ERROR = "This file is not a WebM video. Export the video in WebM format and upload it again."
NOT_A_VIDEO_ERROR = 'Only WebM videos can be uploaded. Go to Media and choose "Add video".'
TOO_BIG_ERROR = "This WebM video is too big (6.0\xa0MB). Reduce it to 5.0\xa0MB or less and upload it again."


def build_upload_form(file_name, content):
    return get_media_form(Media)(
        data={"title": "Uploaded file"},
        files={"file": SimpleUploadedFile(name=file_name, content=content)},
        instance=Media(type=MediaType.VIDEO),
    )


def test_webm_upload_is_accepted():
    form = build_upload_form(file_name="red-pandas.webm", content=WEBM_HEADER)

    assert form.is_valid(), form.errors


def test_file_named_webm_without_webm_content_is_rejected():
    form = build_upload_form(file_name="recording.webm", content=MATROSKA_HEADER)

    assert form.errors == {"file": [NOT_WEBM_ERROR]}


def test_webm_upload_with_a_two_byte_doctype_size_is_accepted():
    form = build_upload_form(file_name="red-pandas.webm", content=WEBM_HEADER_WITH_A_TWO_BYTE_DOCTYPE_SIZE)

    assert form.is_valid(), form.errors


def test_matroska_file_with_the_webm_doctype_after_its_header_is_rejected():
    form = build_upload_form(file_name="recording.webm", content=MATROSKA_HEADER + b"\x42\x82\x84webm")

    assert form.errors == {"file": [NOT_WEBM_ERROR]}


def test_webm_upload_over_the_size_limit_is_rejected():
    form = build_upload_form(file_name="red-pandas.webm", content=WEBM_HEADER.ljust(SIX_MEGABYTES, b"\0"))

    assert form.errors == {"file": [TOO_BIG_ERROR]}


def test_webm_video_under_another_file_extension_is_rejected():
    form = build_upload_form(file_name="red-pandas.mkv", content=WEBM_HEADER)

    assert form.errors == {"__all__": ["File extension “mkv” is not allowed. Allowed extensions are: webm."]}


def test_upload_of_a_type_other_than_video_is_rejected():
    form = get_media_form(Media)(
        data={"title": "Uploaded file"},
        files={"file": SimpleUploadedFile(name="payload.html", content=WEBM_HEADER)},
        instance=Media(type="media"),
    )

    assert form.errors == {"__all__": [NOT_A_VIDEO_ERROR]}


def test_file_that_django_rejects_gets_no_webm_check():
    form = build_upload_form(file_name="red-pandas.webm", content=b"")

    assert form.errors["file"] == ["The submitted file is empty."]


def test_upload_form_asks_only_for_what_the_video_blocks_use():
    form = build_upload_form(file_name="red-pandas.webm", content=WEBM_HEADER)

    assert list(form.fields) == ["title", "file", "tags"]
    expected_help_text = (
        "A WebM, MP4 or MOV video. A web-ready WebM is uploaded as prepared, up to 5.0\xa0MB. Your browser converts MP4 or MOV to WebM."
    )
    assert form.fields["file"].help_text == expected_help_text


def test_upload_form_accepts_convertible_video_types():
    form = build_upload_form(file_name="red-pandas.webm", content=WEBM_HEADER)

    accept = form.fields["file"].widget.attrs["accept"]
    assert sorted(accept.split(",")) == [".mov", ".mp4", ".webm"]


def test_video_extensions_setting_allows_only_webm():
    # `FileExtensionValidator` takes its allowed list from this setting, so widening it to match
    # the file picker would let an unconverted `.mp4` reach storage.
    assert settings.WAGTAILMEDIA["VIDEO_EXTENSIONS"] == ["webm"]


@pytest.fixture
def uploaded_video():
    return Media.objects.create(title="Red pandas", type=MediaType.VIDEO, file=ContentFile(content=WEBM_HEADER, name="red-pandas.webm"))


def test_editing_a_video_does_not_check_its_stored_file():
    video = Media.objects.create(title="Stored before the checks", type=MediaType.VIDEO, file=ContentFile(content=PLAIN_TEXT, name="notes.webm"))

    form = get_media_form(Media)(data={"title": "Renamed"}, instance=video)

    assert form.is_valid(), form.errors


def test_replacement_with_the_same_file_name_gets_a_new_url(admin_client, uploaded_video):
    old_name, old_url = uploaded_video.file.name, uploaded_video.file.url

    admin_client.post(
        path=reverse("wagtailmedia:edit", args=[uploaded_video.id]),
        data={"title": uploaded_video.title, "file": SimpleUploadedFile(name=uploaded_video.filename, content=WEBM_HEADER)},
    )

    uploaded_video.refresh_from_db()
    assert uploaded_video.file.url != old_url
    assert uploaded_video.file.storage.exists(uploaded_video.file.name)
    assert not uploaded_video.file.storage.exists(old_name)


def test_replacement_with_the_name_of_an_earlier_file_gets_a_new_url(admin_client, uploaded_video):
    first_url = uploaded_video.file.url
    edit_url = reverse("wagtailmedia:edit", args=[uploaded_video.id])
    for file_name in ("other-name.webm", uploaded_video.filename):
        admin_client.post(path=edit_url, data={"title": uploaded_video.title, "file": SimpleUploadedFile(name=file_name, content=WEBM_HEADER)})

    uploaded_video.refresh_from_db()
    assert uploaded_video.file.name != "media/other-name.webm"
    assert uploaded_video.file.url != first_url


def test_add_video_view_loads_the_browser_side_converter(admin_client):
    response = admin_client.get(path=reverse("wagtailmedia:add", args=["video"]))

    page_html = response.content.decode()
    assert static("js/wagtailadmin-video-optimizer-init.js") in page_html
    # The init script injects this bundle itself, so the URL reaches it under the name
    # it reads off `window`, not as a script tag it would have to find.
    assert f'window.VIDEO_OPTIMIZER_BUNDLE_URL = "{static("js/wagtailadmin-video-optimizer.js")}"' in page_html
    assert f'<script src="{static("js/wagtailadmin-video-optimizer.js")}"' not in page_html


def test_media_library_offers_only_a_video_upload(admin_client):
    response = admin_client.get(path=reverse("wagtailmedia:index"))

    add_links = [link["href"] for link in BeautifulSoup(response.content, "html.parser").select('a.button[href$="/add/"]')]
    assert add_links == [reverse("wagtailmedia:add", args=["video"])]
