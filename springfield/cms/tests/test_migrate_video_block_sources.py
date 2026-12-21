# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

# Covers the command that moves stored Video and Animation blocks onto their source selector.

import json
from io import StringIO

from django.core.management import call_command
from django.db.utils import IntegrityError

import pytest
from bs4 import BeautifulSoup
from wagtail.models import Locale, Revision
from wagtail_localize.models import OverridableSegment, SegmentOverride, Translation, TranslationContext, TranslationSource

from springfield.cms.blocks import AnimationBlock, VideoBlock
from springfield.cms.management.commands.migrate_video_block_sources import build_source_id, migrate_block_value, walk_and_migrate
from springfield.cms.models import SpringfieldImage
from springfield.cms.models.pages import FreeFormPage2026
from springfield.cms.models.snippets import SyncedBlockSnippet
from springfield.cms.tests.factories import FreeFormPage2026Factory
from springfield.cms.tests.test_blocks import assert_video_attributes
from springfield.cms.tests.test_video_block import create_image, create_video

pytestmark = pytest.mark.django_db

YOUTUBE_URL = "https://www.youtube.com/watch?v=AbCdEfGhIjK"
YOUTUBE_VIDEO_ID = "AbCdEfGhIjK"
ASSETS_URL = "https://assets.mozilla.net/video/firefox-demo.webm"
ALT_TEXT = "Red pandas playing"
OVERRIDDEN_URL = "https://assets.mozilla.net/video/firefox-demo-fr.webm"
REENTERED_URL = "https://assets.mozilla.net/video/firefox-demo-fr-again.webm"
BLOCK_ID = "11111111-1111-1111-1111-111111111111"
OTHER_BLOCK_ID = "22222222-2222-2222-2222-222222222222"
PAGE_TITLE = "Old shape page"


def build_old_block(block_type: str = "video", block_id: str = BLOCK_ID, **source_fields) -> dict:
    """A Video or Animation block in the shape stored before the per-source selector existed."""
    value = {"alt": ALT_TEXT, "aspect_ratio": "", **source_fields}
    return {"type": block_type, "value": value, "id": block_id}


def build_page_content(video_blocks: list[dict]) -> list[dict]:
    """
    A whole content field, holding `video_blocks` where they really live, inside a Media + Content block.

    Neither block is a child of the field's own StreamBlock, and Wagtail drops a stored child
    whose type the stream does not declare, so a fixture that puts one at the top level has
    nothing left to migrate by the time the command reads it.
    """
    return [{"type": "media_content", "id": "media-content-block", "value": {"media": video_blocks}}]


def build_old_page(parent, video_blocks: list[dict], slug: str = "old-shape") -> FreeFormPage2026:
    """
    A page whose stored content holds `video_blocks`, written straight to the column.

    Assigning the blocks and saving would run them through the current definitions, which no
    longer declare video_url, video_file or poster and would drop all three -- the very loss
    the command exists to prevent.
    """
    page = FreeFormPage2026Factory(parent=parent, slug=slug, title=PAGE_TITLE)
    set_stored_content(page, build_page_content(video_blocks))
    return page


def set_stored_content(page, blocks: list[dict], field_name: str = "content") -> None:
    type(page).objects.filter(pk=page.pk).update(**{field_name: json.dumps(blocks)})


def get_stored_content(page, field_name: str = "content") -> list[dict]:
    return list(getattr(type(page).objects.get(pk=page.pk), field_name).raw_data)


def get_stored_videos(page) -> list[dict]:
    """Every Video and Animation block stored in the page's content."""
    return [child for block in get_stored_content(page) for child in block["value"]["media"]]


def get_source_child(block: dict) -> dict:
    return block["value"]["source"][0]


def store_old_shape_revision(page, video_blocks: list[dict]) -> Revision:
    """
    A revision of `page` whose content field holds `video_blocks`.

    The revision is saved first and its stored JSON replaced afterwards, so the row carries
    every field Wagtail expects while the blocks stay in the shape the command has to read.
    """
    revision = page.save_revision()
    content = {**revision.content, "content": json.dumps(build_page_content(video_blocks))}
    Revision.objects.filter(pk=revision.pk).update(content=content)
    return revision


def store_old_shape_translation_source(page, video_blocks: list[dict]) -> TranslationSource:
    """A translation snapshot of `page` whose content field holds `video_blocks`."""
    source, _ = TranslationSource.get_or_create_from_instance(page)
    snapshot = json.loads(source.content_json)
    snapshot["content"] = json.dumps(build_page_content(video_blocks))
    TranslationSource.objects.filter(pk=source.pk).update(content_json=json.dumps(snapshot))
    source.refresh_from_db()
    return source


def delete_page_keeping_its_snapshot(page) -> None:
    """
    Delete `page` and leave the translation snapshot taken from it behind, pointing at nothing.

    cleanup_translation_on_delete wipes every snapshot for a translation key once no Translation
    is left for it, and the one it keeps here runs between two locales that are not the deleted
    page's, so the deletion passes over it.
    """
    french_page = page.copy_for_translation(Locale.objects.get(language_code="fr"), copy_parents=True)
    french_source, _ = TranslationSource.get_or_create_from_instance(french_page)
    # The home fixture only sets up en-US and French, and the target locale has to be a third one.
    german_locale, _ = Locale.objects.get_or_create(language_code="de")
    Translation.objects.create(source=french_source, target_locale=german_locale)
    page.delete()


def run_migration(*arguments) -> str:
    output = StringIO()
    call_command("migrate_video_block_sources", *arguments, stdout=output)
    return output.getvalue()


@pytest.fixture
def poster(db):
    return create_image("editor-poster.jpg")


@pytest.fixture
def home(minimal_site):
    return minimal_site.root_page


# The mapping from a stored value to a source child


def test_a_youtube_url_becomes_a_youtube_source():
    migrated = migrate_block_value({"video_url": YOUTUBE_URL, "poster": 7}, BLOCK_ID)

    assert migrated["source"][0]["type"] == "youtube"
    assert migrated["source"][0]["value"]["video_url"] == YOUTUBE_URL


def test_an_assets_url_becomes_an_asset_link_source():
    migrated = migrate_block_value({"video_url": ASSETS_URL, "poster": 7}, BLOCK_ID)

    assert migrated["source"][0]["type"] == "asset_link"
    assert migrated["source"][0]["value"]["video_url"] == ASSETS_URL


def test_an_uploaded_file_becomes_an_upload_source():
    migrated = migrate_block_value({"video_file": 42, "video_url": "", "poster": 7}, BLOCK_ID)

    assert migrated["source"][0]["type"] == "upload"
    assert migrated["source"][0]["value"]["video_file"] == 42


def test_the_poster_moves_into_the_source():
    migrated = migrate_block_value({"video_url": ASSETS_URL, "poster": 7}, BLOCK_ID)

    assert migrated["source"][0]["value"]["poster"] == 7
    assert "poster" not in migrated


def test_the_settings_fields_keep_their_paths():
    stored = {
        "video_url": ASSETS_URL,
        "poster": 7,
        "alt": ALT_TEXT,
        "playback": "autoplay_once",
        "show_pause_button": True,
        "aspect_ratio": "4-3",
    }

    migrated = migrate_block_value(stored, BLOCK_ID)

    assert migrated["alt"] == ALT_TEXT
    assert migrated["playback"] == "autoplay_once"
    assert migrated["show_pause_button"] is True
    assert migrated["aspect_ratio"] == "4-3"


def test_a_block_with_no_source_and_no_poster_gets_an_empty_selector():
    migrated = migrate_block_value({"video_url": "", "video_file": None, "poster": None}, BLOCK_ID)

    assert migrated["source"] == []


def test_a_poster_with_no_source_becomes_an_asset_link_with_an_empty_url():
    """Live animation blocks hold a poster and no video, which animation.html renders as a
    still image. An empty selector would drop the poster and change what those pages show."""
    migrated = migrate_block_value({"video_url": "", "poster": 7}, BLOCK_ID)

    assert migrated["source"][0]["type"] == "asset_link"
    assert migrated["source"][0]["value"] == {"video_url": "", "poster": 7}


def test_a_value_already_on_the_selector_is_left_alone():
    assert migrate_block_value({"source": [], "alt": ALT_TEXT}, BLOCK_ID) is None


def test_the_source_child_id_is_derived_from_the_outer_block_id():
    """wagtail-localize's ingest finds a stream child by id, so a page and its translations
    need the same id for the same block. A random one would differ per object."""
    first = migrate_block_value({"video_url": ASSETS_URL}, BLOCK_ID)
    second = migrate_block_value({"video_url": YOUTUBE_URL}, BLOCK_ID)
    other_block = migrate_block_value({"video_url": ASSETS_URL}, OTHER_BLOCK_ID)

    assert first["source"][0]["id"] == second["source"][0]["id"]
    assert other_block["source"][0]["id"] != first["source"][0]["id"]


# The walk over stored data


def test_the_outer_block_id_is_preserved():
    walked, _ = walk_and_migrate([build_old_block(video_url=ASSETS_URL)], "content")

    assert get_source_child(walked[0])["type"] == "asset_link"
    assert walked[0]["id"] == BLOCK_ID


def test_the_walk_reports_the_path_of_every_block_it_changed():
    _, changed = walk_and_migrate(build_page_content([build_old_block(video_url=ASSETS_URL)]), "content")

    assert [block.path for block in changed] == ["content.media_content.media.video"]


def test_it_reaches_a_block_nested_in_a_card():
    """A card gallery holds its cards as stream children, two levels below the page's own blocks."""
    card = {"type": "card", "id": "card-1", "value": {"heading": "One", "media": [build_old_block(video_url=ASSETS_URL)]}}
    blocks = [{"type": "card_gallery", "id": "outer", "value": {"cards": [card]}}]

    walked, changed = walk_and_migrate(blocks, "content")

    assert get_source_child(walked[0]["value"]["cards"][0]["value"]["media"][0])["type"] == "asset_link"
    assert len(changed) == 1


# The command, over a page's own field value


def test_it_rewrites_a_page_value(home, poster):
    page = build_old_page(home, [build_old_block(video_url=YOUTUBE_URL, poster=poster.pk)])

    run_migration()

    [video] = get_stored_videos(page)
    assert get_source_child(video)["type"] == "youtube"
    assert get_source_child(video)["value"] == {"video_url": YOUTUBE_URL, "poster": poster.pk}
    assert video["value"]["alt"] == ALT_TEXT


def test_running_it_twice_changes_nothing_the_second_time(home, poster):
    page = build_old_page(home, [build_old_block(video_url=ASSETS_URL, poster=poster.pk)])
    run_migration()
    after_first_run = get_stored_content(page)

    run_migration()

    assert get_stored_content(page) == after_first_run


def test_it_rewrites_every_revision_of_a_page(home, poster):
    page = build_old_page(home, [build_old_block(video_url=ASSETS_URL, poster=poster.pk)])
    revisions = [store_old_shape_revision(page, [build_old_block(video_url=url, poster=poster.pk)]) for url in (YOUTUBE_URL, ASSETS_URL)]

    run_migration()

    for revision in Revision.objects.filter(pk__in=[revision.pk for revision in revisions]):
        [block] = json.loads(revision.content["content"])
        assert get_source_child(block["value"]["media"][0])["value"]["poster"] == poster.pk


def test_it_rewrites_a_page_whose_block_is_only_in_a_draft(home, poster):
    page = FreeFormPage2026Factory(parent=home, slug="draft-only", title=PAGE_TITLE)
    revision = store_old_shape_revision(page, [build_old_block(video_url=ASSETS_URL, poster=poster.pk)])

    run_migration()

    [block] = json.loads(Revision.objects.get(pk=revision.pk).content["content"])
    assert get_source_child(block["value"]["media"][0])["type"] == "asset_link"


def test_it_rewrites_a_translation_source_snapshot(home, poster):
    page = build_old_page(home, [build_old_block(video_url=ASSETS_URL, poster=poster.pk)])
    source = store_old_shape_translation_source(page, [build_old_block(video_url=ASSETS_URL, poster=poster.pk)])

    run_migration()

    snapshot = json.loads(TranslationSource.objects.get(pk=source.pk).content_json)
    [block] = json.loads(snapshot["content"])
    assert get_source_child(block["value"]["media"][0])["type"] == "asset_link"


def test_command_rewrites_a_snapshot_whose_page_has_been_deleted(home, poster):
    """get_source_instance raises for a snapshot whose page is gone, and the command runs in
    one transaction, so that exception would roll back every value it had already moved."""
    page = build_old_page(home, [build_old_block(video_url=ASSETS_URL, poster=poster.pk)])
    source = store_old_shape_translation_source(page, [build_old_block(video_url=ASSETS_URL, poster=poster.pk)])
    delete_page_keeping_its_snapshot(page)

    run_migration()

    snapshot = json.loads(TranslationSource.objects.get(pk=source.pk).content_json)
    [block] = json.loads(snapshot["content"])
    assert get_source_child(block["value"]["media"][0])["type"] == "asset_link"


def test_republishing_a_translation_after_the_migration_keeps_its_video(home, poster):
    """create_or_update_translation rebuilds the translated page from the snapshot, so a
    snapshot left in the old shape writes the old shape back and the video disappears."""
    page = build_old_page(home, [build_old_block(video_url=ASSETS_URL, poster=poster.pk)])
    source = store_old_shape_translation_source(page, [build_old_block(video_url=ASSETS_URL, poster=poster.pk)])
    run_migration()

    # Re-read: the command writes content_json with .update(), which leaves the snapshot
    # this test already holds carrying the shape it had before.
    source.refresh_from_db()
    # fallback, because no segment of this page has been translated and the strings are
    # beside the point: what matters is whether the StreamField survives the rebuild.
    translated_page = source.create_or_update_translation(Locale.objects.get(language_code="fr"), fallback=True)[0]

    [block] = translated_page.content.raw_data
    assert get_source_child(block["value"]["media"][0])["value"]["video_url"] == ASSETS_URL


# The content paths wagtail-localize records


def build_old_context_path(field_name: str = "video_url", block_id: str = BLOCK_ID) -> str:
    """The content path wagtail-localize recorded for a video block's field before the selector existed."""
    return f"content.media-content-block.media.{block_id}.{field_name}"


def build_new_context_path(field_name: str = "video_url", block_id: str = BLOCK_ID) -> str:
    """The content path the same field sits at once the command has moved it onto the selector."""
    return f"content.media-content-block.media.{block_id}.source.{build_source_id(block_id)}.{field_name}"


def store_override_on_the_old_path(source, locale, field_name, stored_value, overridden_value, block_id: str = BLOCK_ID) -> TranslationContext:
    """
    A translator's override on a video field, recorded where that field sat before the selector existed.

    wagtail-localize writes a content path when it extracts segments, so a database the command
    is about to migrate still holds the paths its pages were extracted under.
    """
    context = TranslationContext.objects.create(object_id=source.object_id, path=build_old_context_path(field_name, block_id))
    OverridableSegment.objects.create(source=source, context=context, order=0, data_json=json.dumps(stored_value))
    SegmentOverride.objects.create(locale=locale, context=context, data_json=json.dumps(overridden_value))
    return context


def build_overridden_page(home, poster, field_name, stored_value, overridden_value):
    """A page whose French translation overrides one field of its one old-shape video block."""
    video_blocks = [build_old_block(video_url=ASSETS_URL, poster=poster.pk)]
    page = build_old_page(home, video_blocks)
    source = store_old_shape_translation_source(page, video_blocks)
    french = Locale.objects.get(language_code="fr")
    context = store_override_on_the_old_path(source, french, field_name, stored_value, overridden_value)
    return source, french, context


def get_translated_source_child(page) -> dict:
    """The stored source child of the one video block on a freshly translated page."""
    [block] = type(page).objects.get(pk=page.pk).content.raw_data
    return get_source_child(block["value"]["media"][0])


def test_moves_the_content_path_of_an_overridden_video_url_onto_the_selector(home, poster):
    _, _, context = build_overridden_page(home, poster, "video_url", ASSETS_URL, OVERRIDDEN_URL)

    run_migration()

    context.refresh_from_db()
    assert context.path == build_new_context_path()


def test_moves_the_content_path_of_an_overridden_poster_onto_the_selector(home, poster):
    french_poster = create_image("french-poster.jpg")
    _, _, context = build_overridden_page(home, poster, "poster", poster.pk, french_poster.pk)

    run_migration()

    context.refresh_from_db()
    assert context.path == build_new_context_path("poster")


def test_a_moved_content_path_cannot_be_duplicated(home, poster):
    """path_id indexes the path and carries the uniqueness constraint, so one left behind on
    the old path would let a second context appear at the new one."""
    source, _, _ = build_overridden_page(home, poster, "video_url", ASSETS_URL, OVERRIDDEN_URL)

    run_migration()

    with pytest.raises(IntegrityError):
        TranslationContext.objects.create(object_id=source.object_id, path=build_new_context_path())


def test_an_override_on_a_video_url_survives_into_the_translation(home, poster):
    """Ingest finds a struct child by the name the content path ends in, so a path still naming
    video_url on the block raises KeyError instead of writing the translator's URL."""
    source, french, _ = build_overridden_page(home, poster, "video_url", ASSETS_URL, OVERRIDDEN_URL)

    run_migration()

    source.refresh_from_db()
    translated_page = source.create_or_update_translation(french, fallback=True)[0]
    assert get_translated_source_child(translated_page)["value"]["video_url"] == OVERRIDDEN_URL


def test_an_override_on_a_poster_survives_into_the_translation(home, poster):
    french_poster = create_image("french-poster.jpg")
    source, french, _ = build_overridden_page(home, poster, "poster", poster.pk, french_poster.pk)

    run_migration()

    source.refresh_from_db()
    translated_page = source.create_or_update_translation(french, fallback=True)[0]
    assert get_translated_source_child(translated_page)["value"]["poster"] == french_poster.pk


def test_an_override_moves_across_when_the_new_path_already_exists(home, poster):
    """A page saved in the new shape before the command ran already holds a context on the
    selector path, and two contexts of one object cannot share a path."""
    source, french, stale_context = build_overridden_page(home, poster, "video_url", ASSETS_URL, OVERRIDDEN_URL)
    already_there = TranslationContext.objects.create(object_id=source.object_id, path=build_new_context_path())

    run_migration()

    stale_context.refresh_from_db()
    assert stale_context.path == build_old_context_path()
    assert SegmentOverride.objects.get(context=already_there, locale=french).data == OVERRIDDEN_URL


def test_the_report_counts_the_content_paths_it_moved(home, poster):
    build_overridden_page(home, poster, "video_url", ASSETS_URL, OVERRIDDEN_URL)

    output = run_migration()

    assert "Moved 1 translation content paths onto the selector, and merged 0 into a path already there." in output


def test_a_dry_run_leaves_overridden_content_paths_alone(home, poster):
    _, _, context = build_overridden_page(home, poster, "video_url", ASSETS_URL, OVERRIDDEN_URL)

    output = run_migration("--dry-run")

    context.refresh_from_db()
    assert context.path == build_old_context_path()
    assert "Would move 1 translation content paths onto the selector" in output


def test_leaves_the_content_path_of_another_block_type_alone(home, poster):
    """VideoModalButtonBlock declares a video_url of its own, so a path ending in that name
    does not have to belong to a block the command moved."""
    source, french, _ = build_overridden_page(home, poster, "video_url", ASSETS_URL, OVERRIDDEN_URL)
    button_context = store_override_on_the_old_path(source, french, "video_url", ASSETS_URL, OVERRIDDEN_URL, block_id="video-modal-button")

    run_migration()

    button_context.refresh_from_db()
    assert button_context.path == build_old_context_path("video_url", "video-modal-button")


def test_leaves_the_content_path_of_a_block_with_an_empty_selector_alone(home, poster):
    video_blocks = [build_old_block(video_url=ASSETS_URL, poster=poster.pk), build_old_block(block_id=OTHER_BLOCK_ID)]
    page = build_old_page(home, video_blocks)
    source = store_old_shape_translation_source(page, video_blocks)
    french = Locale.objects.get(language_code="fr")
    empty_selector_context = store_override_on_the_old_path(source, french, "video_url", "", "", block_id=OTHER_BLOCK_ID)

    run_migration()

    empty_selector_context.refresh_from_db()
    assert empty_selector_context.path == build_old_context_path("video_url", OTHER_BLOCK_ID)


def test_moves_the_content_path_of_every_video_and_animation_block_on_the_page(home, poster):
    video_blocks = [
        build_old_block(video_url=ASSETS_URL, poster=poster.pk),
        build_old_block("animation", OTHER_BLOCK_ID, video_url=ASSETS_URL, poster=poster.pk),
    ]
    page = build_old_page(home, video_blocks)
    source = store_old_shape_translation_source(page, video_blocks)
    french = Locale.objects.get(language_code="fr")
    video_context = store_override_on_the_old_path(source, french, "video_url", ASSETS_URL, OVERRIDDEN_URL)
    animation_context = store_override_on_the_old_path(source, french, "video_url", ASSETS_URL, OVERRIDDEN_URL, block_id=OTHER_BLOCK_ID)

    run_migration()

    video_context.refresh_from_db()
    animation_context.refresh_from_db()
    assert video_context.path == build_new_context_path()
    assert animation_context.path == build_new_context_path("video_url", OTHER_BLOCK_ID)


def test_the_override_already_on_the_new_path_wins_over_the_stale_one(home, poster):
    source, french, stale_context = build_overridden_page(home, poster, "video_url", ASSETS_URL, OVERRIDDEN_URL)
    already_there = TranslationContext.objects.create(object_id=source.object_id, path=build_new_context_path())
    SegmentOverride.objects.create(locale=french, context=already_there, data_json=json.dumps(REENTERED_URL))

    run_migration()

    assert SegmentOverride.objects.get(context=already_there, locale=french).data == REENTERED_URL
    assert not SegmentOverride.objects.filter(context=stale_context).exists()


def test_it_rewrites_a_snippet(poster):
    snippet = SyncedBlockSnippet.objects.create(name="Shared section", locale=Locale.get_default(), content=[])
    section_content = build_page_content([build_old_block(video_url=ASSETS_URL, poster=poster.pk)])
    SyncedBlockSnippet.objects.filter(pk=snippet.pk).update(
        content=json.dumps([{"type": "section", "id": "outer", "value": {"content": section_content}}])
    )

    run_migration()

    [section] = list(SyncedBlockSnippet.objects.get(pk=snippet.pk).content.raw_data)
    assert get_source_child(section["value"]["content"][0]["value"]["media"][0])["type"] == "asset_link"


# The report


def test_dry_run_writes_the_report_and_changes_nothing(home, poster):
    page = build_old_page(home, [build_old_block(video_url=ASSETS_URL, poster=poster.pk)])
    before = get_stored_content(page)

    report = run_migration("--dry-run")

    assert get_stored_content(page) == before
    assert PAGE_TITLE in report


def test_the_report_names_a_page_whose_source_has_no_poster(home):
    build_old_page(home, [build_old_block(video_url=ASSETS_URL, poster=None)], slug="no-poster")

    report = run_migration("--dry-run")

    assert PAGE_TITLE in report.split("no poster")[1]


def test_the_report_names_a_page_whose_source_has_no_video(home, poster):
    build_old_page(home, [build_old_block("animation", video_url="", poster=poster.pk)], slug="poster-only")

    report = run_migration("--dry-run")

    assert PAGE_TITLE in report.split("no video")[1]


def test_the_report_counts_the_blocks_by_source_type(home, poster):
    build_old_page(
        home,
        [
            build_old_block(video_url=YOUTUBE_URL, poster=poster.pk, block_id=BLOCK_ID),
            build_old_block(video_url=ASSETS_URL, poster=poster.pk, block_id=OTHER_BLOCK_ID),
        ],
    )

    report = run_migration("--dry-run")

    source_counts = report.split("Blocks by source:")[1].split("Blocks whose")[0]
    assert dict(line.split() for line in source_counts.strip().splitlines()) == {"youtube": "1", "asset_link": "1"}


# What the migrated blocks render


def test_a_migrated_video_renders_what_the_old_shape_used_to(home, poster):
    page = build_old_page(home, [build_old_block(video_url=YOUTUBE_URL, poster=poster.pk)])
    run_migration()

    [video] = get_stored_videos(page)
    soup = BeautifulSoup(VideoBlock().render(VideoBlock().to_python(video["value"])), "html.parser")

    assert_video_attributes(soup.select_one("div.fl-video"), {"value": video["value"]}, expected_video_id=YOUTUBE_VIDEO_ID)


def test_a_migrated_videoless_animation_still_renders_its_poster_as_a_still_image(home, poster):
    page = build_old_page(home, [build_old_block("animation", video_url="", poster=poster.pk)])
    run_migration()

    [animation] = get_stored_videos(page)
    soup = BeautifulSoup(AnimationBlock().render(AnimationBlock().to_python(animation["value"])), "html.parser")

    still_image = soup.select_one("img.fl-video-poster")
    assert still_image["src"] == SpringfieldImage.objects.get(pk=poster.pk).get_rendition("width-800").url
    assert still_image["alt"] == ALT_TEXT


def test_a_migrated_upload_renders_its_video(home, poster):
    uploaded = create_video(file_name="red-pandas.webm")
    page = build_old_page(home, [build_old_block(video_file=uploaded.pk, video_url="", poster=poster.pk)])
    run_migration()

    [video] = get_stored_videos(page)
    rendered = VideoBlock().render(VideoBlock().to_python(video["value"]))

    assert uploaded.url in rendered
