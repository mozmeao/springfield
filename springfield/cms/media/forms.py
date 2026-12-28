# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import os
from typing import Any

from django.conf import settings
from django.template.defaultfilters import filesizeformat
from django.utils.crypto import get_random_string

from wagtailmedia.forms import BaseMediaForm
from wagtailmedia.models import MediaType

EBML_HEADER_ID = 0x1A45DFA3
EBML_DOCTYPE_ID = 0x4282
# The EBML header opens the file and is a few dozen bytes long.
EBML_HEADER_READ_SIZE = 128

# The Video and Animation blocks have their own poster and aspect ratio fields.
FIELDS_THE_VIDEO_BLOCKS_DO_NOT_USE = ("duration", "width", "height", "thumbnail")

# The file types the browser-side encoder can turn into a web-ready WebM.
CONVERTIBLE_VIDEO_EXTENSIONS = (".webm", ".mp4", ".mov")


def read_ebml_number(data: bytes, position: int, *, is_element_id: bool) -> tuple[int, int]:
    """Read the EBML variable-length number at `position`, and return it with the position after it.

    The leading zero bits of the first byte give the number's length in bytes. An element ID keeps
    its length marker bit, and an element size drops it. Raise ValueError if no valid number is there.
    """
    if position >= len(data) or data[position] == 0:
        raise ValueError("Not an EBML number")
    length = 9 - data[position].bit_length()
    end = position + length
    if end > len(data):
        raise ValueError("Truncated EBML number")
    value = int.from_bytes(data[position:end], "big")
    if not is_element_id:
        value &= (1 << (7 * length)) - 1
    return value, end


def get_ebml_doctype(header: bytes) -> bytes | None:
    """Return the DocType declared in the EBML header at the start of `header`, or None if there isn't one."""
    try:
        element_id, position = read_ebml_number(header, 0, is_element_id=True)
        if element_id != EBML_HEADER_ID:
            return None
        header_size, position = read_ebml_number(header, position, is_element_id=False)
        header_end = position + header_size
        if header_end > len(header):
            return None
        while position < header_end:
            element_id, position = read_ebml_number(header, position, is_element_id=True)
            element_size, position = read_ebml_number(header, position, is_element_id=False)
            element_end = position + element_size
            if element_end > header_end:
                return None
            if element_id == EBML_DOCTYPE_ID:
                # EBML strings may be padded with zero bytes.
                return header[position:element_end].rstrip(b"\x00")
            position = element_end
    except ValueError:
        return None
    return None


class SpringfieldMediaForm(BaseMediaForm):
    """wagtailmedia's upload form, for the WebM videos that the Video and Animation blocks play.

    The (front-end) file picker offers every type the browser can convert, but
    the `VIDEO_EXTENSIONS` setting still limits uploads to `.webm` files. This
    form adds the size limit and checks that the file really is a WebM video.
    Every upload is stored under a unique name.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for field_name in FIELDS_THE_VIDEO_BLOCKS_DO_NOT_USE:
            self.fields.pop(field_name, None)
        if "file" in self.fields:
            # Set "accept" to the CONVERTIBLE_VIDEO_EXTENSIONS. We do not widen
            # `VIDEO_EXTENSIONS`, because we want to limit uploads (by the time
            # the upload gets here) to WebM files.
            self.fields["file"].widget.attrs["accept"] = ",".join(CONVERTIBLE_VIDEO_EXTENSIONS)
            max_size = filesizeformat(settings.WEBM_MAX_UPLOAD_SIZE_BYTES)
            self.fields[
                "file"
            ].help_text = (
                f"A WebM, MP4 or MOV video. A web-ready WebM is uploaded as prepared, up to {max_size}. Your browser converts MP4 or MOV to WebM."
            )

    def _post_clean(self) -> None:
        """Check the size and content of an uploaded file, and give it a unique name."""
        super()._post_clean()
        if self.instance.type != MediaType.VIDEO:
            # wagtailmedia checks the file extension only for audio and video, and its add URL also takes other types.
            self.add_error(None, 'Only WebM videos can be uploaded. Go to Media and choose "Add video".')
            return
        uploaded_file = self.cleaned_data.get("file")
        if "file" not in self.changed_data or uploaded_file is None:
            return

        if uploaded_file.size > settings.WEBM_MAX_UPLOAD_SIZE_BYTES:
            size, max_size = filesizeformat(uploaded_file.size), filesizeformat(settings.WEBM_MAX_UPLOAD_SIZE_BYTES)
            self.add_error("file", f"This WebM video is too big ({size}). Reduce it to {max_size} or less and upload it again.")
            return
        # WebM is a subset of Matroska and both open with the same bytes, so the document type
        # named in the header is what sets a WebM file apart.
        header = uploaded_file.read(EBML_HEADER_READ_SIZE)
        uploaded_file.seek(0)
        if get_ebml_doctype(header) != b"webm":
            self.add_error("file", "This file is not a WebM video. Export the video in WebM format and upload it again.")

        if not self.errors:
            # wagtailmedia deletes a replaced file, and deleting a media deletes its file, which frees the name.
            # A later upload with that name would take over a URL that was already served, and stored files
            # are cached. A random suffix on every upload keeps each URL unique.
            file_stem, file_extension = os.path.splitext(uploaded_file.name)
            uploaded_file.name = f"{file_stem}_{get_random_string(7)}{file_extension}"
            self.instance.file = uploaded_file
