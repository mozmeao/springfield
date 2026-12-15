# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from collections import Counter

from wagtail.blocks import StreamValue, StructValue


def resolve_synced_block(block):
    """The block a stream child stands for: a synced block's inner block, else the child itself.

    None when a synced block's snippet was deleted.
    """
    if block.block_type != "synced_block":
        return block
    return block.value.content[0] if block.value and block.value.content else None


def block_anchor_id(block):
    block_settings = block.value.get("settings") if isinstance(block.value, StructValue) else None
    return (block_settings or {}).get("anchor_id") or ""


def synced_block_anchor_errors(upper_content, content):
    """
    Anchor problems with the synced blocks in a FreeFormPage2026's two stream areas, keyed by field name, then block
    index.
    """
    areas = {"upper_content": upper_content or [], "content": content or []}
    anchor_id_counts = Counter(
        block_anchor_id(resolved) for blocks in areas.values() for block in blocks if (resolved := resolve_synced_block(block))
    )

    errors = {}
    for field_name, blocks in areas.items():
        for block_index, block in enumerate(blocks):
            if block.block_type != "synced_block" or block.value is None:
                continue
            snippet = block.value
            anchor_id = block_anchor_id(resolve_synced_block(block)) if snippet.content else ""
            if anchor_id and anchor_id_counts[anchor_id] > 1:
                message = f'{snippet.name}: anchor ID "{anchor_id}" is already used by another block on this page.'
                errors.setdefault(field_name, {})[block_index] = [message]
    return errors


def page_start_errors(upper_content: StreamValue | None, content: StreamValue | None) -> dict[str, dict[int, list[str]]]:
    """
    Error messages for the blocks that would put a heading above the page's h1, keyed by field name, then block index.

    The page's h1 is the heading of its first block that has one. Some blocks can't be that h1 because they skip a
    heading level: a Cards List or a Sliding Carousel has no heading of its own and shows its items' headings a level
    below the block, and a Banner Snippet's heading is always an h2. Above the h1 they would show an h2 with no h1
    before it, so only blocks that show no headings, such as a Notification, may come before the h1.
    """
    errors = {}
    for field_name, blocks in {"upper_content": upper_content or [], "content": content or []}.items():
        for block_index, block in enumerate(blocks):
            resolved = resolve_synced_block(block)
            if not resolved:
                continue
            if getattr(resolved.value, "has_heading", False):
                return errors
            if getattr(resolved.value, "can_start_page", True):
                continue
            label = resolved.block.label
            if getattr(resolved.value, "has_blank_heading", False):
                message = f"Fill in this {label}'s heading, or add a block with a heading, such as an Intro, above it."
            else:
                message = f"This {label} would show headings above the page's main heading. Add a block with a heading, such as an Intro, above it."
            errors.setdefault(field_name, {})[block_index] = [message]
    return errors
