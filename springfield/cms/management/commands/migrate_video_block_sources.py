# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import json
from collections.abc import MutableSequence
from dataclasses import dataclass, field
from typing import NamedTuple
from uuid import NAMESPACE_URL, uuid5

from django.apps import apps
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ObjectDoesNotExist
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

from wagtail.fields import StreamField
from wagtail.models import Revision
from wagtail_localize.models import SegmentOverride, TranslationContext, TranslationSource

from springfield.cms.blocks import get_youtube_video_id, is_youtube_url

VIDEO_BLOCK_TYPES = ("video", "animation")

# The three keys that move off the block and into its chosen source.
SOURCE_FIELD_NAMES = ("video_url", "video_file", "poster")

# The keys that wagtail-localize records a content path for. video_file has none,
# because UploadedVideoChooserBlock extracts no segment from it.
CONTEXT_FIELD_NAMES = ("video_url", "poster")

SOURCE_ID_NAMESPACE = uuid5(NAMESPACE_URL, "https://firefox.com/cms/video-block-source")

# The three stores a block can sit in, totalled separately because only field values are what
# the front end renders.
FIELD_VALUE = "field values"
REVISION = "revisions"
TRANSLATION_SNAPSHOT = "translation snapshots"


@dataclass(frozen=True)
class MigratedBlock:
    """One block the walk moved onto its selector.

    The id is here because a path does not pick a block out: it names only the block types
    on the way down, so any two blocks reached through the same chain share it.
    """

    path: str
    block_id: str
    source_type: str | None
    video_url: str
    has_poster: bool
    has_video: bool


class MovedContextPaths(NamedTuple):
    """How many content paths moved onto the selector, and how many merged into a path already there."""

    moved: int
    merged: int


@dataclass
class Change:
    """The blocks one stored value moved onto the selector, and where that value lives."""

    model_label: str
    object_id: str
    kind: str
    where: str
    blocks: list[MigratedBlock] = field(default_factory=list)


def build_source_id(block_id: str) -> str:
    """
    The id for the source child of the block with this id.

    Derived rather than random so that a page and each of its translations end up with the
    same id for the same block: wagtail-localize's ingest finds a stream child by id and
    crashes on a miss.
    """
    return str(uuid5(SOURCE_ID_NAMESPACE, block_id))


def build_source(value: dict, block_id: str) -> dict | None:
    """
    The source child a stored block value belongs in, holding the fields it moves there.

    Returns None for a block with neither a video nor a poster, which becomes an empty
    selector.
    """
    poster = value.get("poster")
    video_file = value.get("video_file")
    video_url = value.get("video_url") or ""

    if video_file:
        source_type, source_fields = "upload", {"video_file": video_file, "poster": poster}
    elif video_url:
        source_type = "youtube" if is_youtube_url(video_url) else "asset_link"
        source_fields = {"video_url": video_url, "poster": poster}
    elif poster:
        # animation.html renders a poster with no video as a still image, and live pages do this.
        # An empty selector would drop the poster and change what those pages show.
        source_type, source_fields = "asset_link", {"video_url": "", "poster": poster}
    else:
        return None

    return {"type": source_type, "value": source_fields, "id": build_source_id(block_id)}


def migrate_block_value(value: dict, block_id: str) -> dict | None:
    """
    A Video or Animation block value with its source fields moved into the selector.

    Returns None for a value already on the selector, which the walk leaves untouched.
    """
    if "source" in value:
        return None

    source = build_source(value, block_id)
    return {"source": [source] if source else [], **{name: stored for name, stored in value.items() if name not in SOURCE_FIELD_NAMES}}


def describe_migrated_block(value: dict, path: str, block_id: str) -> MigratedBlock:
    source = value["source"]
    source_fields = source[0]["value"] if source else {}
    return MigratedBlock(
        path=path,
        block_id=block_id,
        source_type=source[0]["type"] if source else None,
        video_url=source_fields.get("video_url") or "",
        has_poster=bool(source_fields.get("poster")),
        has_video=bool(source_fields.get("video_url") or source_fields.get("video_file")),
    )


def walk_and_migrate(data, path: str) -> tuple[object, list[MigratedBlock]]:
    """
    Stored StreamField data with every Video and Animation block moved onto its selector.

    Rewrites `data` in place as well as returning it, alongside a record of each block
    changed. `path` names the field the walk started from, and each record's path continues
    it through the block types below.
    """
    changed_blocks: list[MigratedBlock] = []

    if isinstance(data, dict):
        block_type = data.get("type")
        if block_type in VIDEO_BLOCK_TYPES and isinstance(data.get("value"), dict):
            block_id = data.get("id") or ""
            migrated_value = migrate_block_value(data["value"], block_id)
            if migrated_value is None:
                return data, []
            data["value"] = migrated_value
            return data, [describe_migrated_block(migrated_value, f"{path}.{block_type}", block_id)]

        block_path = f"{path}.{block_type}" if block_type else path
        for key, child in data.items():
            if isinstance(child, (dict, list, MutableSequence)):
                # "value" wraps a block's own fields rather than naming a step down the tree.
                child_path = block_path if key == "value" else f"{block_path}.{key}"
                data[key], child_changes = walk_and_migrate(child, child_path)
                changed_blocks += child_changes

    elif isinstance(data, (list, MutableSequence)):
        for index, item in enumerate(data):
            if isinstance(item, (dict, list, MutableSequence)):
                data[index], item_changes = walk_and_migrate(item, path)
                changed_blocks += item_changes

    return data, changed_blocks


def get_stream_field_names(model) -> list[str]:
    """
    The names of the model's own StreamFields.

    Local fields only: a field inherited from a concrete parent lives in the parent's table,
    where a single-table update could not reach it.
    """
    return [model_field.name for model_field in model._meta.local_fields if isinstance(model_field, StreamField)]


class Command(BaseCommand):
    help = (
        "Move every stored Video and Animation block onto its source selector, in each object's own field "
        "value, in all of its revisions, and in every wagtail-localize translation snapshot. Blocks already "
        "on the selector are left exactly as they are, so running this again changes nothing."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Print the report without writing anything",
        )

    def handle(self, *args, dry_run, **options):
        changes: list[Change] = []
        with transaction.atomic():
            for model in apps.get_models():
                stream_field_names = get_stream_field_names(model)
                if not stream_field_names:
                    continue
                changes += self.migrate_values(model, stream_field_names, dry_run)
                changes += self.migrate_revisions(model, stream_field_names, dry_run)
            changes += self.migrate_translation_snapshots(dry_run)
            context_paths = self.migrate_translation_contexts(changes, dry_run)

        self.write_report(changes, dry_run, context_paths)

    def migrate_values(self, model, stream_field_names, dry_run):
        """Rewrite each object's own field value, which is what the front end renders."""
        changes = []
        for obj in model.objects.all().iterator():
            for stream_field_name in stream_field_names:
                # raw_data, never the StreamValue itself: indexing the value binds the block, and
                # a bound block re-serializes through the current definitions, which drop the
                # stored video_url, video_file and poster before this command can move them.
                stream_value = getattr(obj, stream_field_name)
                if not stream_value.raw_data:
                    continue

                _, changed_blocks = walk_and_migrate(stream_value.raw_data, stream_field_name)
                if not changed_blocks:
                    continue

                changes.append(Change(model._meta.label, str(obj.pk), FIELD_VALUE, "value", changed_blocks))
                if not dry_run:
                    # .update() rather than obj.save(), which reindexes the object and
                    # republishes url_paths across the page tree.
                    model.objects.filter(pk=obj.pk).update(**{stream_field_name: stream_value})
        return changes

    def migrate_revisions(self, model, stream_field_names, dry_run):
        """
        Rewrite every revision, not only the live and latest ones.

        Reverting to a revision, and the revision comparison view, both read an older one, and
        an old-shape block restored from it renders nothing.
        """
        changes = []
        content_type = ContentType.objects.get_for_model(model, for_concrete_model=False)
        for revision in Revision.objects.filter(content_type=content_type).iterator():
            changed_blocks = []
            for stream_field_name in stream_field_names:
                # A revision stores each StreamField as a JSON string rather than as parsed data.
                stream_json = revision.content.get(stream_field_name)
                if not stream_json:
                    continue

                migrated_data, field_changes = walk_and_migrate(json.loads(stream_json), stream_field_name)
                if field_changes:
                    revision.content[stream_field_name] = json.dumps(migrated_data)
                    changed_blocks += field_changes

            if changed_blocks:
                changes.append(Change(model._meta.label, str(revision.object_id), REVISION, f"revision {revision.pk}", changed_blocks))
                if not dry_run:
                    Revision.objects.filter(pk=revision.pk).update(content=revision.content)
        return changes

    def migrate_translation_snapshots(self, dry_run):
        """
        Rewrite the frozen source each translation is rebuilt from.

        create_or_update_translation builds the translated page out of this snapshot, so one left
        in the old shape writes the old shape back and the translated page loses its video.
        """
        changes = []
        for source in TranslationSource.objects.all().iterator():
            model = source.specific_content_type.model_class()
            if model is None:
                continue
            stream_field_names = get_stream_field_names(model)
            if not stream_field_names:
                continue

            snapshot = json.loads(source.content_json)
            changed_blocks = []
            for stream_field_name in stream_field_names:
                stream_json = snapshot.get(stream_field_name)
                if not stream_json:
                    continue

                migrated_data, field_changes = walk_and_migrate(json.loads(stream_json), stream_field_name)
                if field_changes:
                    snapshot[stream_field_name] = json.dumps(migrated_data)
                    changed_blocks += field_changes

            if changed_blocks:
                # object_id is the translation key, a UUID, so the report needs the primary
                # key of the instance the snapshot was taken from. get_source_instance raises
                # once that instance is deleted, which would roll back the whole run.
                try:
                    object_id = str(source.get_source_instance().pk)
                except ObjectDoesNotExist:
                    object_id = ""
                changes.append(Change(model._meta.label, object_id, TRANSLATION_SNAPSHOT, f"translation snapshot {source.pk}", changed_blocks))
                if not dry_run:
                    TranslationSource.objects.filter(pk=source.pk).update(content_json=json.dumps(snapshot))
        return changes

    def migrate_translation_contexts(self, changes: list[Change], dry_run: bool) -> MovedContextPaths:
        """
        Move the content path of every field that went into a selector, and report how many moved.

        A content path records where a value sits, and wagtail-localize reads the struct child
        named by its last step when it writes a translation back. A path still naming video_url
        or poster on the block raises KeyError there, and is dropped the next time the source
        refreshes, taking the translator's override with it.
        """
        # A block left on an empty selector has no source child, so its old path has nowhere
        # to move to and get_field_path would raise on the child that is not there.
        source_ids = {
            block.block_id: build_source_id(block.block_id) for change in changes for block in change.blocks if block.block_id and block.source_type
        }
        if not source_ids:
            return MovedContextPaths(0, 0)

        ends_in_a_moved_field = Q()
        for field_name in CONTEXT_FIELD_NAMES:
            ends_in_a_moved_field |= Q(path__endswith=f".{field_name}")

        moved = 0
        merged = 0
        for context in list(TranslationContext.objects.filter(ends_in_a_moved_field)):
            up_to_the_block, _, field_name = context.path.rpartition(".")
            _, _, block_id = up_to_the_block.rpartition(".")
            source_id = source_ids.get(block_id)
            if source_id is None:
                continue

            new_path = f"{up_to_the_block}.source.{source_id}.{field_name}"
            already_there = TranslationContext.objects.filter(object_id=context.object_id, path=new_path).first()
            if already_there is not None:
                # The object was saved in the new shape before this ran, so its overrides move
                # to the context that save created. The stale one stays behind, because its
                # OverridableSegment rows hold a PROTECT reference to it.
                merged += 1
                if not dry_run:
                    self.move_overrides(context, already_there)
                continue

            moved += 1
            if not dry_run:
                context.path = new_path
                # Both are derived from the path: save() hashes path_id, and get_field_path
                # rebuilds field_path out of the block types the new path runs through.
                context.path_id = None
                context.field_path = ""
                context.save()
        return MovedContextPaths(moved, merged)

    def move_overrides(self, stale_context: TranslationContext, already_there: TranslationContext) -> None:
        """Hand every override on `stale_context` to `already_there`, dropping the ones it has already."""
        for override in SegmentOverride.objects.filter(context=stale_context):
            # Two overrides on one context and locale make the get in create_or_update_translation
            # raise MultipleObjectsReturned, so the one the editor entered on the new path wins.
            if SegmentOverride.objects.filter(context=already_there, locale_id=override.locale_id).exists():
                override.delete()
            else:
                SegmentOverride.objects.filter(pk=override.pk).update(context=already_there)

    def write_report(self, changes, dry_run, context_paths: MovedContextPaths):
        block_count = sum(len(change.blocks) for change in changes)
        object_count = len({(change.model_label, change.object_id) for change in changes})
        verb = "Would move" if dry_run else "Moved"
        self.stdout.write(f"{verb} {block_count} blocks onto the source selector, across {len(changes)} stored values on {object_count} objects.")
        for kind in (FIELD_VALUE, REVISION, TRANSLATION_SNAPSHOT):
            of_kind = [change for change in changes if change.kind == kind]
            self.stdout.write(f"  {kind:<22}{sum(len(change.blocks) for change in of_kind)} blocks / {len(of_kind)} values")
        merge_verb = "merge" if dry_run else "merged"
        self.stdout.write(
            f"{verb} {context_paths.moved} translation content paths onto the selector, "
            f"and {merge_verb} {context_paths.merged} into a path already there."
        )
        self.stdout.write("")

        descriptions = self.describe_objects(changes)
        for change in changes:
            paths = ", ".join(f"{block.path} -> {block.source_type or 'empty selector'}" for block in change.blocks)
            self.stdout.write(f"{descriptions[(change.model_label, change.object_id)]} [{change.where}] {paths}")

        self.stdout.write("\nBlocks by source:")
        counts = {}
        for change in changes:
            for block in change.blocks:
                source_type = block.source_type or "empty selector"
                counts[source_type] = counts.get(source_type, 0) + 1
        for source_type, count in sorted(counts.items()):
            self.stdout.write(f"  {source_type:<16}{count}")

        self.write_call_out("Blocks whose source has no poster", changes, descriptions, lambda block: not block.has_poster)
        self.write_call_out("Blocks whose source has no video", changes, descriptions, lambda block: not block.has_video)
        # is_youtube_url only looks for a YouTube host anywhere in the URL, so a channel link
        # lands on a youtube source that validate_youtube_url then refuses to save.
        self.write_call_out(
            "Blocks on a youtube source with no video id",
            changes,
            descriptions,
            lambda block: block.source_type == "youtube" and not get_youtube_video_id(block.video_url),
        )

    def write_call_out(self, heading, changes, descriptions, is_called_out):
        called_out = [(change, block) for change in changes for block in change.blocks if is_called_out(block)]
        self.stdout.write(f"\n{heading} ({len(called_out)}):")
        for change, block in called_out:
            self.stdout.write(f"  {descriptions[(change.model_label, change.object_id)]} {block.path} {block.block_id}")

    def describe_objects(self, changes):
        """A line naming the object behind each change, keyed by its model label and id."""
        object_ids_by_model = {}
        for change in changes:
            object_ids_by_model.setdefault(change.model_label, set()).add(change.object_id)

        descriptions = {}
        for model_label, object_ids in object_ids_by_model.items():
            model = apps.get_model(model_label)
            # Drop the empty id a deleted snapshot source leaves behind, which pk__in would
            # reject against an integer primary key.
            for obj in model.objects.filter(pk__in=[object_id for object_id in object_ids if object_id]):
                locale = getattr(getattr(obj, "locale", None), "language_code", "")
                status = "live" if getattr(obj, "live", False) else "draft"
                url_path = getattr(obj, "url_path", "")
                descriptions[(model_label, str(obj.pk))] = f'{model_label} #{obj.pk} "{obj}" {locale} {status} {url_path}'.replace("  ", " ")

        # A revision or snapshot can outlive the object it belongs to. A snapshot of a deleted
        # object cannot even name it, because its own object_id is a translation key.
        for change in changes:
            lost = f"{change.model_label} #{change.object_id} (deleted)" if change.object_id else f"{change.model_label} (deleted)"
            descriptions.setdefault((change.model_label, change.object_id), lost)
        return descriptions
