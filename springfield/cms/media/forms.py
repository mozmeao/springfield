# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import os

from django.conf import settings
from django.template.defaultfilters import filesizeformat
from django.utils.crypto import get_random_string

from wagtailmedia.forms import BaseMediaForm
from wagtailmedia.models import MediaType

EBML_MAGIC_BYTES = b"\x1a\x45\xdf\xa3"
WEBM_DOCTYPE_ELEMENT = b"\x42\x82\x84webm"
# The EBML header opens the file and is a few dozen bytes long.
EBML_HEADER_READ_SIZE = 128

# The Video and Animation blocks have their own poster and aspect ratio fields.
FIELDS_THE_VIDEO_BLOCKS_DO_NOT_USE = ("duration", "width", "height", "thumbnail")


class SpringfieldMediaForm(BaseMediaForm):
    """wagtailmedia's upload form, for the WebM videos that the Video and Animation blocks play.

    The `VIDEO_EXTENSIONS` setting limits uploads to `.webm` files. This form adds the size limit
    and checks that the file really is a WebM video. Every upload is stored under a unique name.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name in FIELDS_THE_VIDEO_BLOCKS_DO_NOT_USE:
            self.fields.pop(field_name, None)
        if "file" in self.fields:
            max_size = filesizeformat(settings.WEBM_MAX_UPLOAD_SIZE_BYTES)
            self.fields["file"].help_text = f"A WebM video of {max_size} or less."

    def _post_clean(self):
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
        if not (header.startswith(EBML_MAGIC_BYTES) and WEBM_DOCTYPE_ELEMENT in header):
            self.add_error("file", "This file is not a WebM video. Export the video in WebM format and upload it again.")

        if not self.errors:
            # wagtailmedia deletes a replaced file, and deleting a media deletes its file, which frees the name.
            # A later upload with that name would take over a URL that was already served, and stored files
            # are cached. A random suffix on every upload keeps each URL unique.
            file_stem, file_extension = os.path.splitext(uploaded_file.name)
            uploaded_file.name = f"{file_stem}_{get_random_string(7)}{file_extension}"
            self.instance.file = uploaded_file
