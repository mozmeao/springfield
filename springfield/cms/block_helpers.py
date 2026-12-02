# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from collections import Counter

from wagtail.blocks import StructValue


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


def block_renders_a_heading(block):
    """True when the block carries heading text, and so occupies a level in the page's
    heading hierarchy.

    Notifications are excluded: they have a headline field, but render it as plain text
    inside the notification body rather than as a heading element.
    """
    if block.block_type == "notification" or not isinstance(block.value, dict):
        return False
    # Some blocks' heading is rich text rather than a HeadingBlock; those don't take a level.
    heading = block.value.get("heading")
    return bool((isinstance(heading, dict) and heading.get("heading_text")) or block.value.get("headline"))


def block_has_display_conditions(block):
    if not isinstance(block.value, dict):
        return False
    block_settings = block.value.get("settings")
    show_to = (block_settings and block_settings.get("show_to")) or block.value.get("show_to")
    return bool(show_to and show_to.has_conditions)
