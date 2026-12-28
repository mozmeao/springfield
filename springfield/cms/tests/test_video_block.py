# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from io import BytesIO
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import User
from django.core.files.base import ContentFile

import pytest
import requests
import responses
from bs4 import BeautifulSoup
from freezegun import freeze_time
from PIL import Image
from wagtail.blocks import StructBlock, StructBlockValidationError, StructValue
from wagtail.utils.file import hash_filelike
from wagtail_localize.segments import OverridableSegmentValue
from wagtail_localize.segments.extract import StreamFieldSegmentExtractor
from wagtail_localize.segments.ingest import StreamFieldSegmentsWriter
from wagtailmedia.models import Media, MediaType

from springfield.blog.models import BlogArticlePage
from springfield.cms.blocks import (
    YOUTUBE_THUMBNAIL_COLLECTION_NAME,
    AnimationBlock,
    AssetLinkSourceBlock,
    UploadedVideoSourceBlock,
    VideoBlock,
    VideoSourceValue,
    YouTubeSourceBlock,
    get_or_create_youtube_thumbnail_collection,
)
from springfield.cms.models import SpringfieldImage
from springfield.cms.tests.test_blocks import assert_video_attributes
from springfield.cms.utils import current_request

pytestmark = pytest.mark.django_db

VIDEO_ID = "AbCdEfGhIjK"
OTHER_VIDEO_ID = "ZyXwVuTsRqP"
YOUTUBE_URL = f"https://www.youtube.com/watch?v={VIDEO_ID}"
OTHER_YOUTUBE_URL = f"https://www.youtube.com/watch?v={OTHER_VIDEO_ID}"
YOUTUBE_CHANNEL_URL = "https://www.youtube.com/@firefox"
SELF_HOSTED_URL = "https://assets.mozilla.net/video/firefox-demo.webm"
OTHER_SELF_HOSTED_URL = "https://assets.mozilla.net/video/firefox-demo-fr.webm"
MAXRES_URL = f"https://img.youtube.com/vi/{VIDEO_ID}/maxresdefault.jpg"
HQ_URL = f"https://img.youtube.com/vi/{VIDEO_ID}/hqdefault.jpg"
ALT_TEXT = "Red pandas playing"
SOURCE_BLOCK_ID = "source-0001"


def build_jpeg_bytes():
    buffer = BytesIO()
    Image.new("RGB", (16, 9), (255, 0, 0)).save(buffer, "JPEG")
    return buffer.getvalue()


def mock_thumbnail(url):
    responses.add(responses.GET, url, body=build_jpeg_bytes(), content_type="image/jpeg")


def create_image(filename, collection=None):
    content = build_jpeg_bytes()
    collection_kwargs = {"collection": collection} if collection else {}
    return SpringfieldImage.objects.create(
        title="A stored image",
        is_decorative=True,
        file=ContentFile(content, name=filename),
        file_hash=hash_filelike(BytesIO(content)),
        **collection_kwargs,
    )


def create_stored_thumbnail(video_id):
    return create_image(f"{video_id}-maxresdefault.jpg", collection=get_or_create_youtube_thumbnail_collection())


def build_video_data(
    source_type: str,
    alt: str = ALT_TEXT,
    video_url: str | None = None,
    video_file: int | None = None,
    poster: int | None = None,
) -> dict:
    """
    The stored shape of a Video or Animation block: one source in its selector, and the fields outside it.

    The source holds only the fields its own block declares. Wagtail drops an undeclared key,
    which would make the fixture stand for a value that cannot be stored.
    """
    source_fields = {"video_file": video_file} if source_type == "upload" else {"video_url": video_url}
    return {"source": [{"type": source_type, "value": {**source_fields, "poster": poster}, "id": SOURCE_BLOCK_ID}], "alt": alt}


def build_block_value(
    block: StructBlock,
    source_type: str,
    video_url: str | None = None,
    video_file: int | None = None,
    poster: int | None = None,
) -> VideoSourceValue:
    """A Video or Animation block value holding one source of `source_type`."""
    return block.to_python(build_video_data(source_type, video_url=video_url, video_file=video_file, poster=poster))


def build_youtube_source(video_url: str = YOUTUBE_URL, poster: SpringfieldImage | None = None) -> StructValue:
    return YouTubeSourceBlock().to_python({"video_url": video_url, "poster": poster.pk if poster else None})


def get_error_fields(exc_info):
    return set(exc_info.value.block_errors)


def create_video(file_name):
    return Media.objects.create(title="Red pandas", type=MediaType.VIDEO, file=ContentFile(content=b"WebM video", name=file_name))


@pytest.fixture
def editor_poster():
    return create_image("editor-poster.jpg")


@pytest.fixture
def uploaded_video():
    return create_video(file_name="red-pandas.webm")


@pytest.fixture
def editor_request():
    request = SimpleNamespace(resolver_match=None, user=User.objects.create_user("editor@mozilla.com"))
    token = current_request.set(request)
    yield request
    current_request.reset(token)


@pytest.fixture(autouse=True)
def mocked_responses():
    """Mock every request, so a test that reaches YouTube without mocking it fails."""
    with responses.mock:
        yield


@pytest.fixture
def frozen_clock():
    """Stops the clock. Move it forward with `frozen_clock.tick(seconds)`."""
    with freeze_time() as frozen_time:
        yield frozen_time


# Filling an empty poster with the YouTube thumbnail


def test_youtubesourceblock_empty_poster_gets_the_youtube_thumbnail(editor_request):
    mock_thumbnail(MAXRES_URL)

    poster = YouTubeSourceBlock().clean(build_youtube_source())["poster"]

    assert poster.collection.name == YOUTUBE_THUMBNAIL_COLLECTION_NAME
    assert poster.title == f"YouTube thumbnail: {VIDEO_ID}"
    assert poster.filename.startswith(f"{VIDEO_ID}-maxresdefault")
    assert poster.is_decorative
    assert poster.uploaded_by_user == editor_request.user
    assert [call.request.url for call in responses.calls] == [MAXRES_URL]


def test_youtubesourceblock_thumbnail_falls_back_to_hqdefault():
    responses.add(responses.GET, MAXRES_URL, status=404)
    mock_thumbnail(HQ_URL)

    poster = YouTubeSourceBlock().clean(build_youtube_source())["poster"]

    assert poster.filename.startswith(f"{VIDEO_ID}-hqdefault")
    assert [call.request.url for call in responses.calls] == [MAXRES_URL, HQ_URL]


@pytest.mark.parametrize(
    "video_url",
    [f"https://youtu.be/{VIDEO_ID}#t=42", f"https://www.youtube.com/shorts/{VIDEO_ID}", f"https://www.youtube-nocookie.com/embed/{VIDEO_ID}"],
)
def test_youtubesourceblock_thumbnail_for_other_youtube_links(video_url):
    mock_thumbnail(MAXRES_URL)

    poster = YouTubeSourceBlock().clean(build_youtube_source(video_url=video_url))["poster"]

    assert poster.filename.startswith(f"{VIDEO_ID}-maxresdefault")


def test_youtubesourceblock_stored_thumbnail_is_reused_without_downloading():
    stored_thumbnail = create_stored_thumbnail(VIDEO_ID)

    poster = YouTubeSourceBlock().clean(build_youtube_source())["poster"]

    assert poster == stored_thumbnail
    assert len(responses.calls) == 0


# Keeping or replacing a poster that is already set


def test_youtubesourceblock_keeps_the_editors_poster(editor_poster):
    poster = YouTubeSourceBlock().clean(build_youtube_source(poster=editor_poster))["poster"]

    assert poster == editor_poster
    assert len(responses.calls) == 0


def test_assetlinksourceblock_keeps_the_editors_poster(editor_poster):
    block = AssetLinkSourceBlock()

    value = block.clean(block.to_python({"video_url": SELF_HOSTED_URL, "poster": editor_poster.pk}))

    assert value["poster"] == editor_poster


def test_uploadedvideosourceblock_keeps_the_editors_poster(uploaded_video, editor_poster):
    block = UploadedVideoSourceBlock()

    value = block.clean(block.to_python({"video_file": uploaded_video.pk, "poster": editor_poster.pk}))

    assert value["poster"] == editor_poster


def test_youtubesourceblock_image_named_like_a_thumbnail_outside_the_collection_is_kept():
    imported_poster = create_image(f"{OTHER_VIDEO_ID}-maxresdefault.jpg")

    poster = YouTubeSourceBlock().clean(build_youtube_source(poster=imported_poster))["poster"]

    assert poster == imported_poster
    assert len(responses.calls) == 0


def test_youtubesourceblock_thumbnail_of_the_current_video_is_kept():
    stored_thumbnail = create_stored_thumbnail(VIDEO_ID)

    poster = YouTubeSourceBlock().clean(build_youtube_source(poster=stored_thumbnail))["poster"]

    assert poster == stored_thumbnail
    assert len(responses.calls) == 0


def test_youtubesourceblock_changing_the_youtube_video_changes_its_thumbnail():
    old_thumbnail = create_stored_thumbnail(OTHER_VIDEO_ID)
    mock_thumbnail(MAXRES_URL)

    poster = YouTubeSourceBlock().clean(build_youtube_source(poster=old_thumbnail))["poster"]

    assert poster.filename.startswith(f"{VIDEO_ID}-maxresdefault")


def test_youtubesourceblock_clearing_the_youtube_url_on_a_draft_clears_its_thumbnail():
    stored_thumbnail = create_stored_thumbnail(VIDEO_ID)

    value = YouTubeSourceBlock().clean_deferred(build_youtube_source(video_url="", poster=stored_thumbnail))

    assert value["poster"] is None


# Each source takes only the kind of link it can play


def test_youtubesourceblock_rejects_youtube_channel_link_without_fetching():
    with pytest.raises(StructBlockValidationError) as exc_info:
        YouTubeSourceBlock().clean(build_youtube_source(video_url=YOUTUBE_CHANNEL_URL))

    assert get_error_fields(exc_info) == {"video_url"}
    assert len(responses.calls) == 0


def test_youtubesourceblock_rejects_an_assets_url():
    with pytest.raises(StructBlockValidationError) as exc_info:
        YouTubeSourceBlock().clean(build_youtube_source(video_url=SELF_HOSTED_URL))

    assert get_error_fields(exc_info) == {"video_url"}


def test_assetlinksourceblock_rejects_youtube_url(editor_poster):
    block = AssetLinkSourceBlock()

    with pytest.raises(StructBlockValidationError) as exc_info:
        block.clean(block.to_python({"video_url": YOUTUBE_URL, "poster": editor_poster.pk}))

    assert get_error_fields(exc_info) == {"video_url"}


# Publishing needs a poster; a draft doesn't


@pytest.mark.parametrize(("block_class", "source_field"), [(AssetLinkSourceBlock, "video_url"), (UploadedVideoSourceBlock, "video_file")])
def test_publishing_an_empty_source_shows_error_for_poster(block_class, source_field):
    block = block_class()

    with pytest.raises(StructBlockValidationError) as exc_info:
        block.clean(block.to_python({}))

    assert get_error_fields(exc_info) == {source_field, "poster"}


@pytest.mark.parametrize("block_class", [AssetLinkSourceBlock, UploadedVideoSourceBlock])
def test_a_draft_saves_an_empty_source_without_a_poster(block_class):
    block = block_class()

    draft_value = block.clean_deferred(block.to_python({}))

    assert draft_value["poster"] is None


def test_a_draft_saves_a_linked_video_whose_source_has_no_poster():
    block = VideoBlock()
    stored = build_video_data(source_type="asset_link", video_url=SELF_HOSTED_URL, poster=None)

    draft_value = block.clean_deferred(block.to_python(stored))

    assert draft_value.source_url == SELF_HOSTED_URL
    assert draft_value.poster is None


def test_a_draft_saves_an_uploaded_video_whose_source_has_no_poster(uploaded_video):
    block = VideoBlock()
    stored = build_video_data(source_type="upload", video_file=uploaded_video.pk, poster=None)

    draft_value = block.clean_deferred(block.to_python(stored))

    assert draft_value.source_url == uploaded_video.file.url
    assert draft_value.poster is None


def test_blog_hero_video_gets_the_youtube_thumbnail():
    mock_thumbnail(MAXRES_URL)
    stream_block = BlogArticlePage._meta.get_field("hero_video").stream_block

    value = stream_block.clean(
        stream_block.to_python([{"type": "video", "value": build_video_data(source_type="youtube", video_url=YOUTUBE_URL), "id": "hero-0001"}])
    )

    hero_poster = value[0].value.poster

    assert hero_poster.filename.startswith(f"{VIDEO_ID}-maxresdefault")


# When the thumbnail can't be stored, publishing reports it on the poster and a draft saves without one


def test_youtubesourceblock_publishing_is_rejected_when_no_thumbnail_can_be_downloaded():
    responses.add(responses.GET, MAXRES_URL, status=404)
    responses.add(responses.GET, HQ_URL, status=404)

    with pytest.raises(StructBlockValidationError) as exc_info:
        YouTubeSourceBlock().clean(build_youtube_source())

    assert get_error_fields(exc_info) == {"poster"}


def test_youtubesourceblock_a_draft_saves_when_no_thumbnail_can_be_downloaded():
    responses.add(responses.GET, MAXRES_URL, status=404)
    responses.add(responses.GET, HQ_URL, status=404)

    draft_value = YouTubeSourceBlock().clean_deferred(build_youtube_source())

    assert draft_value["poster"] is None


def test_youtubesourceblock_youtube_unreachable_is_tried_once():
    responses.add(responses.GET, MAXRES_URL, body=requests.ConnectionError("down"))

    with pytest.raises(StructBlockValidationError) as exc_info:
        YouTubeSourceBlock().clean(build_youtube_source())

    assert get_error_fields(exc_info) == {"poster"}
    assert [call.request.url for call in responses.calls] == [MAXRES_URL]


def test_youtubesourceblock_reports_a_storage_failure_on_the_poster():
    mock_thumbnail(MAXRES_URL)

    with mock.patch.object(SpringfieldImage.objects, "create", side_effect=OSError("storage down")):
        with pytest.raises(StructBlockValidationError) as exc_info:
            YouTubeSourceBlock().clean(build_youtube_source())

    assert get_error_fields(exc_info) == {"poster"}


# One save gets a limited time for all of its thumbnail downloads


def test_youtubesourceblock_downloads_stop_once_a_save_runs_out_of_time(editor_request, frozen_clock):
    def slow_not_found(request):
        frozen_clock.tick(11)
        return 404, {}, ""

    responses.add_callback(responses.GET, MAXRES_URL, callback=slow_not_found)

    with pytest.raises(StructBlockValidationError) as first_video_errors:
        YouTubeSourceBlock().clean(build_youtube_source())
    with pytest.raises(StructBlockValidationError) as second_video_errors:
        YouTubeSourceBlock().clean(build_youtube_source(video_url=OTHER_YOUTUBE_URL))

    assert get_error_fields(first_video_errors) == {"poster"}
    assert get_error_fields(second_video_errors) == {"poster"}
    assert [call.request.url for call in responses.calls] == [MAXRES_URL]


def test_youtubesourceblock_download_stops_when_the_body_runs_out_of_time(editor_request, frozen_clock):
    def slow_body(request):
        frozen_clock.tick(11)
        return 200, {"Content-Type": "image/jpeg"}, build_jpeg_bytes()

    responses.add_callback(responses.GET, MAXRES_URL, callback=slow_body)

    with pytest.raises(StructBlockValidationError) as exc_info:
        YouTubeSourceBlock().clean(build_youtube_source())

    assert get_error_fields(exc_info) == {"poster"}
    assert not SpringfieldImage.objects.filter(collection__name=YOUTUBE_THUMBNAIL_COLLECTION_NAME).exists()


# Rendering


@pytest.mark.parametrize(
    ("source_type", "video_url"),
    [
        ("youtube", YOUTUBE_URL),
        ("youtube", f"https://www.youtube.com/shorts/{VIDEO_ID}"),
        ("youtube", f"https://www.youtube-nocookie.com/embed/{VIDEO_ID}"),
        ("asset_link", SELF_HOSTED_URL),
    ],
)
def test_render_with_poster(source_type, video_url, editor_poster):
    data = build_video_data(source_type=source_type, video_url=video_url, poster=editor_poster.pk)

    soup = BeautifulSoup(VideoBlock().render(VideoBlock().to_python(data)), "html.parser")

    assert_video_attributes(video_element=soup.select_one("div.fl-video"), video_data={"value": data}, expected_video_id=VIDEO_ID)


@pytest.mark.parametrize(("source_type", "video_url"), [("youtube", YOUTUBE_URL), ("asset_link", SELF_HOSTED_URL)])
def test_render_without_poster(source_type, video_url):
    data = build_video_data(source_type=source_type, video_url=video_url, poster=None)

    soup = BeautifulSoup(VideoBlock().render(VideoBlock().to_python(data)), "html.parser")

    video_element = soup.select_one("div.fl-video")
    assert_video_attributes(video_element=video_element, video_data={"value": data}, expected_video_id=VIDEO_ID)
    assert not video_element.select_one("button.fl-video-play").has_attr("data-video-poster")
    assert video_element.select_one("img.fl-video-poster") is None


# Choosing where the video lives


def test_a_youtube_source_publishes_on_a_video_block_but_not_on_an_animation(editor_poster):
    """The embedded YouTube player cannot be muted or looped, so only the video selector declares a YouTube child."""
    stored = build_video_data(source_type="youtube", video_url=YOUTUBE_URL, poster=editor_poster.pk)
    video_block = VideoBlock()
    animation_block = AnimationBlock()

    assert video_block.clean(video_block.to_python(stored)).source_url == YOUTUBE_URL

    with pytest.raises(StructBlockValidationError) as exc_info:
        animation_block.clean(animation_block.to_python(stored))
    assert get_error_fields(exc_info) == {"source"}


@pytest.mark.parametrize("build_block", [VideoBlock, AnimationBlock], ids=["video", "animation"])
def test_publishing_without_a_source_is_rejected(build_block):
    block = build_block()

    with pytest.raises(StructBlockValidationError) as exc_info:
        block.clean(block.to_python({"source": [], "alt": ALT_TEXT}))

    assert get_error_fields(exc_info) == {"source"}


def test_video_block_a_draft_saves_without_a_source():
    block = VideoBlock()

    value = block.clean_deferred(block.to_python({"source": [], "alt": ""}))

    assert value.source_url == ""


def test_an_optional_animation_publishes_without_a_source():
    block = AnimationBlock(required=False)

    value = block.clean(block.to_python({"source": []}))

    assert value.source_url == ""


@pytest.mark.parametrize("build_block", [VideoBlock, AnimationBlock], ids=["video", "animation"])
def test_a_second_source_is_rejected(build_block, editor_poster):
    block = build_block()
    source = {"type": "asset_link", "value": {"video_url": SELF_HOSTED_URL, "poster": editor_poster.pk}}

    with pytest.raises(StructBlockValidationError) as exc_info:
        block.clean(block.to_python({"source": [{**source, "id": "source-0001"}, {**source, "id": "source-0002"}], "alt": "Two sources"}))

    assert get_error_fields(exc_info) == {"source"}


def test_video_block_reports_a_missing_poster_error_on_the_source_field():
    block = VideoBlock()

    with pytest.raises(StructBlockValidationError) as exc_info:
        block.clean(build_block_value(block, source_type="asset_link", video_url=SELF_HOSTED_URL))

    assert get_error_fields(exc_info) == {"source"}


def test_an_animation_stored_without_the_settings_keys_autoplays_on_a_loop(editor_poster):
    block = AnimationBlock()
    stored = build_video_data(source_type="asset_link", video_url=SELF_HOSTED_URL, poster=editor_poster.pk)

    soup = BeautifulSoup(block.render(block.to_python(stored)), "html.parser")

    # autoplay_once renders fl-animation instead, so reaching this container pins the playback default.
    animation = soup.select_one("div.fl-video-is-animation")
    assert animation is not None
    # A poster with no video renders the same container without a video element.
    video_element = animation.select_one("video")
    assert video_element is not None
    assert video_element.has_attr("autoplay")
    assert video_element.has_attr("loop")
    assert animation.select_one("button.js-animation-pause") is None
    assert not animation.has_attr("data-aspect-ratio")


# Uploaded videos


def test_video_block_plays_an_uploaded_file(editor_poster):
    block = VideoBlock()
    # The file is named like a YouTube link. It plays as an uploaded file, not in the YouTube player.
    recap = create_video(file_name="recap.youtube.com.webm")
    value = block.clean(build_block_value(block, source_type="upload", video_file=recap.id, poster=editor_poster.pk))

    button = BeautifulSoup(block.render(value), "html.parser").select_one("button.js-video-play")

    assert button["data-video-type"] == "cdn"
    assert button["data-video-url"] == recap.file.url
    assert button["data-video-url"].endswith(".youtube.com.webm")


def test_animation_block_plays_an_uploaded_file(uploaded_video, editor_poster):
    block = AnimationBlock()
    value = block.clean(build_block_value(block, source_type="upload", video_file=uploaded_video.id, poster=editor_poster.pk))

    source_element = BeautifulSoup(block.render(value), "html.parser").select_one("source")

    assert source_element["src"] == uploaded_video.file.url


def test_video_block_renders_nothing_after_its_uploaded_video_is_deleted(uploaded_video, editor_poster):
    block = VideoBlock()
    value = build_block_value(block, source_type="upload", video_file=uploaded_video.id, poster=editor_poster.pk)
    soup = BeautifulSoup(block.render(value), "html.parser")
    assert soup.select_one("button.js-video-play") is not None
    video_id = uploaded_video.id
    uploaded_video.delete()

    rendered = block.render(build_block_value(block, source_type="upload", video_file=video_id, poster=editor_poster.pk))

    assert rendered.strip() == ""


def test_animation_block_with_a_poster_and_no_video_shows_the_poster(editor_poster):
    block = AnimationBlock(required=False)

    soup = BeautifulSoup(block.render(build_block_value(block, source_type="asset_link", video_url="", poster=editor_poster.pk)), "html.parser")

    assert soup.select_one("video") is None
    assert soup.select_one("button") is None
    poster = soup.select_one("img.fl-video-poster")
    expected_poster_url = editor_poster.get_rendition("width-800").url
    assert poster["src"] == expected_poster_url
    assert poster["alt"] == ALT_TEXT


# Translation


def test_video_block_translated_video_url_lands_on_the_source_child(editor_poster):
    block = VideoBlock()
    value = build_block_value(block, source_type="asset_link", video_url=SELF_HOSTED_URL, poster=editor_poster.pk)
    writer = StreamFieldSegmentsWriter(field=None, src_locale=None, tgt_locale=None)

    # The path is the one StreamFieldSegmentExtractor emits for a field inside the chosen source.
    translated_url = OverridableSegmentValue(f"source.{SOURCE_BLOCK_ID}.video_url", OTHER_SELF_HOSTED_URL)

    translated = writer.handle_struct_block(value, [translated_url])

    assert translated.chosen_source.value["video_url"] == OTHER_SELF_HOSTED_URL


def test_video_block_translators_get_no_segment_for_the_uploaded_video(uploaded_video, editor_poster):
    block = VideoBlock()
    value = build_block_value(block, source_type="upload", video_file=uploaded_video.id, poster=editor_poster.pk)

    segments = StreamFieldSegmentExtractor(field=None, include_overridables=True).handle_struct_block(value)

    segment_paths = {segment.path for segment in segments}
    assert segment_paths == {"alt", f"source.{SOURCE_BLOCK_ID}.poster"}


# Editor help text


def test_uploaded_video_help_text_does_not_promise_the_filename_decides_transparency():
    help_text = UploadedVideoSourceBlock().child_blocks["video_file"].field.help_text

    # wagtailadmin-video-optimizer.js names an upload from its video track, so the
    # name an editor types here does not decide whether Safari gets a poster image.
    assert "A video with transparency is detected on upload and renders with it." in help_text


def test_asset_link_help_text_still_tells_the_editor_to_name_the_file():
    help_text = AssetLinkSourceBlock().child_blocks["video_url"].field.help_text

    # Nothing optimises a linked file, so its stored name is the editor's own.
    assert "A file whose name ends in -alpha.webm renders with transparency." in help_text
